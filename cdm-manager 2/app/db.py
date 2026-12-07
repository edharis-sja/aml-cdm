"""SQLite storage + typed validation + generic CRUD, all driven by the parsed model."""
import hashlib
import json
import re
import shutil
import sqlite3
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import ddl, vocab

ROOT = Path(__file__).resolve().parent.parent
SQL_PATH = ROOT / "cdm.sql"
_MODEL = None


def model():
    global _MODEL
    if _MODEL is None:
        _MODEL = ddl.parse(SQL_PATH)
    return _MODEL


def connect(path):
    conn = sqlite3.connect(path, timeout=30, isolation_level=None)  # manual transaction control
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    if path != ":memory:":
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def fingerprint():
    return hashlib.sha256(ddl.sqlite_ddl(model()).encode()).hexdigest()[:16]


def init_db(conn):
    conn.executescript(ddl.sqlite_ddl(model()))
    conn.executescript(ddl.APP_DDL)
    conn.execute("INSERT OR REPLACE INTO _meta(key,value) VALUES('model_fingerprint',?)", [fingerprint()])


def ensure_schema(path):
    """If the database was built from a different cdm.sql, move it aside (never delete) so the app starts on the new model.
    Returns the backup path or None."""
    p = Path(path)
    if path == ":memory:" or not p.exists() or p.stat().st_size == 0:
        return None
    c = sqlite3.connect(path)
    try:
        has_data = c.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0] > 0
        try:
            stored = c.execute("SELECT value FROM _meta WHERE key='model_fingerprint'").fetchone()
        except sqlite3.Error:
            stored = None
    finally:
        c.close()
    if not has_data or (stored and stored[0] == fingerprint()):
        return None
    dest = p.with_name(f"{p.stem}.before-model-change-{datetime.now():%Y%m%d-%H%M%S}{p.suffix}")
    for ext in ("", "-wal", "-shm"):
        src = Path(str(p) + ext)
        if src.exists():
            shutil.move(str(src), str(dest) + ext)
    return str(dest)


def implicit_refs():
    """vocab.IMPLICIT_REFS restricted to columns that exist in the current model."""
    m = model()
    ok = lambda t, c: t in m and any(x["name"] == c for x in m[t]["columns"])
    return {k: v for k, v in vocab.IMPLICIT_REFS.items() if ok(*k) and ok(*v)}


def reset_db(conn):
    conn.execute("PRAGMA foreign_keys=OFF")
    for t in model():
        conn.execute(f'DROP TABLE IF EXISTS "{t}"')
    conn.execute("DROP TABLE IF EXISTS _inbound_message")
    conn.execute("DROP TABLE IF EXISTS _meta")
    conn.execute("PRAGMA foreign_keys=ON")
    init_db(conn)


# --------------------------------------------------------------------------- errors
class Issues:
    """Collects errors/warnings with a JSON-ish path."""

    def __init__(self):
        self.errors, self.warnings = [], []

    def err(self, path, code, msg):
        self.errors.append(dict(path=path, code=code, message=msg))

    def warn(self, path, code, msg):
        self.warnings.append(dict(path=path, code=code, message=msg))

    @property
    def ok(self):
        return not self.errors


def _p(prefix, name):
    return f"{prefix}.{name}" if prefix else name


# --------------------------------------------------------------------------- coercion
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^(\d{2}):(\d{2})(?::(\d{2}))?$")
TRUE = {"1", "true", "t", "y", "yes"}
FALSE = {"0", "false", "f", "n", "no"}


def coerce(col, value, path, iss):
    """Return the DB-ready value, or raise ValueError after recording an issue (returns _BAD)."""
    k = col["kind"]
    if isinstance(value, str) and value == "":
        return None
    if value is None:
        return None
    try:
        if k in ("string", "text"):
            if isinstance(value, (dict, list)):
                raise ValueError("TYPE:expected a string")
            v = value if isinstance(value, str) else str(value)
            if k == "string":
                if col["sql_type"] == "CHAR":
                    v = v.upper() if col["size"] in (2, 3) else v
                    if len(v) != col["size"]:
                        raise ValueError(f"LENGTH:must be exactly {col['size']} characters")
                elif len(v) > col["size"]:
                    raise ValueError(f"TOO_LONG:max {col['size']} characters (got {len(v)})")
            return v
        if k == "int":
            if isinstance(value, bool) or isinstance(value, float) and not value.is_integer():
                raise ValueError("TYPE:expected an integer")
            return int(value)
        if k == "decimal":
            if isinstance(value, bool):
                raise ValueError("TYPE:expected a number")
            d = Decimal(str(value).strip())
            if not d.is_finite():
                raise ValueError("TYPE:expected a finite number")
            sc = col["scale"] or 0
            if -d.as_tuple().exponent > sc and d != d.quantize(Decimal(1).scaleb(-sc)):
                raise ValueError(f"DECIMAL:max {sc} decimal places")
            if abs(d) >= Decimal(10) ** (col["size"] - sc):
                raise ValueError(f"DECIMAL:exceeds DECIMAL({col['size']},{sc})")
            return float(d)
        if k == "bool":
            s = str(value).strip().lower()
            if s in TRUE or value is True:
                return 1
            if s in FALSE or value is False:
                return 0
            raise ValueError("TYPE:expected boolean (true/false/1/0/Y/N)")
        if k == "date":
            s = str(value).strip()
            if not DATE_RE.match(s):
                raise ValueError("DATE:expected YYYY-MM-DD")
            date.fromisoformat(s)
            return s
        if k == "time":
            m = TIME_RE.match(str(value).strip())
            if not m or int(m[1]) > 23 or int(m[2]) > 59 or int(m[3] or 0) > 59:
                raise ValueError("TIME:expected HH:MM[:SS]")
            return f"{m[1]}:{m[2]}:{m[3] or '00'}"
        if k == "json":
            if isinstance(value, str):
                json.loads(value)
                return value
            return json.dumps(value, ensure_ascii=False)
        if k == "enum":
            s = str(value).strip()
            for e in col["enum"]:
                if s.upper() == e.upper():
                    return e
            raise ValueError("ENUM:must be one of " + ", ".join(col["enum"]))
    except (InvalidOperation, json.JSONDecodeError):
        iss.err(path, "INVALID_" + k.upper(), f"invalid {k} value: {str(value)[:60]!r}")
        return _BAD
    except ValueError as e:
        msg = str(e)
        code, _, text = msg.partition(":")
        if not text or not code.isupper():
            code, text = k.upper(), msg or f"invalid {k}"
        iss.err(path, {"TYPE": "INVALID_TYPE"}.get(code, "INVALID_" + code if not code.startswith("TOO") else code), text)
        return _BAD
    return value


_BAD = object()


# --------------------------------------------------------------------------- record validation
def _col_lookup(t):
    return {c["name"].lower(): c for c in t["columns"]}


def get_existing(conn, table, key):
    t = model()[table]
    where = " AND ".join(f'"{c}"=?' for c in t["pk"])
    r = conn.execute(f'SELECT * FROM "{table}" WHERE {where}', [key[c] for c in t["pk"]]).fetchone()
    return dict(r) if r else None


def next_id(conn, table, col):
    r = conn.execute(f'SELECT COALESCE(MAX("{col}"),0)+1 FROM "{table}"').fetchone()
    return r[0]


def _exists(conn, table, cols, vals):
    w = " AND ".join(f'"{c}"=?' for c in cols)
    return conn.execute(f'SELECT 1 FROM "{table}" WHERE {w} LIMIT 1', vals).fetchone() is not None


def validate(conn, table, data, iss, path="", *, extra_fields=(), skip_cols=(), autogen=True):
    """Validate+coerce one record for `table`.

    Returns (clean, existing) where `clean` holds only supplied columns (DB-ready),
    `existing` is the stored row if the PK matches one (update), else None.
    `extra_fields` are allowed non-column keys (nested children handled by the caller).
    `skip_cols` are columns the caller fills in itself (parent keys of nested children).
    """
    t = model()[table]
    if not isinstance(data, dict):
        iss.err(path, "INVALID_TYPE", "record must be an object")
        return None, None
    cols = _col_lookup(t)
    clean = {}
    for k, v in data.items():
        if k in extra_fields:
            continue
        c = cols.get(k.lower())
        if not c:
            iss.err(_p(path, k), "UNKNOWN_FIELD", f"'{k}' is not a column of {table}")
            continue
        cv = coerce(c, v, _p(path, c["name"]), iss)
        if cv is not _BAD:
            clean[c["name"]] = cv
    # auto-generated surrogate key (single BIGINT PK without AUTO_INCREMENT in the model)
    if autogen and len(t["pk"]) == 1:
        pkc = next(c for c in t["columns"] if c["name"] == t["pk"][0])
        if pkc["kind"] == "int" and clean.get(pkc["name"]) is None and pkc["name"] not in skip_cols:
            clean[pkc["name"]] = next_id(conn, table, pkc["name"])
            clean["__autoid__"] = True
    existing = None
    pk_vals = {c: clean.get(c) for c in t["pk"]}
    if all(v is not None for v in pk_vals.values()):
        existing = get_existing(conn, table, pk_vals)
    elif not any(c in skip_cols for c in t["pk"]):
        for c in t["pk"]:
            if clean.get(c) is None and not any(e["path"] == _p(path, c) for e in iss.errors):
                iss.err(_p(path, c), "REQUIRED", f"primary key field '{c}' is required")
    # required columns on insert
    if existing is None:
        for c in t["columns"]:
            if not c["nullable"] and clean.get(c["name"]) is None and c["name"] not in skip_cols \
                    and not any(e["path"] == _p(path, c["name"]) for e in iss.errors) and c["name"] not in t["pk"]:
                iss.err(_p(path, c["name"]), "REQUIRED", f"'{c['name']}' is required")
    else:
        for k, v in clean.items():
            if k == "__autoid__":
                continue
            c = cols[k.lower()]
            if v is None and not c["nullable"]:
                iss.err(_p(path, k), "REQUIRED", f"'{k}' cannot be null")
    # controlled vocabularies
    for (vt, vc), allowed in vocab.VOCAB.items():
        if vt == table and clean.get(vc) is not None and clean[vc] not in allowed:
            msg = f"'{clean[vc]}' is not in the controlled vocabulary: {', '.join(allowed)}"
            (iss.err if vocab.STRICT_VOCAB else iss.warn)(_p(path, vc), "INVALID_VALUE", msg)
    return clean, existing


def check_refs(conn, table, merged, iss, path="", skip_cols=()):
    """Hard + soft FK existence and implicit references. `merged` = existing row overlaid with clean."""
    t = model()[table]
    for fk in t["fks"]:
        vals = [merged.get(c) for c in fk["cols"]]
        if any(v is None for v in vals) or any(c in skip_cols for c in fk["cols"]):
            continue
        if not _exists(conn, fk["ref_table"], fk["ref_cols"], vals):
            iss.err(_p(path, fk["cols"][0]), "FK_NOT_FOUND",
                    f"{'/'.join(fk['cols'])}={'/'.join(map(str, vals))!r} not found in {fk['ref_table']}"
                    + (" (soft FK, enforced by the interface layer)" if fk["soft"] else ""))
    for (it, ic), (rt, rc) in implicit_refs().items():
        if it == table and merged.get(ic) is not None and not _exists(conn, rt, [rc], [merged[ic]]):
            iss.warn(_p(path, ic), "REF_NOT_FOUND", f"{ic}={merged[ic]!r} not found in {rt}.{rc} (no FK in the model)")


# --------------------------------------------------------------------------- write primitives
def write_row(conn, table, clean, existing):
    """INSERT or UPDATE. Returns 'inserted' | 'updated' | 'unchanged'."""
    t = model()[table]
    vals = {k: v for k, v in clean.items() if k != "__autoid__"}
    if existing is None:
        cols = list(vals)
        conn.execute(f'INSERT INTO "{table}" ({",".join(chr(34)+c+chr(34) for c in cols)}) '
                     f'VALUES ({",".join("?"*len(cols))})', [vals[c] for c in cols])
        return "inserted"
    sets = {k: v for k, v in vals.items() if k not in t["pk"] and existing.get(k) != v}
    if not sets:
        return "unchanged"
    where = " AND ".join(f'"{c}"=?' for c in t["pk"])
    conn.execute(f'UPDATE "{table}" SET {",".join(chr(34)+c+chr(34)+"=?" for c in sets)} WHERE {where}',
                 [*sets.values(), *[existing[c] for c in t["pk"]]])
    return "updated"


def pk_of(table, row):
    return {c: row.get(c) for c in model()[table]["pk"]}


def pk_label(table, row):
    return "/".join(str(row.get(c)) for c in model()[table]["pk"])


def upsert(conn, table, data, iss, path="", *, extra_fields=(), skip_cols=(), fill=None, rule=None):
    """Validate + FK-check + write. `fill` supplies parent keys; `rule(conn, merged, existing, iss, path)` is
    an optional business-rule callback. Returns (action, pk_dict) or (None, None) when errors recorded."""
    n_err = len(iss.errors)
    data = dict(data) if isinstance(data, dict) else data
    if fill and isinstance(data, dict):
        for k, v in fill.items():
            if k.lower() in {x.lower() for x in data} and data.get(k) not in (None, v):
                iss.err(_p(path, k), "KEY_MISMATCH", f"'{k}' must equal the parent's {v!r} (or be omitted)")
            data[k] = v
    clean, existing = validate(conn, table, data, iss, path, extra_fields=extra_fields,
                               skip_cols=() if fill else skip_cols)
    if clean is None or len(iss.errors) > n_err:
        return None, None
    merged = {**(existing or {}), **{k: v for k, v in clean.items() if k != "__autoid__"}}
    check_refs(conn, table, merged, iss, path)
    if rule:
        rule(conn, merged, existing, iss, path)
    if len(iss.errors) > n_err:
        return None, None
    action = write_row(conn, table, clean, existing)
    return action, pk_of(table, merged)


# --------------------------------------------------------------------------- generic reading
def label_col(table):
    t = model()[table]
    names = [c["name"] for c in t["columns"]]
    for cand in ("party_full_name", "name", "legal_name", "list_name", "branch_name", "terminal_name",
                 "entity_name", "person_name", "description", "keyword", "rm_email", "merchant_name"):
        if cand in names and cand not in t["pk"]:
            return cand
    return None


def lookup(conn, table, q="", limit=20):
    t = model()[table]
    lc = label_col(table)
    pk = t["pk"][0]
    sel = f'"{pk}" AS k' + (f', "{lc}" AS l' if lc else ", NULL AS l")
    where, args = "", []
    if q:
        conds = [f'CAST("{pk}" AS TEXT) LIKE ?']
        args = [f"%{q}%"]
        if lc:
            conds.append(f'"{lc}" LIKE ?')
            args.append(f"%{q}%")
        where = "WHERE " + " OR ".join(conds)
    rows = conn.execute(f'SELECT {sel} FROM "{t["name"]}" {where} ORDER BY 1 LIMIT {int(limit)}', args).fetchall()
    return [dict(key=r["k"], label=r["l"]) for r in rows]


def list_rows(conn, table, page=1, size=25, q="", sort=None, direction="asc", filters=None):
    t = model()[table]
    colnames = [c["name"] for c in t["columns"]]
    where, args = [], []
    for col, val in (filters or {}).items():
        if col in colnames:
            if val == "__null__":
                where.append(f'"{col}" IS NULL')
            else:
                where.append(f'"{col}" = ?')
                args.append(val)
    if q:
        textcols = [c["name"] for c in t["columns"] if c["kind"] in ("string", "text", "enum", "date", "int")]
        where.append("(" + " OR ".join(f'CAST("{c}" AS TEXT) LIKE ?' for c in textcols) + ")")
        args += [f"%{q}%"] * len(textcols)
    w = ("WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute(f'SELECT COUNT(*) FROM "{table}" {w}', args).fetchone()[0]
    order = ""
    if sort in colnames:
        order = f'ORDER BY "{sort}" {"DESC" if direction == "desc" else "ASC"}'
    else:
        order = "ORDER BY " + ",".join(f'"{c}"' for c in t["pk"])
    size = max(1, min(int(size), 500))
    rows = conn.execute(f'SELECT * FROM "{table}" {w} {order} LIMIT {size} OFFSET {(max(1,int(page))-1)*size}', args)
    return total, [dict(r) for r in rows]


def count_refs(conn, table, row):
    """For a row, how many child rows reference it (hard + soft FKs)."""
    out = []
    for rb in model()[table]["referenced_by"]:
        vals = [row.get(c) for c in rb["ref_cols"]]
        if any(v is None for v in vals):
            continue
        w = " AND ".join(f'"{c}"=?' for c in rb["cols"])
        n = conn.execute(f'SELECT COUNT(*) FROM "{rb["table"]}" WHERE {w}', vals).fetchone()[0]
        if n:
            out.append(dict(table=rb["table"], cols=rb["cols"], values=vals, count=n, soft=rb["soft"]))
    return out


def table_counts(conn):
    return {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in model()}


def integrity(conn):
    """Orphan check for every FK (hard, soft) and implicit reference."""
    res = []
    for t in model().values():
        for fk in t["fks"]:
            j = " AND ".join(f'c."{a}"=p."{b}"' for a, b in zip(fk["cols"], fk["ref_cols"]))
            nn = " AND ".join(f'c."{a}" IS NOT NULL' for a in fk["cols"])
            n = conn.execute(f'SELECT COUNT(*) FROM "{t["name"]}" c WHERE {nn} AND NOT EXISTS '
                             f'(SELECT 1 FROM "{fk["ref_table"]}" p WHERE {j})').fetchone()[0]
            res.append(dict(table=t["name"], column=",".join(fk["cols"]), ref=f'{fk["ref_table"]}.{",".join(fk["ref_cols"])}',
                            kind="soft FK" if fk["soft"] else "FK", orphans=n))
    for (tt, cc), (rt, rc) in implicit_refs().items():
        n = conn.execute(f'SELECT COUNT(*) FROM "{tt}" c WHERE c."{cc}" IS NOT NULL AND NOT EXISTS '
                         f'(SELECT 1 FROM "{rt}" p WHERE p."{rc}"=c."{cc}")').fetchone()[0]
        res.append(dict(table=tt, column=cc, ref=f"{rt}.{rc}", kind="implicit (no FK)", orphans=n))
    return res


def today():
    return date.today()


def horizon():
    return today() + timedelta(days=1)
