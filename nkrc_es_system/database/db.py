"""
SQLite database layer for the NKRC Expenditure Sanction (ES) system.
Runs 100% locally -- the DB is a single file (data/nkrc_es.db), no server needed.
"""
import sqlite3
import os
import json
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.environ.get("NKRC_DB") or os.path.join(DATA_DIR, "nkrc_es.db")   # NKRC_DB: the one shared database of the NKRC suite


def get_conn():
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _add_column_if_missing(conn, table, column, coltype):
    """Safe migration: adds a column to an existing table if it isn't there
    yet. Needed because CREATE TABLE IF NOT EXISTS does nothing on a database
    file that already exists from before this column was introduced."""
    existing = [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    if column not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {coltype}")


def init_db():
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS cases (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'draft',       -- draft, reviewed, finalized
        institute TEXT,                              -- comma-joined funded institutes, set at generate time
        year TEXT,
        vendor_name TEXT,
        publisher_name TEXT,

        -- source files
        minutes_file TEXT,
        po_file TEXT,
        invoice_file TEXT,

        -- raw OCR text (kept for audit / re-parsing)
        minutes_raw_text TEXT,
        po_raw_text TEXT,
        invoice_raw_text TEXT,

        -- extracted / user-confirmed structured fields (JSON blobs, see extraction/*.py for shape)
        minutes_fields TEXT,     -- JSON: {ref_doc, page, sr_no, publisher, labs:[...], prev_year_info, this_year_info}
        po_fields TEXT,          -- JSON: {po_no, po_date, subscription_start, subscription_end}
        invoice_fields TEXT,     -- JSON: {invoice_no, invoice_date, currency, lab_breakdown:[{institute,no_of_instt,amount}], gst_percent, exchange_rate}
        negotiated_pricing TEXT, -- JSON: result of parse_negotiated_pricing_table() on the Minutes, when that table format is present
        po_lab_level TEXT,       -- JSON: result of parse_po_lab_level_table() on the PO, for single-lab (not consortium-wide) subscriptions
        ai_fields TEXT,          -- JSON: fields extracted by the local LLM (ai/qa.py), when Ollama is available
        ai_used INTEGER DEFAULT 0,  -- 1 if Ollama was available/used for this case

        -- final data actually used to generate the ES (after user edits in review screen)
        final_fields TEXT,       -- JSON

        fund_availability TEXT,  -- JSON: {"CSIR": true, "DST": false, "MoES": true}
        generated_docs TEXT,     -- JSON: [{institute, es_number, docx_path, pdf_path, payment_plan}]

        es_number TEXT,
        docx_path TEXT,
        pdf_path TEXT,
        xlsx_path TEXT
    )
    """)
    conn.commit()

    # Safe to run every startup, even on a brand new DB -- no-ops if columns already exist.
    for col, coltype in [("fund_availability", "TEXT"), ("generated_docs", "TEXT"), ("negotiated_pricing", "TEXT"), ("po_lab_level", "TEXT"), ("xlsx_path", "TEXT")]:
        _add_column_if_missing(conn, "cases", col, coltype)
    conn.commit()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS es_serial_counter (
        institute TEXT PRIMARY KEY,
        last_serial INTEGER NOT NULL DEFAULT 0
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS doc_chunks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        case_id INTEGER NOT NULL,
        source TEXT NOT NULL,        -- 'minutes' / 'po' / 'invoice'
        page_no INTEGER,
        chunk_index INTEGER,
        text TEXT NOT NULL,
        embedding TEXT,              -- JSON array of floats
        FOREIGN KEY (case_id) REFERENCES cases (id) ON DELETE CASCADE
    )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_chunks_case ON doc_chunks (case_id, source)")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS chat_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        case_id INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        role TEXT NOT NULL,          -- 'user' / 'assistant'
        content TEXT NOT NULL,
        sources TEXT                 -- JSON: [{source, page_no, snippet}]
    )
    """)

    conn.commit()
    conn.close()


def create_case(institute=""):
    conn = get_conn()
    now = datetime.now().isoformat(timespec="seconds")
    cur = conn.execute(
        "INSERT INTO cases (created_at, updated_at, status, institute) VALUES (?,?,?,?)",
        (now, now, "draft", institute)
    )
    conn.commit()
    case_id = cur.lastrowid
    conn.close()
    return case_id


def update_case(case_id, **fields):
    """Generic partial update. JSON-serializable values under keys ending in _fields
    or named minutes_fields/po_fields/invoice_fields/final_fields get json.dumps'd."""
    if not fields:
        return
    conn = get_conn()
    json_keys = {"minutes_fields", "po_fields", "invoice_fields", "final_fields", "ai_fields", "fund_availability", "generated_docs", "negotiated_pricing", "po_lab_level"}
    set_clauses = []
    values = []
    for k, v in fields.items():
        if k in json_keys and not isinstance(v, str):
            v = json.dumps(v, ensure_ascii=False)
        set_clauses.append(f"{k} = ?")
        values.append(v)
    set_clauses.append("updated_at = ?")
    values.append(datetime.now().isoformat(timespec="seconds"))
    values.append(case_id)
    conn.execute(f"UPDATE cases SET {', '.join(set_clauses)} WHERE id = ?", values)
    conn.commit()
    conn.close()


def get_case(case_id):
    conn = get_conn()
    row = conn.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
    conn.close()
    if row is None:
        return None
    case = dict(row)
    for k in ("minutes_fields", "po_fields", "invoice_fields", "final_fields", "ai_fields", "fund_availability", "generated_docs", "negotiated_pricing", "po_lab_level"):
        if case.get(k):
            try:
                case[k] = json.loads(case[k])
            except (json.JSONDecodeError, TypeError):
                pass
    return case


def list_cases(limit=200):
    conn = get_conn()
    rows = conn.execute(
        "SELECT id, created_at, institute, status, vendor_name, publisher_name, year, es_number "
        "FROM cases ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def next_es_serial(institute):
    """Returns and increments the running serial number used in the ES number pattern."""
    conn = get_conn()
    row = conn.execute("SELECT last_serial FROM es_serial_counter WHERE institute = ?", (institute,)).fetchone()
    if row is None:
        conn.execute("INSERT INTO es_serial_counter (institute, last_serial) VALUES (?, 1)", (institute,))
        serial = 1
    else:
        serial = row["last_serial"] + 1
        conn.execute("UPDATE es_serial_counter SET last_serial = ? WHERE institute = ?", (serial, institute))
    conn.commit()
    conn.close()
    return serial


def get_known_vendors():
    conn = get_conn()
    rows = conn.execute(
        "SELECT DISTINCT vendor_name FROM cases WHERE vendor_name IS NOT NULL AND vendor_name != '' ORDER BY vendor_name"
    ).fetchall()
    conn.close()
    return [r["vendor_name"] for r in rows]


def get_known_publishers():
    conn = get_conn()
    rows = conn.execute(
        "SELECT DISTINCT publisher_name FROM cases WHERE publisher_name IS NOT NULL AND publisher_name != '' ORDER BY publisher_name"
    ).fetchall()
    conn.close()
    return [r["publisher_name"] for r in rows]


def delete_case(case_id):
    conn = get_conn()
    conn.execute("DELETE FROM cases WHERE id = ?", (case_id,))
    conn.execute("DELETE FROM doc_chunks WHERE case_id = ?", (case_id,))
    conn.execute("DELETE FROM chat_history WHERE case_id = ?", (case_id,))
    conn.commit()
    conn.close()


# ---------------- RAG chunk storage ----------------

def clear_chunks(case_id, source=None):
    conn = get_conn()
    if source:
        conn.execute("DELETE FROM doc_chunks WHERE case_id = ? AND source = ?", (case_id, source))
    else:
        conn.execute("DELETE FROM doc_chunks WHERE case_id = ?", (case_id,))
    conn.commit()
    conn.close()


def save_chunk(case_id, source, page_no, chunk_index, text, embedding):
    conn = get_conn()
    conn.execute(
        "INSERT INTO doc_chunks (case_id, source, page_no, chunk_index, text, embedding) VALUES (?,?,?,?,?,?)",
        (case_id, source, page_no, chunk_index, text, json.dumps(embedding))
    )
    conn.commit()
    conn.close()


def get_chunks(case_id, source=None):
    conn = get_conn()
    if source:
        rows = conn.execute(
            "SELECT * FROM doc_chunks WHERE case_id = ? AND source = ?", (case_id, source)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM doc_chunks WHERE case_id = ?", (case_id,)).fetchall()
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        try:
            d["embedding"] = json.loads(d["embedding"]) if d["embedding"] else None
        except (json.JSONDecodeError, TypeError):
            d["embedding"] = None
        result.append(d)
    return result


def has_chunks(case_id):
    conn = get_conn()
    row = conn.execute("SELECT COUNT(*) as c FROM doc_chunks WHERE case_id = ?", (case_id,)).fetchone()
    conn.close()
    return row["c"] > 0


# ---------------- Chat history (Q&A about the uploaded documents) ----------------

def add_chat_message(case_id, role, content, sources=None):
    conn = get_conn()
    conn.execute(
        "INSERT INTO chat_history (case_id, created_at, role, content, sources) VALUES (?,?,?,?,?)",
        (case_id, datetime.now().isoformat(timespec="seconds"), role, content,
         json.dumps(sources, ensure_ascii=False) if sources else None)
    )
    conn.commit()
    conn.close()


def get_chat_history(case_id):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM chat_history WHERE case_id = ? ORDER BY id ASC", (case_id,)
    ).fetchall()
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        if d.get("sources"):
            try:
                d["sources"] = json.loads(d["sources"])
            except (json.JSONDecodeError, TypeError):
                d["sources"] = []
        else:
            d["sources"] = []
        result.append(d)
    return result
