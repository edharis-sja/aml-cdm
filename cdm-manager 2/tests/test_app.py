import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import create_app, db, scenarios, seed  # noqa: E402


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    path = tmp_path_factory.mktemp("d") / "t.db"
    app = create_app(path)
    c = db.connect(str(path))
    seed.run(c, "small")
    c.close()
    return app.test_client(), str(path)


def test_model_parsed():
    m = db.model()
    assert len(m) == 43
    assert {f["ref_table"] for t in m.values() for f in t["fks"] if f["soft"]} == {"alert"}


def test_seed_populates_every_table_without_orphans(client):
    c, path = client
    conn = db.connect(path)
    assert [t for t, n in db.table_counts(conn).items() if n == 0] == []
    assert sum(r["orphans"] for r in db.integrity(conn)) == 0
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_all_scenarios_pass_on_seeded_and_empty_db(client, tmp_path):
    _, path = client
    res = scenarios.run_on_copy(path)
    assert [r["id"] for r in res["results"] if not r["passed"]] == []
    empty = tmp_path / "e.db"
    create_app(empty)
    res = scenarios.run_on_copy(str(empty))
    assert res["passed"] == res["total"]


def test_scenarios_do_not_touch_live_db(client):
    _, path = client
    before = db.table_counts(db.connect(path))
    scenarios.run_on_copy(path)
    assert db.table_counts(db.connect(path)) == before


def test_http_inbound_roundtrip(client):
    c, _ = client
    env = {"header": {"message_id": "H-1"}, "table": "ref_currency", "records": [{"currency_code": "NZD"}]}
    r = c.post("/api/inbound/reference-data", json=env)
    assert r.status_code == 200 and r.json["status"] == "ACCEPTED"
    assert c.post("/api/inbound/reference-data", json=env).json["status"] == "DUPLICATE"
    env["records"] = [{"currency_code": "AUD"}]
    assert c.post("/api/inbound/reference-data", json=env).status_code == 409
    assert c.post("/api/inbound/party", data="{bad", content_type="application/json").status_code == 400
    csvr = c.post("/api/inbound/bulk-load?table=branch&message_id=csv-1", data="branch_id,branch_name\nCSV1,One\nCSV2,Two\n", content_type="text/csv")
    assert csvr.status_code == 200 and csvr.json["accepted"] == 2


def test_samples_valid_and_invalid(client):
    c, _ = client
    for name in ("party", "account", "counterparty", "transaction", "alert", "compliance-list", "reference-data", "bulk-load"):
        ok = c.get(f"/api/interfaces/{name}/sample").json
        r = c.post(f"/api/inbound/{name}", json=ok)
        assert r.status_code in (200,), (name, r.json)
        bad = c.get(f"/api/interfaces/{name}/sample?invalid=1").json
        r = c.post(f"/api/inbound/{name}", json=bad)
        assert r.status_code == 207, (name, r.status_code, r.json["status"])


def test_crud_endpoints(client):
    c, _ = client
    assert c.post("/api/tables/branch", json={"branch_id": "X1", "branch_name": "X"}).status_code == 200
    assert c.post("/api/tables/branch", json={"branch_id": "X1", "branch_name": "X"}).status_code == 422
    assert c.put("/api/tables/branch", json={"branch_id": "X1", "branch_name": "Y"}).json["action"] == "updated"
    assert c.get("/api/tables/branch/record?branch_id=X1").json["row"]["branch_name"] == "Y"
    assert c.post("/api/tables/branch", json={"branch_id": "X2"}).status_code == 422
    # delete blocked while referenced
    c.post("/api/tables/cash_terminal", json={"terminal_id": "XT", "parent_branch_id": "X1"})
    assert c.delete("/api/tables/branch?branch_id=X1").status_code == 409
    assert c.delete("/api/tables/cash_terminal?terminal_id=XT").status_code == 200
    assert c.delete("/api/tables/branch?branch_id=X1").status_code == 200
    # surrogate key generated
    r = c.post("/api/tables/ref_risk_keyword", json={"keyword": "k", "keyword_category": "c"})
    assert r.status_code == 200 and r.json["pk"]["keyword_id"] >= 1
    # soft FK guard on delete
    a = c.get("/api/tables/alert?size=1").json["rows"][0]
    assert c.delete(f"/api/tables/alert?alert_id={a['alert_id']}&party_id={a['party_id']}").status_code in (200, 409)


def test_pages_and_admin(client):
    c, _ = client
    assert c.get("/").status_code == 200
    assert c.get("/api/model").json["tables"]
    assert c.get("/api/overview").json["kpi"]["transactions"] > 0
    assert c.get("/api/integrity").json["total_orphans"] == 0
    assert c.get("/api/tables/transaction/export.csv").data.startswith(b"transaction_id")
    assert c.get("/api/tables/nope").status_code == 404
