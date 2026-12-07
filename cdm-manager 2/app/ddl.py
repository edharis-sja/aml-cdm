"""Parse the MySQL Workbench DDL (cdm.sql) into a model dict and derive a SQLite schema.

The .sql file stays the single source of truth: edit it, restart the app, and the
browser/editor/validation/interfaces follow the new model.
"""
import re
from pathlib import Path

SOURCE_RE = re.compile(r"\[(Both|AEG-only|Design addition)\]")
AEG_RE = re.compile(r"AEG-\d+")


def _scan_group(s, start):
    """s[start] == '('. Return index of matching ')' (quote aware)."""
    depth, i, q = 0, start, False
    while i < len(s):
        c = s[i]
        if q:
            if c == "\\":
                i += 1
            elif c == "'":
                if i + 1 < len(s) and s[i + 1] == "'":
                    i += 1
                else:
                    q = False
        else:
            if c == "'":
                q = True
            elif c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    return i
        i += 1
    raise ValueError("unbalanced parentheses")


def _split_top(s):
    parts, depth, cur, q, i = [], 0, [], False, 0
    while i < len(s):
        c = s[i]
        if q:
            cur.append(c)
            if c == "\\" and i + 1 < len(s):
                cur.append(s[i + 1])
                i += 1
            elif c == "'":
                if i + 1 < len(s) and s[i + 1] == "'":
                    cur.append("'")
                    i += 1
                else:
                    q = False
        else:
            if c == "'":
                q = True
                cur.append(c)
            elif c == "(":
                depth += 1
                cur.append(c)
            elif c == ")":
                depth -= 1
                cur.append(c)
            elif c == "," and depth == 0:
                parts.append("".join(cur).strip())
                cur = []
            else:
                cur.append(c)
        i += 1
    if "".join(cur).strip():
        parts.append("".join(cur).strip())
    return parts


RTF_LINK = re.compile(r"\{\\field\{\\\*\\fldinst\{HYPERLINK[^}]*\}\}\{\\fldrslt\s*(?:\\[A-Za-z0-9]+\s*)*([^{}]*)\}\}")


def clean_rtf(s):
    """Pasted rich text in COMMENTs ({\\field{...HYPERLINK...}{\\fldrslt ... Text}}) -> 'Text'."""
    return RTF_LINK.sub(lambda m: m.group(1).strip(), s)


def _unq(s):
    return s.replace("\\n", "\n").replace("''", "'").replace("\\'", "'")


def _names(s):
    # identifiers may or may not be backtick-quoted (Workbench exports differ)
    return re.findall(r"`?(\w+)`?", s)


COL_RE = re.compile(
    r"^`?(\w+)`?\s+(\w+)\s*(?:\((.*?)\))?\s*(NOT NULL|NULL)?\s*(?:COMMENT\s+'(.*)')?\s*$", re.S)
FK_RE = re.compile(
    r"^CONSTRAINT\s+`?(\w+)`?\s+FOREIGN KEY\s*\((.*?)\)\s*REFERENCES\s+(?:`?\w+`?\.)?`?(\w+)`?\s*\((.*?)\)", re.S)


def _kind(t, size):
    t = t.upper()
    if t in ("CHAR", "VARCHAR"):
        return "string"
    if t == "TEXT":
        return "text"
    if t in ("BIGINT", "INT", "INTEGER", "SMALLINT"):
        return "int"
    if t == "TINYINT":
        return "bool" if size == "1" else "int"
    if t in ("DECIMAL", "NUMERIC"):
        return "decimal"
    if t == "DATE":
        return "date"
    if t == "TIME":
        return "time"
    if t == "JSON":
        return "json"
    if t == "ENUM":
        return "enum"
    raise ValueError(f"unsupported type {t}")


def parse(sql_path):
    sql = Path(sql_path).read_text(encoding="utf-8")
    sql = re.sub(r"\\[ \t]*\r?\n", "\n", sql)  # tolerate a stray line-continuation backslash at end of line
    tables = {}
    for m in re.finditer(r"CREATE TABLE(?: IF NOT EXISTS)?\s+(?:`?\w+`?\.)?`?(\w+)`?\s*\(", sql):
        name = m.group(1)
        open_i = m.end() - 1
        close_i = _scan_group(sql, open_i)
        body = sql[open_i + 1:close_i]
        tail = re.match(r"\s*COMMENT\s*=\s*'(.*?)'", sql[close_i + 1:], re.S)
        tcomment = _unq(tail.group(1)) if tail else ""
        cat = re.sub(r"[\[\]]", "", tcomment).strip() or "Other"
        cols, pk, fks = [], [], []
        for item in _split_top(body):
            head = item.lstrip("`").split(None, 1)[0].upper() if item else ""
            if head not in ("PRIMARY", "CONSTRAINT", "FOREIGN", "KEY", "UNIQUE", "INDEX"):
                cm = COL_RE.match(item)
                if not cm:
                    raise ValueError(f"cannot parse column in {name}: {item[:80]}")
                cname, ctype, args, nn, comment = cm.groups()
                comment_raw = _unq(comment or "")
                comment = clean_rtf(comment_raw)
                size = scale = None
                enum = None
                if ctype.upper() == "ENUM":
                    enum = re.findall(r"'([^']*)'", args)
                elif args:
                    bits = [b.strip() for b in args.split(",")]
                    size = int(bits[0])
                    scale = int(bits[1]) if len(bits) > 1 else None
                kind = _kind(ctype, args.strip() if args else None)
                src = SOURCE_RE.search(comment)
                cols.append(dict(
                    name=cname, sql_type=ctype.upper(), size=size, scale=scale, enum=enum,
                    kind=kind, nullable=(nn != "NOT NULL"), comment=comment, comment_raw=comment_raw,
                    source=src.group(1) if src else None,
                    aegis=sorted(set(AEG_RE.findall(comment)), key=lambda x: int(x[4:])),
                ))
            elif item.upper().startswith("PRIMARY KEY"):
                pk = _names(item.split("(", 1)[1].rsplit(")", 1)[0])
            elif item.upper().startswith("CONSTRAINT"):
                fm = FK_RE.match(item)
                if not fm:
                    raise ValueError(f"cannot parse FK in {name}: {item[:80]}")
                fks.append(dict(name=fm.group(1), cols=_names(fm.group(2)),
                                ref_table=fm.group(3), ref_cols=_names(fm.group(4)), soft=False))
        for c in cols:
            c["pk"] = c["name"] in pk
            if c["pk"]:
                c["nullable"] = False
        tables[name] = dict(name=name, category=cat, comment=tcomment, columns=cols, pk=pk, fks=fks)
    # Mark FKs whose target is not the parent's PK as 'soft' (not enforceable by SQLite / not standard SQL)
    for t in tables.values():
        for fk in t["fks"]:
            parent = tables[fk["ref_table"]]
            fk["soft"] = fk["ref_cols"] != parent["pk"]
    # referenced_by
    for t in tables.values():
        t["referenced_by"] = []
    for t in tables.values():
        for fk in t["fks"]:
            tables[fk["ref_table"]]["referenced_by"].append(
                dict(table=t["name"], cols=fk["cols"], ref_cols=fk["ref_cols"], soft=fk["soft"], name=fk["name"]))
    return tables


def sqlite_ddl(tables):
    out = []
    for t in tables.values():
        lines = []
        for c in t["columns"]:
            ty = {"string": "TEXT", "text": "TEXT", "int": "INTEGER", "decimal": "NUMERIC",
                  "bool": "INTEGER", "date": "TEXT", "time": "TEXT", "json": "TEXT", "enum": "TEXT"}[c["kind"]]
            d = f'"{c["name"]}" {ty}'
            if not c["nullable"]:
                d += " NOT NULL"
            if c["kind"] == "bool":
                d += f' CHECK ("{c["name"]}" IN (0,1))'
            elif c["kind"] == "enum":
                vals = ",".join("'" + v + "'" for v in c["enum"])
                d += f' CHECK ("{c["name"]}" IN ({vals}))'
            elif c["kind"] == "json":
                d += f' CHECK ("{c["name"]}" IS NULL OR json_valid("{c["name"]}"))'
            lines.append(d)
        lines.append("PRIMARY KEY (" + ",".join(f'"{c}"' for c in t["pk"]) + ")")
        for fk in t["fks"]:
            if fk["soft"]:
                continue  # enforced by the application layer (see db.py)
            lines.append("FOREIGN KEY (" + ",".join(f'"{c}"' for c in fk["cols"]) + ") REFERENCES \""
                         + fk["ref_table"] + "\" (" + ",".join(f'"{c}"' for c in fk["ref_cols"]) + ")")
        out.append(f'CREATE TABLE IF NOT EXISTS "{t["name"]}" (\n  ' + ",\n  ".join(lines) + "\n);")
        seen = set()
        for fk in t["fks"]:
            if fk["cols"] == t["pk"][:len(fk["cols"])]:
                continue
            key = tuple(fk["cols"])
            if key in seen:
                continue
            seen.add(key)
            out.append(f'CREATE INDEX IF NOT EXISTS "ix_{t["name"]}__{"_".join(fk["cols"])}" ON "{t["name"]}" ('
                       + ",".join(f'"{c}"' for c in fk["cols"]) + ");")
    out.append('CREATE INDEX IF NOT EXISTS "ix_transaction__execution_date" ON "transaction" ("execution_date");')
    out.append('CREATE INDEX IF NOT EXISTS "ix_alert__status" ON "alert" ("status");')
    return "\n".join(out)


APP_DDL = """
CREATE TABLE IF NOT EXISTS _inbound_message (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  message_id TEXT NOT NULL,
  interface TEXT NOT NULL,
  source_system TEXT,
  received_at TEXT NOT NULL,
  status TEXT NOT NULL,
  http_status INTEGER,
  payload_hash TEXT,
  received INTEGER, accepted INTEGER, rejected INTEGER,
  duration_ms REAL,
  request TEXT, response TEXT
);
CREATE INDEX IF NOT EXISTS ix_inbound_message_id ON _inbound_message(message_id, interface);
CREATE TABLE IF NOT EXISTS _meta (key TEXT PRIMARY KEY, value TEXT);
"""
