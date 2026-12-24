"""SQLite layer.

Design rules (so data survives every future year):
  * Records are never DELETEd - they are soft-deleted (deleted_at) and can be restored.
    (The ES line-items of a record are replaced on edit; the previous list is kept in audit_log.)
  * Every field change on records / publishers is written to audit_log (old -> new).
  * Each record snapshots the publisher + bank details used at the time, so changing a
    publisher's bank next year never rewrites last year's papers.
  * Schema changes go through MIGRATIONS (PRAGMA user_version) - existing data is kept.
  * A dated copy of the database is written to data/backups/ the first time the app
    starts on each day.
The file is a plain SQLite database: open data/nkrc_pr.db directly in SQLiteStudio.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, date
from pathlib import Path

from . import config, es_tables

# --------------------------------------------------------------------------- schema
MIGRATIONS: list[str] = []

MIGRATIONS.append("""
CREATE TABLE publishers (
    pub_id               INTEGER PRIMARY KEY,           -- the number in NKRC/08(<pub_id>)/...
    name                 TEXT NOT NULL UNIQUE,          -- printed name, e.g. M/s ASTM Standards + DL (SEDL)
    file_slug            TEXT,                          -- used in es/<year>/<file_slug>_PR_csir.py
    pay_to               TEXT,
    address              TEXT,
    bank_account_name    TEXT,
    bank_account_holder  TEXT,
    bank_address         TEXT,
    bank_number          TEXT,
    aba_number           TEXT,                          -- ABA routing / IFSC / sort code
    sort_code_bic        TEXT,                          -- SWIFT / BIC
    fax_tax_info         TEXT,
    default_currency     TEXT,
    default_payment_mode TEXT,                          -- WIRE | NEFT
    default_gst_treatment TEXT,                         -- RCM | REIMBURSE | NONE
    default_gst_rate     REAL,
    default_series       TEXT DEFAULT 'CSIR',           -- CSIR | CSIR-LL
    aliases              TEXT,                          -- ';' separated alternative names (for AI matching)
    notes                TEXT,
    active               INTEGER NOT NULL DEFAULT 1,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);

CREATE TABLE payment_requests (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    year                 INTEGER NOT NULL,              -- subscription / ledger year, e.g. 2026
    financial_year       TEXT,                          -- e.g. 2026-27
    pub_id               INTEGER NOT NULL REFERENCES publishers(pub_id),
    series               TEXT,                          -- CSIR | CSIR-LL  (file-number series for the CSIR part)
    invoice_number       TEXT,
    invoice_date         TEXT,                          -- ISO yyyy-mm-dd
    subscription_period  TEXT,
    agreement_period     TEXT,
    budget_head_csir     TEXT,
    currency_type        TEXT,                          -- USD | GBP | EUR | INR ...
    currency_value       REAL,                          -- invoice value excluding GST, in currency_type
    exchange_rate        REAL,
    forex_date           TEXT,                          -- date of the forex rate proof
    gst_rate             REAL,
    gst_treatment        TEXT,                          -- RCM | REIMBURSE | NONE
    payment_mode         TEXT,                          -- WIRE | NEFT
    pr_date              TEXT,
    es_number            TEXT,
    es_date              TEXT,
    most_urgent          INTEGER NOT NULL DEFAULT 0,
    csir_lab_no          TEXT,  csir_amount  REAL,
    dst_lab_no           TEXT,  dst_amount   REAL,
    moes_lab_no          TEXT,  moes_amount  REAL,
    -- snapshot of publisher + bank at the time of this PR
    publisher_name       TEXT,
    pay_to               TEXT,
    publisher_address    TEXT,
    bank_account_name    TEXT,
    bank_account_holder  TEXT,
    bank_address         TEXT,
    bank_number          TEXT,
    aba_number           TEXT,
    sort_code_bic        TEXT,
    fax_tax_info         TEXT,
    overrides_json       TEXT,                          -- manual overrides of computed amounts
    notes                TEXT,
    status               TEXT NOT NULL DEFAULT 'draft', -- draft | generated
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL,
    deleted_at           TEXT
);
CREATE UNIQUE INDEX ux_pr_year_pub_invoice
    ON payment_requests(year, pub_id, invoice_number) WHERE deleted_at IS NULL;
CREATE INDEX ix_pr_year ON payment_requests(year);

CREATE TABLE es_lines (                                 -- rows of the ES budget table
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id  INTEGER NOT NULL REFERENCES payment_requests(id),
    part        TEXT NOT NULL,                          -- CSIR | DST | MoES
    inst_label  TEXT,                                   -- e.g. CSIR-19, DST-2 #
    period      TEXT,
    amount      REAL,
    sort_order  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX ix_lines_req ON es_lines(request_id);

CREATE TABLE documents (                                -- uploaded ES / invoice / forex proof
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id     INTEGER REFERENCES payment_requests(id),
    kind           TEXT NOT NULL,                       -- ES | INVOICE | FOREX | OTHER
    original_name  TEXT,
    stored_path    TEXT,                                -- relative to project folder
    sha256         TEXT,
    size_bytes     INTEGER,
    extracted_text TEXT,
    extraction_json TEXT,                               -- what the AI returned (raw)
    model_used     TEXT,
    uploaded_at    TEXT NOT NULL
);
CREATE INDEX ix_docs_req ON documents(request_id);

CREATE TABLE generated_files (                          -- every PR script / PDF ever produced
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id    INTEGER NOT NULL REFERENCES payment_requests(id),
    part          TEXT NOT NULL,                        -- CSIR | DST | MoES
    py_path       TEXT NOT NULL,
    pdf_path      TEXT,
    py_sha256     TEXT,                                 -- hash right after generation (detects hand edits)
    generated_at  TEXT NOT NULL,
    note          TEXT
);
CREATE INDEX ix_gen_req ON generated_files(request_id);

CREATE TABLE audit_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    table_name  TEXT NOT NULL,
    row_id      INTEGER,
    action      TEXT NOT NULL,                          -- insert | update | delete | restore
    field       TEXT,
    old_value   TEXT,
    new_value   TEXT
);
CREATE INDEX ix_audit_row ON audit_log(table_name, row_id);

CREATE TABLE settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL                                -- JSON
);
""")

# v2: the ES's own tables, copied verbatim into the Office Memorandum
MIGRATIONS.append("""
ALTER TABLE payment_requests ADD COLUMN es_tables_json TEXT;           -- JSON, see nkrc/es_tables.py
ALTER TABLE payment_requests ADD COLUMN use_es_tables INTEGER NOT NULL DEFAULT 1;
""")

# v3: per-record wording edits made in the document editor (merged over the default TEXT when the script is written)
MIGRATIONS.append("""
ALTER TABLE payment_requests ADD COLUMN text_json TEXT;
""")

# Add future migrations by appending strings above, e.g.
# MIGRATIONS.append("ALTER TABLE payment_requests ADD COLUMN something TEXT;")

RECORD_FIELDS = [
    "year", "financial_year", "pub_id", "series", "invoice_number", "invoice_date",
    "subscription_period", "agreement_period", "budget_head_csir", "currency_type",
    "currency_value", "exchange_rate", "forex_date", "gst_rate", "gst_treatment",
    "payment_mode", "pr_date", "es_number", "es_date", "most_urgent",
    "csir_lab_no", "csir_amount", "dst_lab_no", "dst_amount", "moes_lab_no", "moes_amount",
    "publisher_name", "pay_to", "publisher_address", "bank_account_name", "bank_account_holder",
    "bank_address", "bank_number", "aba_number", "sort_code_bic", "fax_tax_info",
    "notes",
]
REAL_FIELDS = {"currency_value", "exchange_rate", "gst_rate", "csir_amount", "dst_amount", "moes_amount"}
INT_FIELDS = {"year", "pub_id", "most_urgent"}

PUBLISHER_FIELDS = [
    "name", "file_slug", "pay_to", "address", "bank_account_name", "bank_account_holder",
    "bank_address", "bank_number", "aba_number", "sort_code_bic", "fax_tax_info",
    "default_currency", "default_payment_mode", "default_gst_treatment", "default_gst_rate",
    "default_series", "aliases", "notes", "active",
]

# --------------------------------------------------------------------------- plumbing


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect() -> sqlite3.Connection:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def session():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create / migrate the database, seed settings + sample publishers, daily backup."""
    existed = config.DB_PATH.exists()
    conn = connect()
    try:
        ver = conn.execute("PRAGMA user_version").fetchone()[0]
        if existed and ver < len(MIGRATIONS):
            _backup(conn, tag=f"before_migration_v{ver}")
        for i in range(ver, len(MIGRATIONS)):
            conn.executescript(MIGRATIONS[i])
            conn.execute(f"PRAGMA user_version = {i + 1}")
        conn.commit()
        for key, val in config.DEFAULT_SETTINGS.items():
            if conn.execute("SELECT 1 FROM settings WHERE key=?", (key,)).fetchone() is None:
                conn.execute("INSERT INTO settings(key,value) VALUES(?,?)", (key, json.dumps(val)))
        if conn.execute("SELECT COUNT(*) FROM publishers").fetchone()[0] == 0:
            for p in config.SEED_PUBLISHERS:
                _insert_publisher(conn, p, log=False)
        conn.commit()
        _daily_backup(conn)
    finally:
        conn.close()


def _backup(conn: sqlite3.Connection, tag: str) -> Path:
    config.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    dest = config.BACKUP_DIR / f"nkrc_pr_{datetime.now():%Y%m%d_%H%M%S}_{tag}.db"
    out = sqlite3.connect(dest)
    try:
        conn.backup(out)
    finally:
        out.close()
    return dest


def _daily_backup(conn: sqlite3.Connection) -> None:
    config.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = f"nkrc_pr_{date.today():%Y%m%d}_"
    if not any(p.name.startswith(stamp) for p in config.BACKUP_DIR.glob("*.db")):
        _backup(conn, tag="daily")


# --------------------------------------------------------------------------- audit


def _audit(conn, table: str, row_id: int, action: str, old: dict | None, new: dict | None) -> None:
    ts = now()
    if action in ("insert",):
        conn.execute(
            "INSERT INTO audit_log(ts,table_name,row_id,action,field,old_value,new_value) VALUES(?,?,?,?,?,?,?)",
            (ts, table, row_id, action, None, None, json.dumps(new, default=str, ensure_ascii=False)))
        return
    if action in ("delete", "restore"):
        conn.execute(
            "INSERT INTO audit_log(ts,table_name,row_id,action) VALUES(?,?,?,?)", (ts, table, row_id, action))
        return
    for k, v in (new or {}).items():
        o = (old or {}).get(k)
        if _norm(o) != _norm(v):
            conn.execute(
                "INSERT INTO audit_log(ts,table_name,row_id,action,field,old_value,new_value) VALUES(?,?,?,?,?,?,?)",
                (ts, table, row_id, "update", k, None if o is None else _disp(o), None if v is None else _disp(v)))


def _disp(v) -> str:
    return str(int(v)) if isinstance(v, float) and v == int(v) else str(v)


def _norm(v):
    if v is None or v == "":
        return ""
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v)


# --------------------------------------------------------------------------- settings


def get_setting(key: str, conn=None):
    own = conn is None
    conn = conn or connect()
    try:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        base = json.loads(json.dumps(config.DEFAULT_SETTINGS.get(key, {})))
        if row:
            stored = json.loads(row["value"])
            if isinstance(base, dict) and isinstance(stored, dict):
                _deep_update(base, stored)
                return base
            return stored
        return base
    finally:
        if own:
            conn.close()


def _deep_update(base: dict, upd: dict) -> None:
    for k, v in upd.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_update(base[k], v)
        else:
            base[k] = v


def set_setting(key: str, value) -> None:
    with session() as conn:
        old = get_setting(key, conn)
        conn.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (key, json.dumps(value, ensure_ascii=False)))
        _audit(conn, "settings", 0, "update", {key: json.dumps(old)}, {key: json.dumps(value)})


# --------------------------------------------------------------------------- publishers


def _slugify(text: str) -> str:
    import re
    t = re.sub(r"\bM/s\b", "", text or "", flags=re.I)
    t = re.sub(r"\b(pvt|ltd|private|limited|for|and|the|inc)\b\.?", "", t, flags=re.I)
    t = re.sub(r"[^A-Za-z0-9]+", "_", t).strip("_").lower()
    return t or "publisher"


def _insert_publisher(conn, data: dict, log: bool = True) -> int:
    row = {k: data.get(k) for k in PUBLISHER_FIELDS}
    row["file_slug"] = row.get("file_slug") or _slugify(row.get("name"))
    row["active"] = 1 if row.get("active") in (None, "", 1, "1", True, "on") else 0
    ts = now()
    cols = ["pub_id"] + PUBLISHER_FIELDS + ["created_at", "updated_at"]
    pub_id = data.get("pub_id") or next_pub_id(conn)
    conn.execute(f"INSERT INTO publishers({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                 [pub_id] + [row[k] for k in PUBLISHER_FIELDS] + [ts, ts])
    if log:
        _audit(conn, "publishers", pub_id, "insert", None, {**row, "pub_id": pub_id})
    return int(pub_id)


def next_pub_id(conn=None) -> int:
    own = conn is None
    conn = conn or connect()
    try:
        return (conn.execute("SELECT COALESCE(MAX(pub_id),0) FROM publishers").fetchone()[0]) + 1
    finally:
        if own:
            conn.close()


def list_publishers(active_only: bool = True) -> list[dict]:
    with session() as conn:
        q = "SELECT * FROM publishers" + (" WHERE active=1" if active_only else "") + " ORDER BY name"
        return [dict(r) for r in conn.execute(q)]


def get_publisher(pub_id: int) -> dict | None:
    with session() as conn:
        r = conn.execute("SELECT * FROM publishers WHERE pub_id=?", (pub_id,)).fetchone()
        return dict(r) if r else None


def save_publisher(data: dict) -> int:
    """Insert or update (by pub_id).  Returns pub_id."""
    with session() as conn:
        pub_id = data.get("pub_id")
        existing = conn.execute("SELECT * FROM publishers WHERE pub_id=?", (pub_id,)).fetchone() if pub_id else None
        if not existing:
            return _insert_publisher(conn, data)
        new = {k: data.get(k, existing[k]) for k in PUBLISHER_FIELDS}
        new["default_gst_rate"] = _to_real(new.get("default_gst_rate"))
        new["active"] = 1 if new.get("active") in (None, "", 1, "1", True, "on") else 0
        old = dict(existing)
        sets = ", ".join(f"{k}=?" for k in PUBLISHER_FIELDS)
        conn.execute(f"UPDATE publishers SET {sets}, updated_at=? WHERE pub_id=?",
                     [new[k] for k in PUBLISHER_FIELDS] + [now(), pub_id])
        _audit(conn, "publishers", pub_id, "update", old, new)
        return int(pub_id)


def find_publisher(name: str | None = None, pub_id: int | None = None) -> dict | None:
    """Match by id first, then by name / alias (case-insensitive, punctuation-light)."""
    pubs = list_publishers(active_only=False)
    if pub_id:
        for p in pubs:
            if p["pub_id"] == int(pub_id):
                return p
    if not name:
        return None

    def norm(s):
        import re
        return re.sub(r"[^a-z0-9]+", " ", (s or "").lower().replace("m/s", "")).strip()

    n = norm(name)
    if not n:
        return None
    for p in pubs:
        names = [p["name"], p.get("bank_account_name"), p.get("pay_to")] + (p.get("aliases") or "").split(";")
        if any(norm(x) == n for x in names if x):
            return p
    for p in pubs:
        names = [p["name"], p.get("bank_account_name")] + (p.get("aliases") or "").split(";")
        for x in names:
            nx = norm(x)
            if nx and (nx in n or n in nx) and min(len(nx), len(n)) >= 6:
                return p
    return None


# --------------------------------------------------------------------------- records


def _to_real(v):
    if v in (None, ""):
        return None
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def _clean_record(data: dict) -> dict:
    row = {}
    for k in RECORD_FIELDS:
        v = data.get(k)
        if k in REAL_FIELDS:
            v = _to_real(v)
        elif k in INT_FIELDS:
            v = int(v) if str(v or "").strip().lstrip("-").isdigit() else (0 if k == "most_urgent" else None)
        elif isinstance(v, str):
            v = v.strip()
        row[k] = v
    return row


def save_record(data: dict, lines: list[dict] | None = None, record_id: int | None = None) -> int:
    row = _clean_record(data)
    overrides = data.get("overrides") or {}
    overrides = {k: v for k, v in overrides.items() if v not in (None, "")}
    ov_json = json.dumps(overrides) if overrides else None
    tabs = es_tables.normalize(data.get("es_tables"))
    tabs_json = json.dumps(tabs, ensure_ascii=False) if tabs else None
    use_tabs = 0 if str(data.get("use_es_tables", 1)) in ("0", "False", "") else 1
    with session() as conn:
        if record_id:
            old = conn.execute("SELECT * FROM payment_requests WHERE id=?", (record_id,)).fetchone()
            if old is None:
                raise KeyError(f"record {record_id} not found")
            if "es_tables" not in data:                      # callers that do not know about the tables keep them
                tabs_json = old["es_tables_json"]
            if "use_es_tables" not in data:
                use_tabs = old["use_es_tables"]
            sets = ", ".join(f"{k}=?" for k in RECORD_FIELDS)
            conn.execute(f"UPDATE payment_requests SET {sets}, overrides_json=?, es_tables_json=?, use_es_tables=?, "
                         f"updated_at=? WHERE id=?",
                         [row[k] for k in RECORD_FIELDS] + [ov_json, tabs_json, use_tabs, now(), record_id])
            _audit(conn, "payment_requests", record_id, "update", dict(old),
                   {**row, "overrides_json": ov_json, "es_tables_json": tabs_json, "use_es_tables": use_tabs})
        else:
            ts = now()
            cols = RECORD_FIELDS + ["overrides_json", "es_tables_json", "use_es_tables", "status", "created_at", "updated_at"]
            cur = conn.execute(
                f"INSERT INTO payment_requests({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                [row[k] for k in RECORD_FIELDS] + [ov_json, tabs_json, use_tabs, "draft", ts, ts])
            record_id = cur.lastrowid
            _audit(conn, "payment_requests", record_id, "insert", None, row)
        if lines is not None:
            old_lines = [dict(r) for r in conn.execute(
                "SELECT part,inst_label,period,amount FROM es_lines WHERE request_id=? ORDER BY sort_order", (record_id,))]
            new_lines = [{"part": l.get("part") or "CSIR", "inst_label": l.get("inst_label"),
                          "period": l.get("period"), "amount": _to_real(l.get("amount"))}
                         for l in lines if any(str(l.get(k) or "").strip() for k in ("inst_label", "period", "amount"))]
            if old_lines != new_lines:
                # es_lines is a child list: the previous version is preserved in audit_log, not lost.
                conn.execute("DELETE FROM es_lines WHERE request_id=?", (record_id,))
                for i, l in enumerate(new_lines):
                    conn.execute("INSERT INTO es_lines(request_id,part,inst_label,period,amount,sort_order) VALUES(?,?,?,?,?,?)",
                                 (record_id, l["part"], l["inst_label"], l["period"], l["amount"], i))
                _audit(conn, "payment_requests", record_id, "update", {"es_lines": json.dumps(old_lines)},
                       {"es_lines": json.dumps(new_lines)})
    return int(record_id)


def _row_to_record(conn, r) -> dict:
    rec = dict(r)
    rec["overrides"] = json.loads(rec.pop("overrides_json") or "{}")
    rec["es_tables"] = json.loads(rec.pop("es_tables_json") or "null")
    rec["text_overrides"] = json.loads(rec.pop("text_json", None) or "{}")
    return rec


def get_record(record_id: int) -> tuple[dict, list[dict]] | None:
    with session() as conn:
        r = conn.execute("SELECT * FROM payment_requests WHERE id=?", (record_id,)).fetchone()
        if not r:
            return None
        lines = [dict(x) for x in conn.execute(
            "SELECT part,inst_label,period,amount FROM es_lines WHERE request_id=? ORDER BY sort_order", (record_id,))]
        return _row_to_record(conn, r), lines


def find_record(year: int, pub_id: int, invoice_number: str) -> dict | None:
    with session() as conn:
        r = conn.execute("SELECT * FROM payment_requests WHERE year=? AND pub_id=? AND invoice_number=? AND deleted_at IS NULL",
                         (year, pub_id, invoice_number)).fetchone()
        return _row_to_record(conn, r) if r else None


def list_records(year: int | None = None, pub_id: int | None = None, q: str | None = None,
                 include_deleted: bool = False) -> list[dict]:
    sql = ("SELECT r.*, p.file_slug FROM payment_requests r LEFT JOIN publishers p ON p.pub_id=r.pub_id WHERE 1=1")
    args: list = []
    if not include_deleted:
        sql += " AND r.deleted_at IS NULL"
    if year:
        sql += " AND r.year=?"; args.append(year)
    if pub_id:
        sql += " AND r.pub_id=?"; args.append(pub_id)
    if q:
        sql += " AND (r.publisher_name LIKE ? OR r.invoice_number LIKE ? OR r.es_number LIKE ?)"
        args += [f"%{q}%"] * 3
    sql += " ORDER BY r.year DESC, r.id DESC"
    with session() as conn:
        return [dict(r) for r in conn.execute(sql, args)]


def years_available() -> list[int]:
    with session() as conn:
        ys = [r[0] for r in conn.execute("SELECT DISTINCT year FROM payment_requests ORDER BY year DESC")]
    this = date.today().year
    return sorted(set(ys) | set(range(this - 2, this + 11)), reverse=True)


def set_deleted(record_id: int, deleted: bool) -> None:
    with session() as conn:
        conn.execute("UPDATE payment_requests SET deleted_at=?, updated_at=? WHERE id=?",
                     (now() if deleted else None, now(), record_id))
        _audit(conn, "payment_requests", record_id, "delete" if deleted else "restore", None, None)


def set_text_overrides(record_id: int, overrides: dict | None) -> None:
    ov = {k: v for k, v in (overrides or {}).items()}
    js = json.dumps(ov, ensure_ascii=False) if ov else None
    with session() as conn:
        old = conn.execute("SELECT text_json FROM payment_requests WHERE id=?", (record_id,)).fetchone()
        conn.execute("UPDATE payment_requests SET text_json=?, updated_at=? WHERE id=?", (js, now(), record_id))
        _audit(conn, "payment_requests", record_id, "update", {"text_json": old[0] if old else None}, {"text_json": js})


def set_es_tables(record_id: int, tables: dict | None) -> None:
    tabs = es_tables.normalize(tables)
    js = json.dumps(tabs, ensure_ascii=False) if tabs else None
    with session() as conn:
        old = conn.execute("SELECT es_tables_json FROM payment_requests WHERE id=?", (record_id,)).fetchone()
        conn.execute("UPDATE payment_requests SET es_tables_json=?, updated_at=? WHERE id=?", (js, now(), record_id))
        _audit(conn, "payment_requests", record_id, "update", {"es_tables_json": old[0] if old else None}, {"es_tables_json": js})


def set_status(record_id: int, status: str) -> None:
    with session() as conn:
        conn.execute("UPDATE payment_requests SET status=?, updated_at=? WHERE id=?", (status, now(), record_id))


# --------------------------------------------------------------------------- documents / generated files


def add_document(request_id: int | None, kind: str, original_name: str, stored_path: str, sha256: str,
                 size: int, text: str | None, extraction: dict | None, model: str | None) -> int:
    with session() as conn:
        cur = conn.execute(
            "INSERT INTO documents(request_id,kind,original_name,stored_path,sha256,size_bytes,extracted_text,"
            "extraction_json,model_used,uploaded_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (request_id, kind, original_name, stored_path, sha256, size, text,
             json.dumps(extraction, ensure_ascii=False, default=str) if extraction is not None else None, model, now()))
        return cur.lastrowid


def attach_documents(doc_ids: list[int], request_id: int) -> None:
    with session() as conn:
        for d in doc_ids:
            conn.execute("UPDATE documents SET request_id=? WHERE id=?", (request_id, d))


def list_documents(request_id: int) -> list[dict]:
    with session() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id,kind,original_name,stored_path,sha256,size_bytes,model_used,uploaded_at FROM documents "
            "WHERE request_id=? ORDER BY id", (request_id,))]


def get_document(doc_id: int) -> dict | None:
    with session() as conn:
        r = conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
        return dict(r) if r else None


def log_generated(request_id: int, part: str, py_path: str, pdf_path: str | None, sha: str, note: str = "") -> None:
    with session() as conn:
        conn.execute("INSERT INTO generated_files(request_id,part,py_path,pdf_path,py_sha256,generated_at,note) "
                     "VALUES(?,?,?,?,?,?,?)", (request_id, part, py_path, pdf_path, sha, now(), note))


def last_generated(request_id: int, part: str) -> dict | None:
    with session() as conn:
        r = conn.execute("SELECT * FROM generated_files WHERE request_id=? AND part=? ORDER BY id DESC LIMIT 1",
                         (request_id, part)).fetchone()
        return dict(r) if r else None


def generated_for(request_id: int) -> list[dict]:
    with session() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM generated_files WHERE request_id=? ORDER BY id DESC", (request_id,))]


def path_owner(py_path: str) -> int | None:
    with session() as conn:
        r = conn.execute("SELECT request_id FROM generated_files WHERE py_path=? ORDER BY id DESC LIMIT 1",
                         (py_path,)).fetchone()
        return r[0] if r else None


def audit_for(table: str, row_id: int, limit: int = 200) -> list[dict]:
    with session() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM audit_log WHERE table_name=? AND row_id=? ORDER BY id DESC LIMIT ?", (table, row_id, limit))]
