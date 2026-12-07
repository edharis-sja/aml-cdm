# CDM Manager

Web app to manage the AML common data model in `cdm.sql`: browse/edit all 43 tables, populate them with realistic synthetic data, and test the inbound interfaces.
Flask + SQLite, no internet needed. The schema, forms, validation and interface contracts are all generated from `cdm.sql` at start-up.

    pip install -r requirements.txt
    python run.py                 # http://127.0.0.1:5000 ; seeds an empty DB on first start
    python run.py seed --size large   # small | medium | large (reset + reseed)
    python run.py test            # run the 85 interface scenarios from the CLI
    python -m pytest -q tests

## Screens
- **Overview** – KPIs, volume by channel/month, alerts, risk, row counts per table.
- **Data** – grid per table (search, sort, paginate, CSV export), record drawer generated from the DDL (types, enums, FK typeahead, field-level errors), FK links, delete guarded by child rows.
- **Model** – columns, keys, source tags, AEG refs, parents/children, and design findings (typos, soft FKs...).
- **Interfaces** – contract, test console (valid/invalid samples, send, idempotency, atomic), cURL, CSV/JSON upload.
- **Test suite** – 85 scenarios run on an in-memory copy of the DB (live data untouched).
- **Message log** – every inbound message with request/response and replay.
- **Admin** – reset & seed, empty DB, download SQLite, integrity check.

## Inbound interfaces  (POST /api/inbound/<name>)
party · account · counterparty · transaction · alert · compliance-list · reference-data · bulk-load (JSON, or text/csv with ?table=).
Envelope: `{"header":{"message_id","source_system","sent_at","atomic"}, "table"?, "records":[...]}`.
Idempotent on message_id (+payload hash): replay -> DUPLICATE, same id with other payload -> 409. Per-record savepoints: 200 ACCEPTED, 207 PARTIAL, 422 REJECTED, 400 bad envelope.
Children are nested (party.person/addresses/kyc..., transaction.card/cash/counterparties/digital_forensics...).

## Assumptions (edit app/vocab.py)
The DDL cites controlled vocabularies ("CV TransactionStatus"...) without values; app/vocab.py holds assumed lists (STRICT_VOCAB=False downgrades to warnings).
Business rules live in app/inbound.py (IBAN mod-97, EUR parity, closure/return-reason requirements, date order, ownership 0-100...).

## Corrected model (cdm.WS.sql) – what changed
- Parser tolerates the export quirks: trailing `\` on every line (MySQL would reject it), unquoted identifiers, RTF markup in 7 column comments (cleaned for display, flagged on the Model screen).
- No `party_type`: a party is a person XOR an organization (checked by the party interface). Relationship managers are per party (`relationship_manager`, nested as `relationship_managers`). KYC risk level/score, declared_* account fields, transaction status/return reason were removed; rules, samples, scenarios and seed follow.
- `transaction_counterparty` replaces transaction parties (nested `counterparties`). `party_relationship` is account-scoped; relation type spelling `SHAREHODLER` is kept as in the DDL (typo flagged). Its PK omits party_to_party_id, so one UBO per party/account.
- If the model changes, the existing DB is moved aside (`*.before-model-change-<timestamp>.db`) and a new one is created.
