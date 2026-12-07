"""Controlled vocabularies and implicit references that the DDL mentions but does not enforce.

The DDL comments refer to "CV" lists (CV PartyType, CV TransactionStatus, ...) without defining
their values.  The values below are an ASSUMPTION so the interfaces can validate something
meaningful; edit freely.  Set STRICT_VOCAB = False to downgrade violations to warnings.
"""

STRICT_VOCAB = True

VOCAB = {
    ("account", "account_status"): ["ACTIVE", "DORMANT", "BLOCKED", "CLOSED"],
    ("transaction", "operation_subtype"): [
        "TRANSFER", "CASH_DEPOSIT", "CASH_WITHDRAWAL", "CHEQUE", "CARD_PAYMENT", "DIRECT_DEBIT",
        "FX", "CRYPTO", "FEE", "INTEREST"],
    ("transaction", "channel"): [
        "BRANCH", "ATM", "ONLINE", "MOBILE", "SWIFT", "SEPA", "CARD_POS", "CARD_ECOM", "API", "CRYPTO"],
    ("party_kyc", "customer_risk_rating"): ["LOW", "MEDIUM", "HIGH", "VERY_HIGH"],
    ("party_kyc", "kyc_status"): ["COMPLETE", "INCOMPLETE", "EXPIRED", "IN_REVIEW"],
    ("party_kyc", "KYC_segment"): ["RETAIL", "PRIVATE", "SME", "CORPORATE", "FINANCIAL_INSTITUTION"],
    ("alert", "status"): ["OPEN", "IN_REVIEW", "ESCALATED", "CLOSED"],
    ("alert", "alert_closure_status"): ["TRUE_POSITIVE", "FALSE_POSITIVE", "SAR_FILED", "NO_ACTION"],
    ("fraud_signal", "fraud_alert_closure_status"): ["CONFIRMED_FRAUD", "FALSE_POSITIVE", "UNDER_INVESTIGATION"],
    ("party_relationship", "status"): ["ACTIVE", "ENDED"],
    ("counterparty_external_profile", "status"): ["ACTIVE", "DISSOLVED", "UNKNOWN"],
    ("ref_country_risk", "country_risk_level"): ["LOW", "MEDIUM", "HIGH", "VERY_HIGH"],
    ("ref_country_sensitivity", "sensitivity_level"): ["LOW", "MEDIUM", "HIGH"],
    ("ref_sensitive_sector", "sector_sensitivity"): ["MEDIUM", "HIGH", "VERY_HIGH"],
}

# (table, column) -> (referenced table, referenced column). Columns that look like references
# but carry no FK constraint in the DDL.  Violations are WARNINGS in interfaces and reported by
# the integrity check.
IMPLICIT_REFS = {
    ("organization", "legal_form_code"): ("ref_legal_form", "legal_form_code"),
    ("organization", "nace_code"): ("ref_nace_code", "nace_code"),
    ("organization", "incorporation_country_code"): ("ref_country", "country_code"),
    ("organization", "country_of_business_code"): ("ref_country", "country_code"),
    ("person", "nationality_code"): ("ref_country", "country_code"),
    ("counterparty_external_profile", "nace_code"): ("ref_nace_code", "nace_code"),
    ("ref_sensitive_sector", "nace_code"): ("ref_nace_code", "nace_code"),
    ("transaction_card_detail", "cardholder_country"): ("ref_country", "country_code"),
}

# Static EUR rates used for the EUR-parity check and by the seed generator.
FX_TO_EUR = {"EUR": 1.0, "USD": 0.92, "GBP": 1.17, "CHF": 1.04, "JPY": 0.0062, "CNY": 0.127,
             "AED": 0.25, "TRY": 0.027, "PLN": 0.23, "SEK": 0.088, "NOK": 0.086, "HKD": 0.118,
             "SGD": 0.68, "CAD": 0.68, "RUB": 0.010, "MAD": 0.092}
