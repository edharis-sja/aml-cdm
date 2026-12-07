"""Sample (valid / deliberately invalid) envelopes for the interface test console."""
import os
import random
from datetime import date, timedelta

from . import db
from .seed import make_iban

VARIANTS = {"transaction": ["sepa", "card", "cash", "inline-counterparty"]}


def _mid(name):
    return f"TEST-{name}-{os.urandom(3).hex()}"


def _first(conn, sql, default=None):
    r = conn.execute(sql).fetchone()
    return r[0] if r else default


def _env(name, records, table=None):
    e = dict(header=dict(message_id=_mid(name), source_system="TEST-CONSOLE", sent_at=date.today().isoformat() + "T09:00:00Z"), records=records)
    if table:
        e["table"] = table
    return e


def sample(conn, name, invalid=False, table=None, variant=None):
    rnd = random.Random()
    suffix = f"{rnd.randint(1000, 9999)}"
    today = date.today()
    d = lambda n: str(today - timedelta(days=n))
    if name == "party":
        good = dict(party_id=f"SMP-P-{suffix}", party_full_name="Alice Example", client_local_registration_number="FR-123456789",
                    tax_number="TX0012345678", new_customer_flag=1,
                    person=dict(first_name="Alice", last_name="Example", customer_type="PERSON", nationality_code="FR", birth_date="1988-04-12", job_title="Engineer", revenues=54000.00),
                    addresses=[dict(street="12 rue de la Paix", zip_code="75002", city="Paris", country_code="FR")],
                    contacts=[dict(email=f"alice.{suffix}@example.test", phone="+33612345678")],
                    relationship_managers=[dict(rm_id="RM-SAMPLE", rm_email="rm.sample@example.test")],
                    kyc=[dict(effective_date=d(0), kyc_status="COMPLETE", customer_risk_rating="LOW",
                              pep_flag=0, KYC_segment="RETAIL", last_kyc_review_date=d(0), address_index=0)])
        if not invalid:
            return _env(name, [good])
        bad = dict(party_id=f"SMP-O-{suffix}", party_full_name="Broken Holdings", nickname="x",
                   person=dict(first_name="Not", last_name="Both"), organization=dict(legal_name="Both"),
                   kyc=[dict(effective_date="2026-13-45", customer_risk_rating="EXTREME")],
                   relationships=[dict(account_id="NO-SUCH-ACCOUNT", relation_type="SHAREHOLDER")])
        return _env(name, [good, bad])
    if name == "account":
        holder = _first(conn, "SELECT party_id FROM party ORDER BY party_id LIMIT 1", "P000001")
        good = dict(account_id=f"SMP-ACC-{suffix}", account_number=f"{rnd.randint(10**9, 10**10-1)}", account_currency="EUR", account_type=_first(conn, "SELECT account_type_code FROM ref_account_type LIMIT 1", "CURRENT"),
                    account_status="ACTIVE", open_date=d(30),
                    main_account_holder_party_id=holder,
                    products=[dict(product_id=f"SMP-PRD-{suffix}", product_type_code=_first(conn, "SELECT product_type_code FROM ref_product_type LIMIT 1", "DEBIT_CARD"))])
        if not invalid:
            return _env(name, [good])
        bad = dict(good, account_id=f"SMP-ACC-{suffix}-X", account_currency="XXX", account_status="CLOSED", main_account_holder_party_id="NO-SUCH-PARTY", products=[])
        return _env(name, [good, bad])
    if name == "counterparty":
        good = dict(counterparty_id=f"SMP-CP-{suffix}", name="Nordic Supplies GmbH", address="Hauptstrasse 1, Berlin", country_code="DE", bank_name="Example Bank DE",
                    bank_bic_or_code="EXMPDEFFXXX", bank_country="DE", account_iban=make_iban("DE", rnd),
                    external_profile=dict(external_id=f"EXT-{suffix}", status="ACTIVE", creation_date="2012-06-01", business_sector="Wholesale", country_of_business="DE",
                                          turnover=3500000.00, shell_company_flag=0, branches=[{"city": "Berlin"}], business_role="SUPPLIER", ubo_register_match=1),
                    related_persons=[dict(role="UBO", person_name="Jonas Weber", ownership_percentage=75.0, pep_flag=0)])
        if not invalid:
            return _env(name, [good])
        bad = dict(counterparty_id=f"SMP-CP-{suffix}-X", name="Bad IBAN Ltd", country_code="ZZ", account_iban="DE00123456789012345678", intermediary_bank_bic="NOTABIC",
                   related_persons=[dict(role="UBO", person_name="No Profile")])
        return _env(name, [good, bad])
    if name == "transaction":
        acc = _first(conn, "SELECT account_id FROM account WHERE account_status='ACTIVE' ORDER BY account_id LIMIT 1", "ACC0000001")
        cp = _first(conn, "SELECT counterparty_id FROM counterparty WHERE account_iban IS NOT NULL ORDER BY counterparty_id LIMIT 1", "CP000001")
        mcc = _first(conn, "SELECT mcc FROM ref_mcc WHERE mcc='5411'", "5411")
        base = dict(transaction_id=f"SMP-TX-{suffix}", account_id=acc, execution_date=d(1), execution_time="14:32:05", direction="D",
                    amount_eur=1250.00, amount_original=1250.00, currency_code="EUR", remittance_information_client="Invoice 2026-114", purpose_code="SUPP", payment_source_system="SEPA-HUB",
                    source_system="CORE")
        variant = variant or "sepa"
        if variant == "sepa":
            good = dict(base, operation_subtype="TRANSFER", transaction_type_code="SCT", transaction_type_name="SEPA credit transfer", channel="SEPA", message_type="pain.001",
                        counterparty_id=cp, counterparties=[dict(role="BENEFICIARY", counterparty_id=cp)])
        elif variant == "card":
            good = dict(base, amount_eur=42.90, amount_original=42.90, operation_subtype="CARD_PAYMENT", transaction_type_code="CARD", channel="CARD_POS", remittance_information_client="Card payment",
                        card=dict(card_id="CRD1234567890", merchant_name="Marché Frais", merchant_category_code=mcc, merchant_country="FR", cardholder_country="FR",
                                  merchant_trustability="TRUSTED", monext_blacklist=0))
        elif variant == "cash":
            term = _first(conn, "SELECT terminal_id FROM cash_terminal LIMIT 1")
            good = dict(base, direction="C", amount_eur=9400.00, amount_original=9400.00, operation_subtype="CASH_DEPOSIT", transaction_type_code="CASH", channel="ATM",
                        remittance_information_client="Cash deposit", cash=dict(cash_indicator=1, terminal_id=term, banknote_type=_first(conn, "SELECT banknote_type FROM ref_banknote WHERE currency_code='EUR' LIMIT 1")))
        else:
            good = dict(base, amount_original=1400.00, amount_eur=1288.00, currency_code="USD", operation_subtype="TRANSFER", channel="SWIFT", message_type="MT103", bank_operation_code="CRED",
                        counterparty=dict(counterparty_id=f"SMP-CP-{suffix}", name="Harbor Trading LLC", country_code="US", bank_name="Example Bank NY", bank_bic_or_code="EXMPUS33XXX", bank_country="US"),
                        counterparties=[dict(role="BENEFICIARY", counterparty=dict(counterparty_id=f"SMP-CP-{suffix}"))],
                        digital_forensics=dict(ip_address="203.0.113.9", device_id="DEV-1", ip_geolocation="Lyon, FR",
                                               device_session=dict(session_id=f"SMP-SES-{suffix}", ip_address="203.0.113.9", device_id="DEV-1", vpn=None)))
        if not invalid:
            return _env(name, [good])
        bad = dict(good, transaction_id=f"SMP-TX-{suffix}-X", amount_eur=99.0, amount_original=100.0, currency_code="EUR",
                   execution_date=str(today + timedelta(days=30)), account_id="NO-SUCH-ACCOUNT", direction="X")
        return _env(name, [good, bad])
    if name == "alert":
        row = conn.execute('SELECT t.transaction_id, a.main_account_holder_party_id p, a.account_id FROM "transaction" t JOIN account a USING(account_id) ORDER BY t.transaction_id LIMIT 1').fetchone()
        tid, pid, acc = (row["transaction_id"], row["p"], row["account_id"]) if row else ("TX00000001", "P000001", "ACC0000001")
        good = dict(alert_id=f"SMP-ALT-{suffix}", party_id=pid, status="OPEN", comments="Raised by scenario S12 – velocity anomaly.", fsi_flag=0, rejected_payment_flag=0,
                    transaction_ids=[tid], fraud_signals=[dict(account_id=acc, fraud_score=0.8123, fraud_alert_closure_status="UNDER_INVESTIGATION", fraudster_list=[{"name": "Example Mule", "type": "person"}])])
        if not invalid:
            return _env(name, [good])
        bad = dict(good, alert_id=f"SMP-ALT-{suffix}-X", status="CLOSED", transaction_ids=["NO-SUCH-TX"], fraud_signals=[dict(account_id="NO-SUCH-ACC", fraud_score=-1)])
        return _env(name, [good, bad])
    if name == "compliance-list":
        good = dict(list_id=f"SMP-LST-{suffix}", list_name="Internal watchlist (sample)", source="OneKYC", effective_date=d(2), status="ACTIVE",
                    entries=[dict(entity_name="Sample Entity One [synthetic]", identifier=f"ID-{suffix}-1", effective_date=d(2), status="ACTIVE"),
                             dict(entity_name="Sample Entity Two [synthetic]", identifier=f"ID-{suffix}-2", effective_date=d(2), status="ACTIVE")])
        if not invalid:
            return _env(name, [good])
        bad = dict(list_id=f"SMP-LST-{suffix}-X", list_name="Broken", status="RETIRED", entries=[dict(entity_name=None)])
        return _env(name, [good, bad])
    # generic table interfaces
    table = table or ("ref_currency" if name == "reference-data" else "branch")
    t = db.model()[table]
    row = conn.execute(f'SELECT * FROM "{table}" LIMIT 1').fetchone()
    if table == "ref_currency":
        good = dict(currency_code="NZD")
    elif table == "branch":
        good = dict(branch_id=f"BR-SMP-{suffix}", branch_name="Sample branch")
    elif row:
        good = {k: row[k] for k in row.keys()}
    else:
        good = {c["name"]: None for c in t["columns"] if not c["nullable"]}
    if not invalid:
        return _env(name, [good], table)
    bad = dict(good, not_a_column="boom")
    for c in t["columns"]:
        if not c["nullable"] and c["name"] not in t["pk"]:
            bad[c["name"]] = None
            break
    return _env(name, [good, bad], table)
