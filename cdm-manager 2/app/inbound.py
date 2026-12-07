"""Inbound interfaces: message envelope, idempotency, per-record transactions, business rules.

Envelope (all interfaces):
{
  "header":  {"message_id": "...", "source_system": "...", "sent_at": "...", "atomic": false},
  "table":   "ref_currency",          # reference-data and bulk-load only
  "records": [ {...}, ... ]
}
"""
import hashlib
import json
import re
import time
from datetime import datetime, timezone

from . import db, vocab
from .db import Issues, model

MAX_RECORDS = 5000


# =========================================================================== helpers
class Tally:
    def __init__(self):
        self.t = {}

    def add(self, table, action):
        d = self.t.setdefault(table, {})
        d[action] = d.get(action, 0) + 1

    def as_dict(self):
        return self.t


def as_list(v, iss, path):
    if v is None:
        return []
    if isinstance(v, dict):
        return [v]
    if isinstance(v, list):
        return v
    iss.err(path, "INVALID_TYPE", "expected an object or an array of objects")
    return []


def match_id(conn, table, idcol, match):
    """Find an existing row by natural attributes (NULL-safe) – used to dedupe child rows without ids."""
    w = " AND ".join(f'"{c}" IS ?' for c in match)
    r = conn.execute(f'SELECT "{idcol}" FROM "{table}" WHERE {w} LIMIT 1', list(match.values())).fetchone()
    return r[0] if r else None


def up(conn, table, data, iss, path, tl, **kw):
    action, pk = db.upsert(conn, table, data, iss, path, rule=RULES.get(table), **kw)
    if action:
        tl.add(table, action)
    return action, pk


def iban_ok(s):
    s = re.sub(r"\s+", "", s).upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", s):
        return False
    return int("".join(str(int(ch, 36)) for ch in s[4:] + s[:4])) % 97 == 1


BIC_RE = re.compile(r"^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?$")


def _future(iss, path, name, value):
    if value and value > str(db.horizon()):
        iss.err(db._p(path, name), "FUTURE_DATE", f"{name} {value} is in the future")


# =========================================================================== business rules
# signature: rule(conn, merged, existing, iss, path)
def rule_account(conn, m, ex, iss, p):
    _future(iss, p, "open_date", m.get("open_date"))
    if m.get("open_date") and m.get("closed_date") and m["closed_date"] < m["open_date"]:
        iss.err(db._p(p, "closed_date"), "DATE_ORDER", "closed_date is before open_date")
    if m.get("account_status") == "CLOSED" and not m.get("closed_date"):
        iss.err(db._p(p, "closed_date"), "CLOSED_DATE_REQUIRED", "closed_date is required when account_status = CLOSED")
    if m.get("closed_date") and m.get("account_status") not in (None, "CLOSED"):
        iss.warn(db._p(p, "account_status"), "STATUS_DATE_INCONSISTENT", "closed_date is set but account_status is not CLOSED")


def rule_counterparty(conn, m, ex, iss, p):
    iban = m.get("account_iban")
    if iban:
        if not iban_ok(iban):
            iss.err(db._p(p, "account_iban"), "INVALID_IBAN", f"{iban!r} fails the IBAN mod-97 check")
        elif m.get("country_code") and re.sub(r"\s", "", iban)[:2].upper() != m["country_code"]:
            iss.warn(db._p(p, "account_iban"), "IBAN_COUNTRY_MISMATCH",
                     f"IBAN country {iban[:2].upper()} differs from counterparty country {m['country_code']}")
    for f in ("bank_bic_or_code", "intermediary_bank_bic"):
        v = m.get(f)
        if v and f == "intermediary_bank_bic" and not BIC_RE.match(v):
            iss.warn(db._p(p, f), "INVALID_BIC", f"{v!r} is not a valid BIC")
        elif v and f == "bank_bic_or_code" and len(v) in (8, 11) and v.isalnum() and not BIC_RE.match(v):
            iss.warn(db._p(p, f), "INVALID_BIC", f"{v!r} looks like a BIC but has an invalid structure")
    if m.get("lei") and len(m["lei"]) != 20:
        iss.warn(db._p(p, "lei"), "INVALID_LEI", "LEI should be 20 characters")
    if m.get("date_of_birth") and m["date_of_birth"] > str(db.today()):
        iss.err(db._p(p, "date_of_birth"), "FUTURE_DATE", "date_of_birth is in the future")


def rule_transaction(conn, m, ex, iss, p):
    _future(iss, p, "execution_date", m.get("execution_date"))
    for f in ("amount_eur", "amount_original"):
        if m.get(f) is not None and m[f] < 0:
            iss.err(db._p(p, f), "NEGATIVE_AMOUNT", f"{f} must be >= 0 (the sign is carried by 'direction')")
    if m.get("currency_code") == "EUR" and None not in (m.get("amount_eur"), m.get("amount_original")) \
            and abs(m["amount_eur"] - m["amount_original"]) > 0.005:
        iss.err(db._p(p, "amount_eur"), "CURRENCY_MISMATCH", "currency is EUR but amount_eur != amount_original")
    acc = conn.execute("SELECT account_status, closed_date, open_date FROM account WHERE account_id=?",
                       [m.get("account_id")]).fetchone()
    if acc and m.get("execution_date"):
        if acc["closed_date"] and m["execution_date"] > acc["closed_date"]:
            iss.warn(db._p(p, "execution_date"), "TXN_ON_CLOSED_ACCOUNT", f"account closed on {acc['closed_date']}")
        if acc["open_date"] and m["execution_date"] < acc["open_date"]:
            iss.warn(db._p(p, "execution_date"), "TXN_BEFORE_ACCOUNT_OPEN", f"account opened on {acc['open_date']}")


def rule_alert(conn, m, ex, iss, p):
    if m.get("status") == "CLOSED" and not m.get("alert_closure_status"):
        iss.err(db._p(p, "alert_closure_status"), "CLOSURE_STATUS_REQUIRED",
                "alert_closure_status is required when status = CLOSED")
    if m.get("alert_closure_status") and m.get("status") not in (None, "CLOSED"):
        iss.warn(db._p(p, "alert_closure_status"), "STATUS_INCONSISTENT", "closure status set but alert is not CLOSED")


def rule_kyc(conn, m, ex, iss, p):
    _future(iss, p, "effective_date", m.get("effective_date"))
    _future(iss, p, "last_kyc_review_date", m.get("last_kyc_review_date"))
    if m.get("address_id") is not None:
        r = conn.execute("SELECT party_id FROM party_address WHERE address_id=?", [m["address_id"]]).fetchone()
        if r and r[0] != m.get("party_id"):
            iss.err(db._p(p, "address_id"), "ADDRESS_PARTY_MISMATCH", "address belongs to another party")
    if m.get("pep_flag") and m.get("customer_risk_rating") == "LOW":
        iss.warn(db._p(p, "customer_risk_rating"), "PEP_LOW_RISK", "a PEP is rated LOW risk – review the rating")


def rule_relationship(conn, m, ex, iss, p):
    if m.get("party_to_party_id") is not None and m.get("party_id") == m["party_to_party_id"]:
        iss.err(db._p(p, "party_to_party_id"), "SELF_RELATIONSHIP", "a party cannot be related to itself")
    o = m.get("ownership_percentage")
    if o is not None and not 0 <= o <= 100:
        iss.err(db._p(p, "ownership_percentage"), "OUT_OF_RANGE", "ownership_percentage must be between 0 and 100")
    if m.get("start_date") and m.get("end_date") and m["end_date"] < m["start_date"]:
        iss.err(db._p(p, "end_date"), "DATE_ORDER", "end_date is before start_date")


def rule_related_person(conn, m, ex, iss, p):
    o = m.get("ownership_percentage")
    if o is not None and not 0 <= o <= 100:
        iss.err(db._p(p, "ownership_percentage"), "OUT_OF_RANGE", "ownership_percentage must be between 0 and 100")


def rule_person(conn, m, ex, iss, p):
    if m.get("birth_date") and m["birth_date"] > str(db.today()):
        iss.err(db._p(p, "birth_date"), "FUTURE_DATE", "birth_date is in the future")
    if m.get("birth_date") and m.get("death_date") and m["death_date"] < m["birth_date"]:
        iss.err(db._p(p, "death_date"), "DATE_ORDER", "death_date is before birth_date")


def rule_org(conn, m, ex, iss, p):
    _future(iss, p, "incorporation_date", m.get("incorporation_date"))


def rule_fraud(conn, m, ex, iss, p):
    if m.get("fraud_score") is not None and m["fraud_score"] < 0:
        iss.err(db._p(p, "fraud_score"), "OUT_OF_RANGE", "fraud_score cannot be negative")


def rule_threshold(conn, m, ex, iss, p):
    if m.get("threshold_amount") is not None and m["threshold_amount"] <= 0:
        iss.err(db._p(p, "threshold_amount"), "OUT_OF_RANGE", "threshold_amount must be > 0")


RULES = {
    "account": rule_account, "counterparty": rule_counterparty, "transaction": rule_transaction,
    "alert": rule_alert, "party_kyc": rule_kyc, "party_relationship": rule_relationship,
    "counterparty_external_related_person": rule_related_person, "person": rule_person,
    "organization": rule_org, "fraud_signal": rule_fraud, "ref_reporting_threshold": rule_threshold,
}


# =========================================================================== handlers
# handler(conn, rec, iss, tl, path='') -> key string (or None on failure)
def _obj(rec, iss, path):
    if not isinstance(rec, dict):
        iss.err(path, "INVALID_TYPE", "record must be an object")
        return False
    return True


def h_table_factory(table):
    def h(conn, rec, iss, tl, path=""):
        if not _obj(rec, iss, path):
            return None
        _, pk = up(conn, table, rec, iss, path, tl)
        return db.pk_label(table, pk) if pk else None
    return h


PARTY_NESTED = ("person", "organization", "kyc", "addresses", "contacts", "relationships", "relationship_managers")


def h_party(conn, rec, iss, tl, path=""):
    if not _obj(rec, iss, path):
        return None
    base = {k: v for k, v in rec.items() if k not in PARTY_NESTED}
    _, pk = up(conn, "party", base, iss, path, tl)
    if not pk:
        return None
    pid = pk["party_id"]
    # the model no longer has party.party_type: a party is a person XOR an organization (sub-record)
    if rec.get("person") is not None and rec.get("organization") is not None:
        iss.err(db._p(path, "organization"), "SUBTYPE_CONFLICT", "a party is either a 'person' or an 'organization', not both")
    else:
        for key in ("person", "organization"):
            if rec.get(key) is not None and _obj(rec[key], iss, db._p(path, key)):
                other = "organization" if key == "person" else "person"
                if conn.execute(f'SELECT 1 FROM "{other}" WHERE party_id=?', [pid]).fetchone():
                    iss.err(db._p(path, key), "SUBTYPE_CONFLICT", f"party {pid} is already stored as an {other}")
                else:
                    up(conn, key, rec[key], iss, db._p(path, key), tl, fill={"party_id": pid})
    if iss.ok and not any(conn.execute(f'SELECT 1 FROM "{x}" WHERE party_id=?', [pid]).fetchone() for x in ("person", "organization")):
        iss.warn(path, "MISSING_SUBTYPE", "neither a 'person' nor an 'organization' record exists for this party yet")
    addr_ids = []
    for i, a in enumerate(as_list(rec.get("addresses"), iss, db._p(path, "addresses"))):
        pa = db._p(path, f"addresses[{i}]")
        if not _obj(a, iss, pa):
            addr_ids.append(None)
            continue
        a = dict(a)
        if a.get("address_id") in (None, ""):
            f = match_id(conn, "party_address", "address_id", dict(
                party_id=pid, street=a.get("street"), zip_code=a.get("zip_code"), city=a.get("city"),
                country_code=(a.get("country_code") or "").upper() or None))
            if f:
                a["address_id"] = f
        _, apk = up(conn, "party_address", a, iss, pa, tl, fill={"party_id": pid})
        addr_ids.append(apk["address_id"] if apk else None)
    for i, c in enumerate(as_list(rec.get("contacts"), iss, db._p(path, "contacts"))):
        pc = db._p(path, f"contacts[{i}]")
        if not _obj(c, iss, pc):
            continue
        c = dict(c)
        if c.get("contact_id") in (None, ""):
            f = match_id(conn, "party_contact", "contact_id", dict(party_id=pid, email=c.get("email"), phone=c.get("phone")))
            if f:
                c["contact_id"] = f
        up(conn, "party_contact", c, iss, pc, tl, fill={"party_id": pid})
    for i, k in enumerate(as_list(rec.get("kyc"), iss, db._p(path, "kyc"))):
        pk_ = db._p(path, f"kyc[{i}]")
        if not _obj(k, iss, pk_):
            continue
        k = dict(k)
        idx = k.pop("address_index", None)
        if idx is not None:
            if not isinstance(idx, int) or not 0 <= idx < len(addr_ids) or addr_ids[idx] is None:
                iss.err(db._p(pk_, "address_index"), "INVALID_REFERENCE", f"address_index {idx!r} does not match an address in this record")
            else:
                k["address_id"] = addr_ids[idx]
        up(conn, "party_kyc", k, iss, pk_, tl, fill={"party_id": pid})
    for i, r in enumerate(as_list(rec.get("relationships"), iss, db._p(path, "relationships"))):
        pr = db._p(path, f"relationships[{i}]")
        if _obj(r, iss, pr):
            up(conn, "party_relationship", r, iss, pr, tl, fill={"party_id": pid})
    for i, r in enumerate(as_list(rec.get("relationship_managers"), iss, db._p(path, "relationship_managers"))):
        pr = db._p(path, f"relationship_managers[{i}]")
        if _obj(r, iss, pr):
            up(conn, "relationship_manager", r, iss, pr, tl, fill={"party_id": pid})
    return pid


def h_account(conn, rec, iss, tl, path=""):
    if not _obj(rec, iss, path):
        return None
    base = {k: v for k, v in rec.items() if k not in ("products", "product")}
    _, pk = up(conn, "account", base, iss, path, tl)
    if not pk:
        return None
    aid = pk["account_id"]
    holder = conn.execute("SELECT main_account_holder_party_id FROM account WHERE account_id=?", [aid]).fetchone()[0]
    prods = as_list(rec.get("products"), iss, db._p(path, "products")) + as_list(rec.get("product"), iss, db._p(path, "product"))
    for i, pr in enumerate(prods):
        pp = db._p(path, f"products[{i}]")
        if _obj(pr, iss, pp):
            pr = dict(pr)
            if holder and pr.get("main_account_holder_party_id") is None:
                pr["main_account_holder_party_id"] = holder
            up(conn, "product", pr, iss, pp, tl, fill={"account_id": aid})
    return aid


def h_counterparty(conn, rec, iss, tl, path=""):
    if not _obj(rec, iss, path):
        return None
    base = {k: v for k, v in rec.items() if k not in ("external_profile", "related_persons")}
    _, pk = up(conn, "counterparty", base, iss, path, tl)
    if not pk:
        return None
    cid = pk["counterparty_id"]
    if rec.get("external_profile") is not None and _obj(rec["external_profile"], iss, db._p(path, "external_profile")):
        up(conn, "counterparty_external_profile", rec["external_profile"], iss, db._p(path, "external_profile"), tl,
           fill={"counterparty_id": cid})
    rps = as_list(rec.get("related_persons"), iss, db._p(path, "related_persons"))
    if rps and not conn.execute("SELECT 1 FROM counterparty_external_profile WHERE counterparty_id=?", [cid]).fetchone():
        iss.err(db._p(path, "related_persons"), "PROFILE_REQUIRED",
                "related persons hang off counterparty_external_profile: provide 'external_profile' first")
        rps = []
    for i, r in enumerate(rps):
        pr = db._p(path, f"related_persons[{i}]")
        if not _obj(r, iss, pr):
            continue
        r = dict(r)
        if r.get("related_person_id") in (None, ""):
            f = match_id(conn, "counterparty_external_related_person", "related_person_id",
                         dict(counterparty_id=cid, role=(r.get("role") or "").upper() or None, person_name=r.get("person_name")))
            if f:
                r["related_person_id"] = f
        up(conn, "counterparty_external_related_person", r, iss, pr, tl, fill={"counterparty_id": cid})
    return cid


TXN_NESTED = ("counterparty", "counterparties", "card", "cash", "cheque", "wallet", "digital_forensics")
TXN_MODULES = (("card", "transaction_card_detail"), ("cash", "transaction_cash_detail"),
               ("cheque", "transaction_cheque_detail"), ("wallet", "transaction_wallet_detail"))


def h_transaction(conn, rec, iss, tl, path=""):
    if not _obj(rec, iss, path):
        return None
    base = {k: v for k, v in rec.items() if k not in TXN_NESTED}
    if rec.get("counterparty") is not None:
        cid = h_counterparty(conn, rec["counterparty"], iss, tl, db._p(path, "counterparty"))
        if cid:
            if base.get("counterparty_id") not in (None, cid):
                iss.err(db._p(path, "counterparty_id"), "KEY_MISMATCH", "counterparty_id differs from the inline counterparty")
            base["counterparty_id"] = cid
    _, pk = up(conn, "transaction", base, iss, path, tl)
    if not pk:
        return None
    tid = pk["transaction_id"]
    trow = conn.execute('SELECT t.*, a.main_account_holder_party_id AS holder FROM "transaction" t '
                        "JOIN account a USING(account_id) WHERE transaction_id=?", [tid]).fetchone()
    for key, tbl in TXN_MODULES:
        if rec.get(key) is not None and _obj(rec[key], iss, db._p(path, key)):
            up(conn, tbl, rec[key], iss, db._p(path, key), tl, fill={"transaction_id": tid})
    if rec.get("card") is not None and trow["channel"] not in (None, "CARD_POS", "CARD_ECOM", "ATM"):
        iss.warn(db._p(path, "card"), "CHANNEL_MODULE_MISMATCH", f"card detail supplied but channel is {trow['channel']}")
    if rec.get("cash") is not None and trow["operation_subtype"] not in (None, "CASH_DEPOSIT", "CASH_WITHDRAWAL"):
        iss.warn(db._p(path, "cash"), "CHANNEL_MODULE_MISMATCH", f"cash detail supplied but operation_subtype is {trow['operation_subtype']}")
    df = rec.get("digital_forensics")
    if df is not None and _obj(df, iss, db._p(path, "digital_forensics")):
        df = dict(df)
        pdf = db._p(path, "digital_forensics")
        ds = df.pop("device_session", None)
        if ds is not None and _obj(ds, iss, db._p(pdf, "device_session")):
            ds = dict(ds)
            if ds.get("party_id") is None:
                ds["party_id"] = trow["holder"]
            _, dpk = up(conn, "device_session", ds, iss, db._p(pdf, "device_session"), tl)
            if dpk:
                df["session_id"] = dpk["session_id"]
        up(conn, "transaction_digital_forensics", df, iss, pdf, tl, fill={"transaction_id": tid})
    if "counterparties" in rec:
        conn.execute("DELETE FROM transaction_counterparty WHERE transaction_id=?", [tid])
        for i, tp in enumerate(as_list(rec.get("counterparties"), iss, db._p(path, "counterparties"))):
            pp = db._p(path, f"counterparties[{i}]")
            if not _obj(tp, iss, pp):
                continue
            tp = dict(tp)
            inline = tp.pop("counterparty", None)
            if inline is not None:
                cid = h_counterparty(conn, inline, iss, tl, db._p(pp, "counterparty"))
                if cid:
                    tp["counterparty_id"] = cid
            up(conn, "transaction_counterparty", tp, iss, pp, tl, fill={"transaction_id": tid})
    if iss.ok:
        conn.execute("UPDATE account SET last_transaction_date=? WHERE account_id=? AND "
                     "(last_transaction_date IS NULL OR last_transaction_date < ?)",
                     [trow["execution_date"], trow["account_id"], trow["execution_date"]])
    return tid


ALERT_NESTED = ("transaction_ids", "fraud_signals")


def h_alert(conn, rec, iss, tl, path=""):
    if not _obj(rec, iss, path):
        return None
    base = {k: v for k, v in rec.items() if k not in ALERT_NESTED}
    _, pk = up(conn, "alert", base, iss, path, tl)
    if not pk:
        return None
    aid, party = pk["alert_id"], pk["party_id"]
    tids = rec.get("transaction_ids")
    if tids is not None and not isinstance(tids, list):
        iss.err(db._p(path, "transaction_ids"), "INVALID_TYPE", "expected an array of transaction ids")
        tids = []
    for i, tid in enumerate(tids or []):
        pt = db._p(path, f"transaction_ids[{i}]")
        _, tpk = up(conn, "alert_transaction", {"alert_id": aid, "transaction_id": tid}, iss, pt, tl)
        if tpk:
            holder = conn.execute('SELECT a.main_account_holder_party_id FROM "transaction" t JOIN account a USING(account_id) '
                                  "WHERE t.transaction_id=?", [tid]).fetchone()
            if holder and holder[0] and holder[0] != party:
                iss.warn(pt, "ALERT_PARTY_MISMATCH", f"transaction belongs to account holder {holder[0]}, alert party is {party}")
    for i, fs in enumerate(as_list(rec.get("fraud_signals"), iss, db._p(path, "fraud_signals"))):
        pf = db._p(path, f"fraud_signals[{i}]")
        if not _obj(fs, iss, pf):
            continue
        fs = dict(fs)
        if fs.get("fraud_signal_id") in (None, ""):
            f = match_id(conn, "fraud_signal", "fraud_signal_id", dict(
                alert_id=aid, account_id=fs.get("account_id"), fraud_score=fs.get("fraud_score"),
                fraud_alert_closure_status=fs.get("fraud_alert_closure_status")))
            if f:
                fs["fraud_signal_id"] = f
        up(conn, "fraud_signal", fs, iss, pf, tl, fill={"alert_id": aid})
    return f"{aid}/{party}"


def h_compliance_list(conn, rec, iss, tl, path=""):
    if not _obj(rec, iss, path):
        return None
    base = {k: v for k, v in rec.items() if k != "entries"}
    _, pk = up(conn, "compliance_list", base, iss, path, tl)
    if not pk:
        return None
    lid = pk["list_id"]
    for i, e in enumerate(as_list(rec.get("entries"), iss, db._p(path, "entries"))):
        pe = db._p(path, f"entries[{i}]")
        if not _obj(e, iss, pe):
            continue
        e = dict(e)
        if e.get("entry_id") in (None, ""):
            f = match_id(conn, "compliance_list_entry", "entry_id", dict(
                list_id=lid, entity_name=e.get("entity_name"), identifier=e.get("identifier")))
            if f:
                e["entry_id"] = f
        up(conn, "compliance_list_entry", e, iss, pe, tl, fill={"list_id": lid})
    return lid


# =========================================================================== registry
REFERENCE_TABLES = sorted(
    [t for t, v in model().items() if v["category"] == "Reference data" and not t.startswith("compliance_")]
    + ["branch", "cash_terminal"])

IFACES = {
    "party": dict(
        title="Party & KYC", handler=h_party, endpoint="/api/inbound/party", needs_table=False,
        description="Customer master data: party (+person | organization), addresses, contacts, KYC snapshots, account-level party relationships (UBO / shareholder / director), relationship managers. Upsert keyed on party_id.",
        notes=["Upsert: omitted fields keep their stored value; an explicit null clears it.",
               "'kyc[].address_index' points at an entry of 'addresses' in the same record.",
               "Addresses/contacts without an id are matched on their natural attributes to avoid duplicates.",
               "A party is a person XOR an organization: send exactly one of 'person' / 'organization' (the model has no party_type any more).",
               "'relationships[]' are keyed (party_id, account_id, relation_type): the account must already exist, so load accounts first or send relationships in a second message. party_to_party_id (beneficial owner) is optional.",
               "'relationship_managers[]' are per party (relationship_manager is keyed rm_id + party_id).",
               "relation_type uses the model's spelling: UBO | SHAREHODLER | EXECUTIVE_DIRECTOR (sic)."],
        sections=[("records[]", "party", "1", []), ("records[].person", "person", "0..1", ["party_id"]),
                  ("records[].organization", "organization", "0..1", ["party_id"]),
                  ("records[].addresses[]", "party_address", "0..n", ["party_id"]),
                  ("records[].contacts[]", "party_contact", "0..n", ["party_id"]),
                  ("records[].kyc[]", "party_kyc", "0..n", ["party_id"]),
                  ("records[].relationships[]", "party_relationship", "0..n", ["party_id"]),
                  ("records[].relationship_managers[]", "relationship_manager", "0..n", ["party_id"])]),
    "account": dict(
        title="Account & Product", handler=h_account, endpoint="/api/inbound/account", needs_table=False,
        description="Accounts with their products. Upsert keyed on account_id.",
        notes=["Products inherit the account's main holder when 'main_account_holder_party_id' is omitted.",
               "CLOSED accounts require closed_date; closed_date >= open_date."],
        sections=[("records[]", "account", "1", []), ("records[].products[]", "product", "0..n", ["account_id"])]),
    "counterparty": dict(
        title="Counterparty & external profile", handler=h_counterparty, endpoint="/api/inbound/counterparty", needs_table=False,
        description="External counterparties (banks, merchants, individuals) with optional enrichment profile and related persons.",
        notes=["IBAN is validated with mod-97; BIC / LEI shapes and IBAN-vs-country consistency raise warnings.",
               "related_persons require an external_profile (provided or already stored)."],
        sections=[("records[]", "counterparty", "1", []),
                  ("records[].external_profile", "counterparty_external_profile", "0..1", ["counterparty_id"]),
                  ("records[].related_persons[]", "counterparty_external_related_person", "0..n", ["counterparty_id"])]),
    "transaction": dict(
        title="Transaction", handler=h_transaction, endpoint="/api/inbound/transaction", needs_table=False,
        description="Transactions with counterparty roles and channel-specific modules (card, cash, cheque, wallet, digital forensics). Upsert keyed on transaction_id.",
        notes=["Amounts are positive; 'direction' (D/C) carries the sign. EUR transactions must have amount_eur = amount_original.",
               "'counterparties[]' (role + counterparty_id) replaces the stored transaction_counterparty rows.",
               "'counterparty' / 'counterparties[].counterparty' may carry a full inline counterparty (created or updated first).",
               "Side effect: every transaction advances account.last_transaction_date (the model no longer has a transaction status)."],
        sections=[("records[]", "transaction", "1", []),
                  ("records[].counterparty", "counterparty", "0..1", []),
                  ("records[].counterparties[]", "transaction_counterparty", "0..n", ["transaction_id"]),
                  ("records[].card", "transaction_card_detail", "0..1", ["transaction_id"]),
                  ("records[].cash", "transaction_cash_detail", "0..1", ["transaction_id"]),
                  ("records[].cheque", "transaction_cheque_detail", "0..1", ["transaction_id"]),
                  ("records[].wallet", "transaction_wallet_detail", "0..1", ["transaction_id"]),
                  ("records[].digital_forensics", "transaction_digital_forensics", "0..1", ["transaction_id"]),
                  ("records[].digital_forensics.device_session", "device_session", "0..1", [])]),
    "alert": dict(
        title="Alert & fraud signal", handler=h_alert, endpoint="/api/inbound/alert", needs_table=False,
        description="Detection-engine alerts (e.g. the Wave-1 vendor) with the transactions that triggered them and account-level fraud signals. Upsert keyed on (alert_id, party_id).",
        notes=["status = CLOSED requires alert_closure_status.",
               "alert_transaction.alert_id and fraud_signal.alert_id are 'soft' FKs in the model (they point at half of alert's composite PK); the interface enforces them.",
               "A transaction owned by a different account holder than the alert party raises a warning."],
        sections=[("records[]", "alert", "1", []),
                  ("records[].fraud_signals[]", "fraud_signal", "0..n", ["alert_id"])],
        extra_fields=[("records[].transaction_ids[]", "array of transaction_id strings → alert_transaction")]),
    "compliance-list": dict(
        title="Compliance list", handler=h_compliance_list, endpoint="/api/inbound/compliance-list", needs_table=False,
        description="Sanctions / PEP / internal watch-lists with their entries (Regliss, GFS, OneKYC…).",
        notes=["Entries without entry_id are matched on (list_id, entity_name, identifier)."],
        sections=[("records[]", "compliance_list", "1", []),
                  ("records[].entries[]", "compliance_list_entry", "0..n", ["list_id"])]),
    "reference-data": dict(
        title="Reference data", handler=None, endpoint="/api/inbound/reference-data", needs_table=True,
        allowed_tables=REFERENCE_TABLES,
        description="Reference / static data feeds: ref_* tables plus branch and cash_terminal. Send parents before children (e.g. ref_currency before ref_banknote).",
        notes=["Top-level 'table' selects the target; each record is a flat row of that table."],
        sections=[]),
    "bulk-load": dict(
        title="Bulk load (any table)", handler=None, endpoint="/api/inbound/bulk-load", needs_table=True,
        allowed_tables=list(model()),
        description="Generic flat loader for any CDM table: validation, FK checks and business rules still apply. Also accepts text/csv bodies.",
        notes=["POST application/json with 'table' + 'records', or POST text/csv to /api/inbound/bulk-load?table=<name>&message_id=<id>."],
        sections=[]),
}


# =========================================================================== processing
def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hash(env):
    e = json.loads(json.dumps(env, sort_keys=True))
    if isinstance(e.get("header"), dict):
        e["header"].pop("sent_at", None)
    return hashlib.sha256(json.dumps(e, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _log(conn, resp, name, env, http, h, dur):
    hdr = env.get("header") if isinstance(env, dict) and isinstance(env.get("header"), dict) else {}
    conn.execute(
        "INSERT INTO _inbound_message (message_id, interface, source_system, received_at, status, http_status, payload_hash,"
        " received, accepted, rejected, duration_ms, request, response) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [str(hdr.get("message_id") or ""), name, hdr.get("source_system"), resp.get("processed_at"), resp["status"], http, h,
         resp.get("received"), resp.get("accepted"), resp.get("rejected"), round(dur, 1),
         json.dumps(env, ensure_ascii=False, default=str), json.dumps(resp, ensure_ascii=False)])


def process(conn, name, env, *, query_table=None):
    """Process one message. Returns (http_status, response_dict)."""
    t0 = time.perf_counter()
    iface = IFACES.get(name)
    if not iface:
        return 404, dict(status="REJECTED", errors=[dict(path="", code="UNKNOWN_INTERFACE", message=f"no such interface: {name}")])
    resp = dict(interface=name, message_id=None, status="REJECTED", received=0, accepted=0, rejected=0,
                processed_at=_now(), results=[], errors=[], warnings=[])

    def finish(http, h=None):
        resp["duration_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        if resp["status"] != "DUPLICATE" or True:
            _log(conn, resp, name, env if isinstance(env, dict) else {"raw": str(env)[:2000]}, http, h, resp["duration_ms"])
        return http, resp

    def reject(code, msg, path="", http=400):
        resp["errors"].append(dict(path=path, code=code, message=msg))
        resp["status"] = "REJECTED"
        return finish(http)

    if not isinstance(env, dict):
        return reject("INVALID_ENVELOPE", "body must be a JSON object")
    hdr = env.get("header")
    if not isinstance(hdr, dict):
        return reject("INVALID_ENVELOPE", "'header' object is required", "header")
    mid = hdr.get("message_id")
    resp["message_id"] = mid if isinstance(mid, str) else None
    if not isinstance(mid, str) or not mid.strip() or len(mid) > 100:
        return reject("MESSAGE_ID_REQUIRED", "header.message_id must be a non-empty string (max 100 chars)", "header.message_id")
    unknown = [k for k in env if k not in ("header", "records", "table")]
    if unknown:
        return reject("INVALID_ENVELOPE", f"unexpected top-level field(s): {', '.join(unknown)}", unknown[0])
    recs = env.get("records")
    if not isinstance(recs, list) or not recs:
        return reject("RECORDS_REQUIRED", "'records' must be a non-empty array", "records")
    if len(recs) > MAX_RECORDS:
        return reject("PAYLOAD_TOO_LARGE", f"max {MAX_RECORDS} records per message", "records", 413)
    table = None
    if iface["needs_table"]:
        table = env.get("table") or query_table
        if table not in iface["allowed_tables"]:
            return reject("INVALID_TABLE", f"'table' must be one of: {', '.join(iface['allowed_tables'])}", "table")
    elif "table" in env:
        return reject("INVALID_ENVELOPE", "'table' is not used by this interface", "table")

    h = _hash(env)
    prev = conn.execute("SELECT payload_hash, response FROM _inbound_message WHERE message_id=? AND interface=? "
                        "AND status IN ('ACCEPTED','PARTIAL') ORDER BY seq LIMIT 1", [mid, name]).fetchone()
    if prev:
        if prev["payload_hash"] == h:
            old = json.loads(prev["response"])
            resp.update(status="DUPLICATE", received=old.get("received"), accepted=0, rejected=0,
                        original_processed_at=old.get("processed_at"), original_status=old.get("status"),
                        results=old.get("results", []))
            return finish(200, h)
        return reject("MESSAGE_ID_CONFLICT", "message_id was already processed with a different payload", "header.message_id", 409)

    atomic = hdr.get("atomic") is True
    handler = iface["handler"] or h_table_factory(table)
    tl_all = Tally()
    conn.execute("BEGIN IMMEDIATE")
    try:
        for i, rec in enumerate(recs):
            iss, tl = Issues(), Tally()
            conn.execute("SAVEPOINT rec")
            try:
                key = handler(conn, rec, iss, tl)
            except Exception as ex:  # DB constraint or unexpected - never leak a 500 to the sender
                iss.err("", "PROCESSING_ERROR", f"{type(ex).__name__}: {ex}")
                key = None
            if iss.ok:
                conn.execute("RELEASE rec")
                for tb, acts in tl.as_dict().items():
                    for a, n in acts.items():
                        for _ in range(n):
                            tl_all.add(tb, a)
                status = "ACCEPTED"
            else:
                conn.execute("ROLLBACK TO rec")
                conn.execute("RELEASE rec")
                status = "REJECTED"
            if key is None and isinstance(rec, dict) and not iss.ok:
                pkn = model()[iface.get("root_table") or table or {"party": "party", "account": "account", "counterparty": "counterparty",
                      "transaction": "transaction", "alert": "alert", "compliance-list": "compliance_list"}[name]]["pk"]
                key = "/".join(str(rec.get(c)) for c in pkn if rec.get(c) is not None) or None
            resp["results"].append(dict(index=i, key=key, status=status, written=tl.as_dict() if iss.ok else {},
                                        errors=iss.errors, warnings=iss.warnings))
        n_acc = sum(r["status"] == "ACCEPTED" for r in resp["results"])
        n_rej = len(recs) - n_acc
        if atomic and n_rej:
            conn.execute("ROLLBACK")
            for r in resp["results"]:
                if r["status"] == "ACCEPTED":
                    r["status"] = "ROLLED_BACK"
                    r["written"] = {}
            resp.update(received=len(recs), accepted=0, rejected=len(recs), status="REJECTED")
            resp["errors"].append(dict(path="header.atomic", code="ATOMIC_ROLLBACK",
                                       message=f"{n_rej} record(s) failed; the whole message was rolled back"))
        else:
            conn.execute("COMMIT")
            resp.update(received=len(recs), accepted=n_acc, rejected=n_rej,
                        status="ACCEPTED" if not n_rej else ("REJECTED" if not n_acc else "PARTIAL"))
    except Exception:
        conn.execute("ROLLBACK")
        raise
    resp["written"] = tl_all.as_dict()
    resp["warnings"] = [w for r in resp["results"] for w in r["warnings"]][:50]
    return finish({"ACCEPTED": 200, "PARTIAL": 207, "REJECTED": 422}[resp["status"]], h)


# =========================================================================== contract (auto-generated from the model)
def _fieldspec(table, hide):
    t = model()[table]
    fks = {c: f'{fk["ref_table"]}.{fk["ref_cols"][0]}' for fk in t["fks"] for c in fk["cols"]}
    out = []
    for c in t["columns"]:
        if c["name"] in hide:
            continue
        ty = c["sql_type"] + (f'({c["size"]}' + (f',{c["scale"]}' if c["scale"] is not None else "") + ")" if c["size"] else "")
        if c["enum"]:
            ty = "ENUM"
        auto = len(t["pk"]) == 1 and c["pk"] and c["kind"] == "int"
        allowed = c["enum"] or vocab.VOCAB.get((table, c["name"]))
        out.append(dict(name=c["name"], type=ty, required=(not c["nullable"]) and not auto, pk=c["pk"], auto=auto,
                        fk=fks.get(c["name"]), allowed=allowed, source=c["source"], aegis=c["aegis"],
                        comment=c["comment"].split("[")[0].strip()))
    return out


def contract(name):
    i = IFACES[name]
    d = dict(name=name, title=i["title"], description=i["description"], endpoint=i["endpoint"], notes=i["notes"],
             needs_table=i["needs_table"], allowed_tables=i.get("allowed_tables"), sections=[],
             extra=i.get("extra_fields", []))
    for path, table, card, hide in i["sections"]:
        d["sections"].append(dict(path=path, table=table, cardinality=card, inherited=hide, fields=_fieldspec(table, hide)))
    return d
