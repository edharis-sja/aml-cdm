import csv
import io
import json
import os
import re
import sqlite3
from pathlib import Path

from flask import Flask, Response, g, jsonify, request, send_file, send_from_directory

from . import db, inbound, vocab

ROOT = Path(__file__).resolve().parent.parent


def create_app(db_path=None):
    app = Flask(__name__, static_folder=str(Path(__file__).parent / "static"), static_url_path="/static")
    app.config["DB_PATH"] = str(db_path or os.environ.get("CDM_DB") or ROOT / "data" / "cdm.db")
    Path(app.config["DB_PATH"]).parent.mkdir(parents=True, exist_ok=True)
    app.json.sort_keys = False

    app.config["DB_BACKUP"] = db.ensure_schema(app.config["DB_PATH"])
    if app.config["DB_BACKUP"]:
        print(f"cdm.sql changed: previous database moved to {app.config['DB_BACKUP']}; starting on a fresh schema")
    with db.connect(app.config["DB_PATH"]) as c:
        db.init_db(c)

    def conn():
        if "conn" not in g:
            g.conn = db.connect(app.config["DB_PATH"])
        return g.conn

    @app.teardown_appcontext
    def _close(_):
        c = g.pop("conn", None)
        if c is not None:
            c.close()

    def err(msg, code=400, **kw):
        return jsonify(error=msg, **kw), code

    def tbl(name):
        t = db.model().get(name)
        if not t:
            raise KeyError(name)
        return t

    @app.errorhandler(KeyError)
    def _nf(e):
        return err(f"unknown table {e}", 404)

    # ------------------------------------------------------------------ pages
    @app.get("/")
    def index():
        return send_from_directory(app.static_folder, "index.html")

    # ------------------------------------------------------------------ model
    @app.get("/api/model")
    def api_model():
        counts = db.table_counts(conn())
        tables = []
        for t in db.model().values():
            tables.append({**t, "count": counts[t["name"]], "label_col": db.label_col(t["name"])})
        return jsonify(tables=tables,
                       vocab={f"{a}.{b}": v for (a, b), v in vocab.VOCAB.items()},
                       implicit_refs={f"{a}.{b}": f"{c}.{d}" for (a, b), (c, d) in db.implicit_refs().items()},
                       findings=findings())

    def findings():
        m = db.model()
        out = []
        for t in m.values():
            for fk in t["fks"]:
                if fk["soft"]:
                    out.append(dict(level="warn", table=t["name"], title="Foreign key to a partial composite key",
                                    detail=f'{t["name"]}.{",".join(fk["cols"])} → {fk["ref_table"]}.{",".join(fk["ref_cols"])}: '
                                           f'the parent PK is ({", ".join(m[fk["ref_table"]]["pk"])}). MySQL/InnoDB tolerates it, standard SQL and SQLite do not; '
                                           "the app enforces it in the interface layer."))
        for t in m.values():
            for c in t["columns"]:
                vals = c["enum"] or []
                if c["name"] == "relation_type" and "SHAREHOLDER" not in vals and any(v.startswith("SHAREH") for v in vals):
                    bad = next(v for v in vals if v.startswith("SHAREH"))
                    out.append(dict(level="bug", table=t["name"], title="Typo in ENUM value",
                                    detail=f"{t['name']}.relation_type allows '{bad}' – it should be 'SHAREHOLDER'. Feeds sending the correct spelling are rejected until the model is fixed."))
                if re.search(r"\\field|HYPERLINK", c["comment_raw"]):
                    out.append(dict(level="bug", table=t["name"], title="Column comment contains RTF markup",
                                    detail=f"{t['name']}.{c['name']}: the COMMENT holds pasted rich text (a {{\\field…HYPERLINK…}} block). Clean it in the model so the data dictionary stays readable."))
        raw = db.SQL_PATH.read_text(encoding="utf-8", errors="replace")
        if re.search(r"\\[ \t]*\r?\n", raw):
            out.append(dict(level="warn", table="(file)", title="cdm.sql has a stray backslash at the end of lines",
                            detail="Every line of the Workbench export ends with a backslash. The app strips it when parsing, but MySQL would reject the script as written; re-export or clean the file before deploying it."))
        for t in m.values():
            if len(t["pk"]) == 1:
                c = next(c for c in t["columns"] if c["name"] == t["pk"][0])
                if c["kind"] == "int":
                    out.append(dict(level="info", table=t["name"], title="BIGINT key without AUTO_INCREMENT",
                                    detail=f'{t["name"]}.{c["name"]} has no generator; the app assigns MAX+1 when the sender omits it (use a sequence in production).'))
        for (tt, cc), (rt, rc) in db.implicit_refs().items():
            out.append(dict(level="info", table=tt, title="Reference column without FK",
                            detail=f"{tt}.{cc} looks like a reference to {rt}.{rc} but has no FK; checked as a warning only."))
        if "relationship_manager" in m and m["relationship_manager"]["pk"] == ["rm_id", "party_id"]:
            out.append(dict(level="info", table="relationship_manager", title="RMs are now per party",
                            detail="relationship_manager is keyed (rm_id, party_id): there is no RM catalogue, and account / organization no longer reference an RM."))
        if "party_relationship" in m and "account_id" in m["party_relationship"]["pk"]:
            out.append(dict(level="info", table="party_relationship", title="Relationships are scoped to an account",
                            detail="PK is (party_id, account_id, relation_type) and party_to_party_id is optional. The account_id column's comment still reads 'Party.PartyID' (copy-paste)."))
        if "party_relationship" in m and m["party_relationship"]["pk"] == ["party_id", "account_id", "relation_type"]:
            out.append(dict(level="warn", table="party_relationship", title="PK omits party_to_party_id",
                            detail="Only one related party per (party, account, relation_type): two UBOs of the same account cannot both be stored. Probably party_to_party_id belongs in the PK."))
        if "party" in m and not any(c["name"] == "party_type" for c in m["party"]["columns"]):
            out.append(dict(level="info", table="party", title="No party_type",
                            detail="A party is a person or an organization depending on which sub-table holds its row; nothing in the schema prevents a party having both or neither (the interface checks)."))
        out.append(dict(level="info", table="alert", title="status vs alert_closure_status share a source",
                        detail="Both columns cite 'Alert.Status'. The app treats status as lifecycle and alert_closure_status as outcome (required when CLOSED)."))
        out.append(dict(level="info", table="ref_country", title="Reference tables without labels",
                        detail="ref_country and ref_currency hold codes only (no names). Controlled vocabularies referenced as 'CV …' are not defined in the DDL; see app/vocab.py (assumed values)."))
        return out

    # ------------------------------------------------------------------ generic CRUD
    def pk_from(t, src):
        pk = {}
        for c in t["pk"]:
            if src.get(c) is None:
                raise ValueError(f"missing key column '{c}'")
            pk[c] = src[c]
        return pk

    @app.get("/api/tables/<name>")
    def api_list(name):
        t = tbl(name)
        filters = {k[2:]: v for k, v in request.args.items() if k.startswith("f.")}
        total, rows = db.list_rows(conn(), name, request.args.get("page", 1), request.args.get("size", 25),
                                   request.args.get("q", ""), request.args.get("sort"), request.args.get("dir", "asc"), filters)
        return jsonify(total=total, rows=rows)

    @app.get("/api/tables/<name>/export.csv")
    def api_export(name):
        tbl(name)
        total, rows = db.list_rows(conn(), name, 1, 500, request.args.get("q", ""), None, "asc",
                                   {k[2:]: v for k, v in request.args.items() if k.startswith("f.")})
        cols = [c["name"] for c in db.model()[name]["columns"]]
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(cols)
        # stream everything, not just first 500
        cur = conn().execute(f'SELECT * FROM "{name}"')
        for r in cur:
            w.writerow(["" if v is None else v for v in r])
        return Response(out.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename={name}.csv"})

    @app.get("/api/tables/<name>/record")
    def api_get(name):
        t = tbl(name)
        try:
            pk = pk_from(t, request.args)
        except ValueError as e:
            return err(str(e))
        row = db.get_existing(conn(), name, pk)
        if not row:
            return err("not found", 404)
        return jsonify(row=row, refs=db.count_refs(conn(), name, row))

    @app.get("/api/lookup/<name>")
    def api_lookup(name):
        tbl(name)
        return jsonify(db.lookup(conn(), name, request.args.get("q", "")))

    def write(name, data, creating):
        c = conn()
        iss = db.Issues()
        c.execute("BEGIN IMMEDIATE")
        try:
            t = db.model()[name]
            # UI semantic: POST must not silently update; PUT must exist
            action, pk = db.upsert(c, name, data, iss, "", rule=inbound.RULES.get(name))
            if action and creating and action != "inserted":
                iss.err("", "ALREADY_EXISTS", "a record with this key already exists")
            if iss.ok:
                c.execute("COMMIT")
            else:
                c.execute("ROLLBACK")
        except sqlite3.Error as e:
            c.execute("ROLLBACK")
            iss.err("", "DB_ERROR", str(e))
            pk = None
        if not iss.ok:
            return jsonify(ok=False, errors=iss.errors, warnings=iss.warnings), 422
        return jsonify(ok=True, action=action, pk=pk, warnings=iss.warnings)

    @app.post("/api/tables/<name>")
    def api_create(name):
        tbl(name)
        return write(name, request.get_json(force=True, silent=True) or {}, True)

    @app.put("/api/tables/<name>")
    def api_update(name):
        t = tbl(name)
        body = request.get_json(force=True, silent=True) or {}
        try:
            pk = pk_from(t, body)
        except ValueError as e:
            return err(str(e))
        if not db.get_existing(conn(), name, pk):
            return err("not found", 404)
        return write(name, body, False)

    @app.delete("/api/tables/<name>")
    def api_delete(name):
        t = tbl(name)
        try:
            pk = pk_from(t, request.args)
        except ValueError as e:
            return err(str(e))
        c = conn()
        row = db.get_existing(c, name, pk)
        if not row:
            return err("not found", 404)
        refs = db.count_refs(c, name, row)
        if refs:
            return jsonify(ok=False, error="record is referenced by other rows", refs=refs), 409
        try:
            where = " AND ".join(f'"{k}"=?' for k in pk)
            c.execute(f'DELETE FROM "{name}" WHERE {where}', list(pk.values()))
        except sqlite3.IntegrityError as e:
            return jsonify(ok=False, error=str(e)), 409
        return jsonify(ok=True)

    # ------------------------------------------------------------------ overview / integrity
    @app.get("/api/overview")
    def api_overview():
        c = conn()
        q = lambda s, a=(): c.execute(s, a).fetchall()
        one = lambda s: c.execute(s).fetchone()[0]
        return jsonify(
            counts=db.table_counts(c),
            kpi=dict(parties=one("SELECT COUNT(*) FROM party"), accounts=one("SELECT COUNT(*) FROM account"),
                     transactions=one('SELECT COUNT(*) FROM "transaction"'), counterparties=one("SELECT COUNT(*) FROM counterparty"),
                     alerts_open=one("SELECT COUNT(*) FROM alert WHERE status IN ('OPEN','IN_REVIEW','ESCALATED')"),
                     alerts=one("SELECT COUNT(*) FROM alert"),
                     volume_eur=one('SELECT COALESCE(ROUND(SUM(amount_eur),0),0) FROM "transaction"'),
                     high_risk=one("SELECT COUNT(DISTINCT party_id) FROM party_kyc WHERE customer_risk_rating IN ('HIGH','VERY_HIGH')")),
            by_channel=[dict(k=r[0] or "—", n=r[1], v=r[2]) for r in q(
                'SELECT channel, COUNT(*), ROUND(SUM(amount_eur)) FROM "transaction" GROUP BY 1 ORDER BY 2 DESC')],
            by_month=[dict(k=r[0], n=r[1], v=r[2]) for r in q(
                'SELECT substr(execution_date,1,7), COUNT(*), ROUND(SUM(amount_eur)) FROM "transaction" GROUP BY 1 ORDER BY 1')],
            alerts_by_status=[dict(k=r[0] or "—", n=r[1]) for r in q("SELECT status, COUNT(*) FROM alert GROUP BY 1 ORDER BY 2 DESC")],
            risk=[dict(k=r[0] or "—", n=r[1]) for r in q(
                "SELECT customer_risk_rating, COUNT(*) FROM (SELECT party_id, customer_risk_rating, MAX(effective_date) FROM party_kyc GROUP BY party_id) GROUP BY 1 ORDER BY 2 DESC")],
            top_countries=[dict(k=r[0], n=r[1], v=r[2]) for r in q(
                "SELECT cp.country_code, COUNT(*), ROUND(SUM(t.amount_eur)) FROM \"transaction\" t JOIN counterparty cp USING(counterparty_id) "
                "WHERE cp.country_code IS NOT NULL GROUP BY 1 ORDER BY 3 DESC LIMIT 8")],
            recent=[dict(r) for r in q(
                "SELECT seq, message_id, interface, status, received, accepted, rejected, received_at FROM _inbound_message ORDER BY seq DESC LIMIT 6")])

    @app.get("/api/integrity")
    def api_integrity():
        res = db.integrity(conn())
        fk_pragma = [list(r) for r in conn().execute("PRAGMA foreign_key_check").fetchall()]
        return jsonify(checks=res, pragma_violations=len(fk_pragma), total_orphans=sum(r["orphans"] for r in res))

    # ------------------------------------------------------------------ interfaces
    @app.get("/api/interfaces")
    def api_interfaces():
        return jsonify([inbound.contract(n) for n in inbound.IFACES])

    @app.get("/api/interfaces/<name>/sample")
    def api_sample(name):
        from . import samples
        if name not in inbound.IFACES:
            return err("unknown interface", 404)
        return jsonify(samples.sample(conn(), name, invalid=request.args.get("invalid") == "1",
                                      table=request.args.get("table"), variant=request.args.get("variant")))

    @app.post("/api/inbound/<name>")
    def api_inbound(name):
        if name not in inbound.IFACES:
            return err("unknown interface", 404)
        c = conn()
        if request.mimetype in ("text/csv", "text/plain"):
            table = request.args.get("table")
            if name not in ("bulk-load", "reference-data"):
                return err("CSV bodies are only supported by bulk-load and reference-data", 415)
            rows = list(csv.DictReader(io.StringIO(request.get_data(as_text=True))))
            env = dict(header=dict(message_id=request.args.get("message_id") or f"csv-{table}-{os.urandom(4).hex()}",
                                   source_system=request.args.get("source_system", "csv-upload")),
                       table=table, records=[{k: v for k, v in r.items() if k} for r in rows])
        else:
            env = request.get_json(force=True, silent=True)
            if env is None:
                return err("body is not valid JSON", 400)
        http, resp = inbound.process(c, name, env)
        return jsonify(resp), http

    @app.get("/api/messages")
    def api_messages():
        c = conn()
        where, args = [], []
        for k in ("status", "interface"):
            if request.args.get(k):
                where.append(f"{k}=?")
                args.append(request.args[k])
        if request.args.get("q"):
            where.append("(message_id LIKE ? OR source_system LIKE ?)")
            args += [f"%{request.args['q']}%"] * 2
        w = ("WHERE " + " AND ".join(where)) if where else ""
        total = c.execute(f"SELECT COUNT(*) FROM _inbound_message {w}", args).fetchone()[0]
        rows = c.execute(f"SELECT seq,message_id,interface,source_system,received_at,status,http_status,received,accepted,rejected,duration_ms "
                         f"FROM _inbound_message {w} ORDER BY seq DESC LIMIT 100", args).fetchall()
        return jsonify(total=total, rows=[dict(r) for r in rows])

    @app.get("/api/messages/<int:seq>")
    def api_message(seq):
        r = conn().execute("SELECT * FROM _inbound_message WHERE seq=?", [seq]).fetchone()
        if not r:
            return err("not found", 404)
        d = dict(r)
        d["request"] = json.loads(d["request"]) if d["request"] else None
        d["response"] = json.loads(d["response"]) if d["response"] else None
        return jsonify(d)

    @app.post("/api/tests/run")
    def api_tests():
        from . import scenarios
        return jsonify(scenarios.run_on_copy(app.config["DB_PATH"], only=(request.get_json(silent=True) or {}).get("only")))

    @app.get("/api/tests/scenarios")
    def api_scenarios():
        from . import scenarios
        return jsonify(scenarios.catalog())

    # ------------------------------------------------------------------ admin
    @app.post("/api/admin/seed")
    def api_seed():
        from . import seed
        body = request.get_json(silent=True) or {}
        size = body.get("size", "medium")
        if size not in seed.SIZES:
            return err("size must be one of " + ", ".join(seed.SIZES))
        c = conn()
        if body.get("reset", True):
            db.reset_db(c)
        stats = seed.run(c, size)
        return jsonify(ok=True, **stats)

    @app.post("/api/admin/reset")
    def api_reset():
        db.reset_db(conn())
        return jsonify(ok=True)

    @app.get("/api/admin/download")
    def api_download():
        c = conn()
        c.execute("PRAGMA wal_checkpoint(FULL)")
        return send_file(app.config["DB_PATH"], as_attachment=True, download_name="cdm.sqlite")

    @app.get("/api/admin/schema.sql")
    def api_schema():
        from . import ddl
        return Response(ddl.sqlite_ddl(db.model()), mimetype="text/plain")

    return app
