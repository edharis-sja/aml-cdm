"""Self-contained interface test scenarios.

They run on an in-memory COPY of the database (so the live data is never touched), in order, and are
stateful (later scenarios build on earlier ones).  They bootstrap the reference data they need, so they
work on an empty or a seeded database.
"""
import copy
import random
import sqlite3
import time
from datetime import date, timedelta

from . import db, inbound
from .seed import make_iban

TODAY = date.today()
D = lambda n: str(TODAY - timedelta(days=n))
FUTURE = str(TODAY + timedelta(days=40))
IBAN_FR = make_iban("FR", random.Random(7))
IBAN_DE = make_iban("DE", random.Random(8))
BAD_IBAN = IBAN_FR[:-1] + ("0" if IBAN_FR[-1] != "0" else "1")


def msg(iface, records, table=None, atomic=False, mid=None):
    h = dict(source_system="SCENARIO")
    if mid:
        h["message_id"] = mid
    if atomic:
        h["atomic"] = True
    e = dict(header=h, records=records)
    if table:
        e["table"] = table
    return iface, e


def PERSON(pid, **kw):
    r = dict(party_id=pid, party_full_name="Test Person", client_local_registration_number="FR-000111222",
             person=dict(first_name="Test", last_name="Person", nationality_code="FR", birth_date="1985-02-03", customer_type="PERSON"),
             addresses=[dict(street="1 rue du Test", zip_code="75001", city="Paris", country_code="FR")],
             contacts=[dict(email=f"{pid.lower()}@example.test", phone="+33100000000")],
             kyc=[dict(effective_date=D(30), kyc_status="COMPLETE", customer_risk_rating="LOW", pep_flag=0, address_index=0)])
    r.update(kw)
    return r


def TXN(tid, **kw):
    r = dict(transaction_id=tid, account_id="TST-ACC-1", execution_date=D(2), execution_time="10:00:00", direction="D",
             amount_eur=100.0, amount_original=100.0, currency_code="EUR", operation_subtype="TRANSFER", channel="SEPA")
    r.update(kw)
    return r


def build():
    S = []

    def add(id, title, m, http=200, status="ACCEPTED", codes=(), warns=(), checks=(), note=None, rec_status=None):
        S.append(dict(id=id, title=title, interface=m[0], envelope=m[1], expect=dict(http=http, status=status, codes=list(codes), warnings=list(warns),
                                                                                       record_status=rec_status), checks=list(checks), note=note))

    # ---- reference bootstrap
    ref = lambda t, recs, mid: msg("reference-data", recs, t, mid=f"TST-{mid}")
    add("REF-01", "Load countries", ref("ref_country", [{"country_code": c} for c in ("FR", "DE", "US", "GB")], "ref-country"),
        checks=[("SELECT COUNT(*) FROM ref_country WHERE country_code IN ('FR','DE','US','GB')", 4)])
    add("REF-02", "Load currencies", ref("ref_currency", [{"currency_code": c} for c in ("EUR", "USD")], "ref-ccy"))
    add("REF-03", "Load account & product types", ref("ref_account_type", [{"account_type_code": "TST_CURRENT", "description": "Test current"}], "ref-at"))
    add("REF-04", "Load product type", ref("ref_product_type", [{"product_type_code": "TST_CARD"}], "ref-pt"))
    add("REF-05", "Load MCC", ref("ref_mcc", [{"mcc": "5411", "description": "Grocery"}], "ref-mcc"))
    add("REF-06", "relationship_manager is per party now, not a reference table", msg("reference-data", [{"rm_id": "TST-RM1", "party_id": "X"}], "relationship_manager", mid="TST-ref-rm"),
        http=400, status="REJECTED", codes=["INVALID_TABLE"])
    add("REF-07", "Branch + terminal + banknote", msg("reference-data", [{"branch_id": "TST-BR1", "branch_name": "Test branch"}], "branch", mid="TST-ref-br"))
    add("REF-08", "Cash terminal", msg("reference-data", [{"terminal_id": "TST-ATM1", "terminal_type": "ATM", "parent_branch_id": "TST-BR1", "country_code": "FR"}], "cash_terminal", mid="TST-ref-atm"))
    add("REF-09", "Banknote (FK to currency)", msg("reference-data", [{"banknote_type": "TST_EUR_50", "currency_code": "EUR", "denomination_value": 50}], "ref_banknote", mid="TST-ref-bn"))
    add("REF-10", "Reject unknown table", msg("reference-data", [{"x": 1}], "party", mid="TST-ref-bad-table"), http=400, status="REJECTED", codes=["INVALID_TABLE"])
    add("REF-11", "Reject 3-letter country code", msg("reference-data", [{"country_code": "FRA"}], "ref_country", mid="TST-ref-bad-len"),
        http=422, status="REJECTED", codes=["INVALID_LENGTH"])
    add("REF-12", "Reject child whose parent does not exist (FK)", msg("reference-data", [{"banknote_type": "X1", "currency_code": "ZZZ", "denomination_value": 5}], "ref_banknote", mid="TST-ref-fk"),
        http=422, status="REJECTED", codes=["FK_NOT_FOUND"])

    # ---- envelope
    add("ENV-01", "Reject message without header", ("party", {"records": [{}]}), http=400, status="REJECTED", codes=["INVALID_ENVELOPE"])
    add("ENV-02", "Reject missing message_id", ("party", {"header": {}, "records": [{}]}), http=400, status="REJECTED", codes=["MESSAGE_ID_REQUIRED"])
    add("ENV-03", "Reject empty records", msg("party", [], mid="TST-env-empty"), http=400, status="REJECTED", codes=["RECORDS_REQUIRED"])
    add("ENV-04", "Reject unexpected top-level field", ("party", {"header": {"message_id": "TST-env-x"}, "records": [{}], "foo": 1}), http=400, status="REJECTED", codes=["INVALID_ENVELOPE"])

    # ---- party
    add("PTY-01", "Create person with address, contact, KYC", msg("party", [PERSON("TST-P1")], mid="TST-pty-1"),
        checks=[("SELECT COUNT(*) FROM person WHERE party_id='TST-P1'", 1), ("SELECT COUNT(*) FROM party_address WHERE party_id='TST-P1'", 1),
                ("SELECT COUNT(*) FROM party_kyc WHERE party_id='TST-P1'", 1), ("SELECT address_id IS NOT NULL FROM party_kyc WHERE party_id='TST-P1'", 1)])
    add("PTY-02", "Replay identical message → DUPLICATE (idempotent)", msg("party", [PERSON("TST-P1")], mid="TST-pty-1"), status="DUPLICATE",
        checks=[("SELECT COUNT(*) FROM party WHERE party_id='TST-P1'", 1)])
    add("PTY-03", "Same message_id, different payload → 409", msg("party", [PERSON("TST-P1", new_customer_flag=1)], mid="TST-pty-1"), http=409, status="REJECTED", codes=["MESSAGE_ID_CONFLICT"])
    add("PTY-04", "Update (new message): fields change, address not duplicated", msg("party", [PERSON("TST-P1", party_full_name="Test Person Renamed")], mid="TST-pty-2"),
        checks=[("SELECT party_full_name FROM party WHERE party_id='TST-P1'", "Test Person Renamed"), ("SELECT COUNT(*) FROM party_address WHERE party_id='TST-P1'", 1)])
    add("PTY-05", "Organisation", msg("party", [dict(
        party_id="TST-O1", party_full_name="Test Org SA", organization=dict(legal_name="Test Org SA", incorporation_date="2010-01-01", turnover=1200000.0, country_of_business_code="FR"))], mid="TST-pty-3"),
        checks=[("SELECT COUNT(*) FROM organization WHERE party_id='TST-O1'", 1)])
    add("PTY-06", "Several nested defects reported together; nothing is persisted", msg("party", [dict(
        party_id="TST-BAD", party_full_name="Bad", person=dict(first_name="No"), organization=dict(legal_name="Both"),
        kyc=[dict(effective_date="2026-13-45", customer_risk_rating="EXTREME", bogus=1)])], mid="TST-pty-bad"), http=422, status="REJECTED",
        codes=["UNKNOWN_FIELD", "SUBTYPE_CONFLICT", "INVALID_DATE", "INVALID_VALUE"], checks=[("SELECT COUNT(*) FROM party WHERE party_id='TST-BAD'", 0)])
    add("PTY-06b", "Unknown top-level field (party_type was removed from the model)", msg("party", [dict(party_id="TST-BAD3", party_type="PERSON")], mid="TST-pty-bad3"),
        http=422, status="REJECTED", codes=["UNKNOWN_FIELD"])
    add("PTY-07", "Person already stored cannot also become an organization", msg("party", [dict(party_id="TST-P1", organization=dict(legal_name="Oops"))], mid="TST-pty-conflict"),
        http=422, status="REJECTED", codes=["SUBTYPE_CONFLICT"])
    add("PTY-08", "Decimal precision (3 places) on person.revenues", msg("party", [dict(party_id="TST-P8", person=dict(first_name="D", revenues=10.123))], mid="TST-pty-dec"),
        http=422, status="REJECTED", codes=["INVALID_DECIMAL"])
    add("PTY-09", "Partial acceptance (1 good + 1 bad) → 207", msg("party", [PERSON("TST-P2"), dict(party_id="TST-P3", nickname="x")], mid="TST-pty-partial"),
        http=207, status="PARTIAL", codes=["UNKNOWN_FIELD"], checks=[("SELECT COUNT(*) FROM party WHERE party_id IN ('TST-P2','TST-P3')", 1)])
    add("PTY-10", "atomic=true: one bad record rolls back the whole message", msg("party", [PERSON("TST-P4"), dict(party_id="TST-P5", nickname="x")], atomic=True, mid="TST-pty-atomic"),
        http=422, status="REJECTED", codes=["ATOMIC_ROLLBACK", "UNKNOWN_FIELD"], checks=[("SELECT COUNT(*) FROM party WHERE party_id IN ('TST-P4','TST-P5')", 0)])
    add("PTY-11", "Future birth date", msg("party", [PERSON("TST-P6", person=dict(first_name="F", last_name="F", birth_date=FUTURE))], mid="TST-pty-future"),
        http=422, status="REJECTED", codes=["FUTURE_DATE"])
    add("PTY-13", "Warning: unknown legal form (implicit reference, no FK in the model)", msg("party", [dict(
        party_id="TST-O2", organization=dict(legal_name="Odd Form", legal_form_code="ZZZ"))], mid="TST-pty-lf"), warns=["REF_NOT_FOUND"])
    add("PTY-12", "Warning: party without person / organization record", msg("party", [dict(party_id="TST-P7")], mid="TST-pty-nosub"), warns=["MISSING_SUBTYPE"])

    # ---- account
    acc = lambda aid, **kw: dict(dict(account_id=aid, account_currency="EUR", account_type="TST_CURRENT", account_status="ACTIVE", open_date=D(400),
                                      main_account_holder_party_id="TST-P1"), **kw)
    add("ACC-01", "Create account + product (holder inherited)", msg("account", [acc("TST-ACC-1", products=[dict(product_id="TST-PRD-1", product_type_code="TST_CARD")])], mid="TST-acc-1"),
        checks=[("SELECT main_account_holder_party_id FROM product WHERE product_id='TST-PRD-1'", "TST-P1")])
    add("ACC-02", "CLOSED requires closed_date", msg("account", [acc("TST-ACC-X1", account_status="CLOSED")], mid="TST-acc-2"), http=422, status="REJECTED", codes=["CLOSED_DATE_REQUIRED"])
    add("ACC-03", "Unknown holder + unknown currency", msg("account", [acc("TST-ACC-X2", account_currency="XXX", main_account_holder_party_id="NOPE")], mid="TST-acc-3"),
        http=422, status="REJECTED", codes=["FK_NOT_FOUND"])
    add("ACC-04", "closed_date before open_date", msg("account", [acc("TST-ACC-X3", account_status="CLOSED", closed_date=D(900))], mid="TST-acc-4"), http=422, status="REJECTED", codes=["DATE_ORDER"])
    add("ACC-05", "Closed account (valid)", msg("account", [acc("TST-ACC-CL", account_status="CLOSED", open_date=D(500), closed_date=D(100))], mid="TST-acc-5"))
    add("ACC-06", "Currency must be exactly 3 characters", msg("account", [acc("TST-ACC-X4", account_currency="EU")], mid="TST-acc-6"), http=422, status="REJECTED", codes=["INVALID_LENGTH"])
    add("ACC-07", "Removed column is rejected (declared_income no longer exists)", msg("account", [acc("TST-ACC-X5", declared_income=10)], mid="TST-acc-7"), http=422, status="REJECTED", codes=["UNKNOWN_FIELD"])

    # ---- relationships & relationship managers (keyed on account / party)
    add("REL-01", "UBO relationship scoped to an account + beneficial owner", msg("party", [dict(party_id="TST-O1", relationships=[
        dict(account_id="TST-ACC-1", relation_type="UBO", party_to_party_id="TST-P1", ownership_percentage=60.0, status="ACTIVE"),
        dict(account_id="TST-ACC-1", relation_type="EXECUTIVE_DIRECTOR", start_date=D(500))])], mid="TST-rel-1"),
        checks=[("SELECT COUNT(*) FROM party_relationship WHERE party_id='TST-O1'", 2)])
    add("REL-02", "Model's spelling SHAREHODLER is accepted", msg("party", [dict(party_id="TST-O1", relationships=[
        dict(account_id="TST-ACC-1", relation_type="SHAREHODLER", party_to_party_id="TST-P1", ownership_percentage=5)])], mid="TST-rel-2"))
    add("REL-03", "Correct spelling SHAREHOLDER is rejected (model typo)", msg("party", [dict(party_id="TST-O1", relationships=[
        dict(account_id="TST-ACC-1", relation_type="SHAREHOLDER")])], mid="TST-rel-3"), http=422, status="REJECTED", codes=["INVALID_ENUM"],
        note="Documents the ENUM typo in party_relationship.relation_type")
    add("REL-04", "Relationship to an unknown account", msg("party", [dict(party_id="TST-O1", relationships=[dict(account_id="NOPE", relation_type="UBO")])], mid="TST-rel-4"),
        http=422, status="REJECTED", codes=["FK_NOT_FOUND"])
    add("REL-05", "Relationship to an unknown beneficial owner", msg("party", [dict(party_id="TST-O1", relationships=[dict(account_id="TST-ACC-1", relation_type="UBO", party_to_party_id="NOPE")])], mid="TST-rel-5"),
        http=422, status="REJECTED", codes=["FK_NOT_FOUND"])
    add("REL-06", "A party cannot be its own beneficial owner", msg("party", [dict(party_id="TST-O1", relationships=[dict(account_id="TST-ACC-1", relation_type="UBO", party_to_party_id="TST-O1")])], mid="TST-rel-6"),
        http=422, status="REJECTED", codes=["SELF_RELATIONSHIP"])
    add("REL-07", "Ownership above 100 %", msg("party", [dict(party_id="TST-O1", relationships=[dict(account_id="TST-ACC-1", relation_type="UBO", ownership_percentage=150)])], mid="TST-rel-7"),
        http=422, status="REJECTED", codes=["OUT_OF_RANGE"])
    add("REL-08", "Relationship manager is keyed per party", msg("party", [dict(party_id="TST-P1", relationship_managers=[dict(rm_id="TST-RM1", rm_email="rm@example.test")])], mid="TST-rel-8"),
        checks=[("SELECT COUNT(*) FROM relationship_manager WHERE party_id='TST-P1'", 1)])

    # ---- counterparty
    cp = lambda cid, **kw: dict(dict(counterparty_id=cid, name="Test Counterparty", country_code="FR", account_iban=IBAN_FR, bank_bic_or_code="TESTFRPPXXX", bank_country="FR"), **kw)
    add("CPT-01", "Counterparty with profile + related persons", msg("counterparty", [cp("TST-CP1",
        external_profile=dict(external_id="EXT-1", status="ACTIVE", shell_company_flag=0, branches=[{"city": "Paris"}]),
        related_persons=[dict(role="UBO", person_name="U. B. Owner", ownership_percentage=80), dict(role="EXECUTIVE_DIRECTOR", person_name="E. Director")])], mid="TST-cpt-1"),
        checks=[("SELECT COUNT(*) FROM counterparty_external_related_person WHERE counterparty_id='TST-CP1'", 2)])
    add("CPT-02", "Invalid IBAN checksum", msg("counterparty", [cp("TST-CP-X1", account_iban=BAD_IBAN)], mid="TST-cpt-2"), http=422, status="REJECTED", codes=["INVALID_IBAN"])
    add("CPT-03", "related_persons without profile", msg("counterparty", [cp("TST-CP-X2", related_persons=[dict(role="UBO", person_name="X")])], mid="TST-cpt-3"),
        http=422, status="REJECTED", codes=["PROFILE_REQUIRED"])
    add("CPT-04", "Warning: IBAN country ≠ counterparty country", msg("counterparty", [cp("TST-CP2", account_iban=IBAN_DE, country_code="FR")], mid="TST-cpt-4"), warns=["IBAN_COUNTRY_MISMATCH"])
    add("CPT-05", "Unknown country", msg("counterparty", [cp("TST-CP-X3", country_code="ZZ")], mid="TST-cpt-5"), http=422, status="REJECTED", codes=["FK_NOT_FOUND"])
    add("CPT-05b", "Bad related-person role", msg("counterparty", [cp("TST-CP-X4", external_profile=dict(status="ACTIVE"),
        related_persons=[dict(role="OWNER", person_name="X")])], mid="TST-cpt-5b"), http=422, status="REJECTED", codes=["INVALID_ENUM"])
    add("CPT-06", "Unknown legal form on external profile (real FK)", msg("counterparty", [cp("TST-CP3", external_profile=dict(status="ACTIVE", legal_form_code="ZZZ"))], mid="TST-cpt-6"),
        http=422, status="REJECTED", codes=["FK_NOT_FOUND"])

    # ---- transaction
    add("TXN-01", "SEPA transaction + inline counterparty + parties", msg("transaction", [TXN("TST-TX1", counterparty=dict(counterparty_id="TST-CP-INL", name="Inline Ltd", country_code="DE", account_iban=IBAN_DE),
        counterparties=[dict(role="BENEFICIARY", counterparty=dict(counterparty_id="TST-CP-INL"))])], mid="TST-txn-1"),
        checks=[("SELECT COUNT(*) FROM transaction_counterparty WHERE transaction_id='TST-TX1'", 1),
                ("SELECT COUNT(*) FROM counterparty WHERE counterparty_id='TST-CP-INL'", 1), ("SELECT last_transaction_date FROM account WHERE account_id='TST-ACC-1'", D(2))])
    add("TXN-02", "Update amount via new message (idempotent upsert)", msg("transaction", [TXN("TST-TX1", amount_eur=250.0, amount_original=250.0, counterparty_id="TST-CP-INL")], mid="TST-txn-2"),
        checks=[("SELECT amount_eur FROM \"transaction\" WHERE transaction_id='TST-TX1'", 250.0), ("SELECT COUNT(*) FROM transaction_counterparty WHERE transaction_id='TST-TX1'", 1)])
    add("TXN-03", "EUR amounts must match", msg("transaction", [TXN("TST-TX-X1", amount_eur=99.0, amount_original=100.0)], mid="TST-txn-3"), http=422, status="REJECTED", codes=["CURRENCY_MISMATCH"])
    add("TXN-04", "Removed column is rejected (transaction_status no longer exists)", msg("transaction", [TXN("TST-TX-X2", transaction_status="REJECTED")], mid="TST-txn-4"), http=422, status="REJECTED", codes=["UNKNOWN_FIELD"])
    add("TXN-05", "Negative amount", msg("transaction", [TXN("TST-TX-X3", amount_eur=-5.0, amount_original=-5.0)], mid="TST-txn-5"), http=422, status="REJECTED", codes=["NEGATIVE_AMOUNT"])
    add("TXN-06", "Future execution date", msg("transaction", [TXN("TST-TX-X4", execution_date=FUTURE)], mid="TST-txn-6"), http=422, status="REJECTED", codes=["FUTURE_DATE"])
    add("TXN-07", "Unknown account / currency / branch", msg("transaction", [TXN("TST-TX-X5", account_id="NOPE", currency_code="ZZZ", branch_id="NOPE")], mid="TST-txn-7"),
        http=422, status="REJECTED", codes=["FK_NOT_FOUND"])
    add("TXN-08", "Invalid direction", msg("transaction", [TXN("TST-TX-X6", direction="X")], mid="TST-txn-8"), http=422, status="REJECTED", codes=["INVALID_ENUM"])
    add("TXN-09", "Card transaction with card module", msg("transaction", [TXN("TST-TX-CARD", channel="CARD_POS", operation_subtype="CARD_PAYMENT", amount_eur=20.0, amount_original=20.0,
        card=dict(card_id="CRD-1", merchant_name="Test Shop", merchant_category_code="5411", merchant_country="FR", cardholder_country="FR"))], mid="TST-txn-9"),
        checks=[("SELECT COUNT(*) FROM transaction_card_detail WHERE transaction_id='TST-TX-CARD'", 1)])
    add("TXN-10", "Card module with unknown MCC", msg("transaction", [TXN("TST-TX-X7", channel="CARD_POS", card=dict(merchant_category_code="9999"))], mid="TST-txn-10"),
        http=422, status="REJECTED", codes=["FK_NOT_FOUND"])
    add("TXN-11", "Warning: card module on SEPA channel", msg("transaction", [TXN("TST-TX-W1", card=dict(card_id="CRD-2"))], mid="TST-txn-11"), warns=["CHANNEL_MODULE_MISMATCH"])
    add("TXN-12", "Cash transaction + terminal + banknote", msg("transaction", [TXN("TST-TX-CASH", channel="ATM", direction="C", operation_subtype="CASH_DEPOSIT",
        cash=dict(cash_indicator=1, terminal_id="TST-ATM1", banknote_type="TST_EUR_50"))], mid="TST-txn-12"),
        checks=[("SELECT COUNT(*) FROM transaction_cash_detail WHERE transaction_id='TST-TX-CASH'", 1)])
    add("TXN-13", "Cash module with unknown terminal", msg("transaction", [TXN("TST-TX-X8", operation_subtype="CASH_WITHDRAWAL", cash=dict(terminal_id="NOPE"))], mid="TST-txn-13"),
        http=422, status="REJECTED", codes=["FK_NOT_FOUND"])
    add("TXN-14", "Digital forensics with inline device session", msg("transaction", [TXN("TST-TX-DIG", channel="ONLINE", digital_forensics=dict(
        ip_address="203.0.113.5", device_id="DEV-1", device_session=dict(session_id="TST-SES-1", ip_address="203.0.113.5", device_id="DEV-1")))], mid="TST-txn-14"),
        checks=[("SELECT COUNT(*) FROM device_session WHERE session_id='TST-SES-1'", 1), ("SELECT party_id FROM device_session WHERE session_id='TST-SES-1'", "TST-P1")])
    add("TXN-15", "Invalid party role", msg("transaction", [TXN("TST-TX-X9", counterparties=[dict(role="BOSS", counterparty_id="TST-CP1")])], mid="TST-txn-15"), http=422, status="REJECTED", codes=["INVALID_ENUM"])
    add("TXN-16", "Warning: transaction after account closure", msg("transaction", [TXN("TST-TX-W2", account_id="TST-ACC-CL", execution_date=D(10))], mid="TST-txn-16"), warns=["TXN_ON_CLOSED_ACCOUNT"])
    add("TXN-17", "Batch of 3 (2 good, 1 bad) → 207", msg("transaction", [TXN("TST-TX-B1"), TXN("TST-TX-B2"), TXN("TST-TX-B3", account_id="NOPE")], mid="TST-txn-17"),
        http=207, status="PARTIAL", codes=["FK_NOT_FOUND"], checks=[("SELECT COUNT(*) FROM \"transaction\" WHERE transaction_id LIKE 'TST-TX-B%'", 2)])

    # ---- alert
    add("ALR-01", "Alert + linked transactions + fraud signal", msg("alert", [dict(alert_id="TST-ALT-1", party_id="TST-P1", status="OPEN", comments="velocity", transaction_ids=["TST-TX1", "TST-TX-CARD"],
        fraud_signals=[dict(account_id="TST-ACC-1", fraud_score=0.8123, fraud_alert_closure_status="UNDER_INVESTIGATION", fraudster_list=[{"name": "mule"}])])], mid="TST-alr-1"),
        checks=[("SELECT COUNT(*) FROM alert_transaction WHERE alert_id='TST-ALT-1'", 2), ("SELECT COUNT(*) FROM fraud_signal WHERE alert_id='TST-ALT-1'", 1)])
    add("ALR-02", "Re-sending the same fraud signal does not duplicate it", msg("alert", [dict(alert_id="TST-ALT-1", party_id="TST-P1", status="IN_REVIEW", transaction_ids=["TST-TX1"],
        fraud_signals=[dict(account_id="TST-ACC-1", fraud_score=0.8123, fraud_alert_closure_status="UNDER_INVESTIGATION")])], mid="TST-alr-2"),
        checks=[("SELECT COUNT(*) FROM fraud_signal WHERE alert_id='TST-ALT-1'", 1), ("SELECT status FROM alert WHERE alert_id='TST-ALT-1'", "IN_REVIEW")])
    add("ALR-03", "CLOSED requires alert_closure_status", msg("alert", [dict(alert_id="TST-ALT-X1", party_id="TST-P1", status="CLOSED")], mid="TST-alr-3"), http=422, status="REJECTED", codes=["CLOSURE_STATUS_REQUIRED"])
    add("ALR-04", "Unknown transaction (soft FK)", msg("alert", [dict(alert_id="TST-ALT-X2", party_id="TST-P1", status="OPEN", transaction_ids=["NOPE"])], mid="TST-alr-4"), http=422, status="REJECTED", codes=["FK_NOT_FOUND"])
    add("ALR-05", "Unknown party", msg("alert", [dict(alert_id="TST-ALT-X3", party_id="NOPE", status="OPEN")], mid="TST-alr-5"), http=422, status="REJECTED", codes=["FK_NOT_FOUND"])
    add("ALR-06", "Negative fraud score", msg("alert", [dict(alert_id="TST-ALT-X4", party_id="TST-P1", status="OPEN", fraud_signals=[dict(fraud_score=-1)])], mid="TST-alr-6"), http=422, status="REJECTED", codes=["OUT_OF_RANGE"])
    add("ALR-07", "Warning: transaction belongs to a different party", msg("alert", [dict(alert_id="TST-ALT-2", party_id="TST-O1", status="OPEN", transaction_ids=["TST-TX1"])], mid="TST-alr-7"), warns=["ALERT_PARTY_MISMATCH"])

    # ---- compliance list
    add("CLS-01", "Compliance list with entries", msg("compliance-list", [dict(list_id="TST-LST-1", list_name="Test list", source="OneKYC", status="ACTIVE",
        entries=[dict(entity_name="Entity A", identifier="A-1", status="ACTIVE"), dict(entity_name="Entity B", identifier="B-1", status="INACTIVE")])], mid="TST-cls-1"),
        checks=[("SELECT COUNT(*) FROM compliance_list_entry WHERE list_id='TST-LST-1'", 2)])
    add("CLS-02", "Re-sending entries without ids does not duplicate", msg("compliance-list", [dict(list_id="TST-LST-1", list_name="Test list", status="ACTIVE",
        entries=[dict(entity_name="Entity A", identifier="A-1", status="INACTIVE")])], mid="TST-cls-2"),
        checks=[("SELECT COUNT(*) FROM compliance_list_entry WHERE list_id='TST-LST-1'", 2), ("SELECT status FROM compliance_list_entry WHERE identifier='A-1'", "INACTIVE")])
    add("CLS-03", "Invalid ENUM status", msg("compliance-list", [dict(list_id="TST-LST-X", list_name="x", status="RETIRED")], mid="TST-cls-3"), http=422, status="REJECTED", codes=["INVALID_ENUM"])

    # ---- bulk-load
    add("BLK-01", "Bulk load branches", msg("bulk-load", [{"branch_id": "TST-BR2", "branch_name": "B2"}, {"branch_id": "TST-BR3", "branch_name": "B3"}], "branch", mid="TST-blk-1"),
        checks=[("SELECT COUNT(*) FROM branch WHERE branch_id LIKE 'TST-BR%'", 3)])
    add("BLK-02", "Unknown column", msg("bulk-load", [{"branch_id": "TST-BR9", "branch_name": "x", "colour": "red"}], "branch", mid="TST-blk-2"), http=422, status="REJECTED", codes=["UNKNOWN_FIELD"])
    add("BLK-03", "Missing NOT NULL column", msg("bulk-load", [{"branch_id": "TST-BR9"}], "branch", mid="TST-blk-3"), http=422, status="REJECTED", codes=["REQUIRED"])
    add("BLK-04", "Soft FK: alert_transaction → unknown alert", msg("bulk-load", [{"alert_id": "NOPE", "transaction_id": "TST-TX1"}], "alert_transaction", mid="TST-blk-4"),
        http=422, status="REJECTED", codes=["FK_NOT_FOUND"])
    add("BLK-05", "Auto-generated surrogate key (BIGINT without AUTO_INCREMENT)", msg("bulk-load", [{"keyword": "tst keyword", "keyword_category": "GENERIC"}], "ref_risk_keyword", mid="TST-blk-5"),
        checks=[("SELECT COUNT(*) FROM ref_risk_keyword WHERE keyword='tst keyword' AND keyword_id IS NOT NULL", 1)])
    add("BLK-06", "Type errors (bool, int, json, time)", msg("bulk-load", [{"transaction_id": "TST-TX1", "account_id": "TST-ACC-1", "execution_time": "25:61"}], "transaction", mid="TST-blk-6"),
        http=422, status="REJECTED", codes=["INVALID_TIME"])
    return S


def catalog():
    return [dict(id=s["id"], title=s["title"], interface=s["interface"], expect=s["expect"], note=s["note"]) for s in build()]


def _all_codes(resp):
    codes, warns = set(), set()
    for e in resp.get("errors", []):
        codes.add(e["code"])
    for r in resp.get("results", []):
        codes.update(e["code"] for e in r["errors"])
        warns.update(w["code"] for w in r["warnings"])
    return codes, warns


def run_on_copy(db_path, only=None):
    src = db.connect(db_path)
    dst = sqlite3.connect(":memory:", isolation_level=None)
    src.backup(dst)
    src.close()
    dst.row_factory = sqlite3.Row
    dst.execute("PRAGMA foreign_keys=ON")
    # make sure the app tables exist even on a very old file
    from . import ddl
    dst.executescript(ddl.APP_DDL)
    dst.execute("DELETE FROM _inbound_message WHERE message_id LIKE 'TST-%'")
    # remove leftovers of an earlier run on this very copy (none, it is fresh) -> nothing to do
    results = []
    for sc in build():
        if only and sc["id"] not in only:
            continue
        t0 = time.perf_counter()
        env = copy.deepcopy(sc["envelope"])
        http, resp = inbound.process(dst, sc["interface"], env)
        codes, warns = _all_codes(resp)
        ex = sc["expect"]
        fails = []
        if http != ex["http"]:
            fails.append(f"HTTP {http}, expected {ex['http']}")
        if resp["status"] != ex["status"]:
            fails.append(f"status {resp['status']}, expected {ex['status']}")
        for c in ex["codes"]:
            if c not in codes:
                fails.append(f"missing error code {c} (got {sorted(codes) or 'none'})")
        if ex["status"] in ("ACCEPTED", "DUPLICATE") and codes:
            fails.append(f"unexpected errors {sorted(codes)}")
        for w in ex["warnings"]:
            if w not in warns:
                fails.append(f"missing warning {w} (got {sorted(warns) or 'none'})")
        for sql, want in sc["checks"]:
            got = dst.execute(sql).fetchone()
            got = got[0] if got else None
            if got != want:
                fails.append(f"check failed: {sql} → {got!r}, expected {want!r}")
        results.append(dict(id=sc["id"], title=sc["title"], interface=sc["interface"], passed=not fails, failures=fails, http=http, status=resp["status"],
                            codes=sorted(codes), warnings=sorted(warns), expect=ex, note=sc["note"], duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                            request=sc["envelope"], response=resp))
    dst.close()
    return dict(total=len(results), passed=sum(r["passed"] for r in results), results=results)
