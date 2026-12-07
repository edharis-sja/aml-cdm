#!/usr/bin/env python3
"""CDM manager.

  python run.py                    # start on http://127.0.0.1:5000 (seeds an empty DB on first start)
  python run.py seed [--size S]    # reset + seed (small | medium | large)
  python run.py test               # run the interface scenario suite from the CLI
  python run.py serve --port 8080 --host 0.0.0.0
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from app import create_app, db  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", nargs="?", default="serve", choices=["serve", "seed", "test"])
    ap.add_argument("--size", default="medium")
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--db", default=None)
    ap.add_argument("--no-seed", action="store_true", help="do not auto-seed an empty database")
    a = ap.parse_args()
    app = create_app(a.db)
    path = app.config["DB_PATH"]
    from app import seed

    if a.cmd == "seed":
        c = db.connect(path)
        db.reset_db(c)
        print(seed.run(c, a.size))
        return
    if a.cmd == "test":
        from app import scenarios
        res = scenarios.run_on_copy(path)
        for r in res["results"]:
            print(("PASS " if r["passed"] else "FAIL ") + r["id"] + "  " + r["title"] + ("" if r["passed"] else "\n     -> " + "; ".join(r["failures"])))
        print(f'\n{res["passed"]}/{res["total"]} scenarios passed')
        sys.exit(0 if res["passed"] == res["total"] else 1)
    c = db.connect(path)
    if not a.no_seed and c.execute("SELECT COUNT(*) FROM party").fetchone()[0] == 0:
        print("Empty database - seeding (", a.size, ") ...")
        print(seed.run(c, a.size))
    c.close()
    print(f"CDM manager on http://{a.host}:{a.port}  (db: {path})")
    app.run(host=a.host, port=a.port, threaded=True, debug=False)


if __name__ == "__main__":
    main()
