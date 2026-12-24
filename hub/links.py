"""The hub's own tiny database: which ES case belongs to which PR record."""
from __future__ import annotations

import sqlite3
from datetime import datetime

from . import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS links (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    es_case_id  INTEGER NOT NULL,           -- cases.id in the ES database
    pr_id       INTEGER NOT NULL UNIQUE,    -- payment_requests.id in the PR database (a PR belongs to one ES)
    source      TEXT NOT NULL,              -- created (made from the ES) | auto (matched by ES number / invoice) | manual
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_links_es ON links(es_case_id);
CREATE TABLE IF NOT EXISTS hub_imported (source TEXT PRIMARY KEY, at TEXT);   -- old separate databases already merged in
CREATE TABLE IF NOT EXISTS ignored (        -- auto-matches the user undid: never re-link them
    es_case_id INTEGER NOT NULL, pr_id INTEGER NOT NULL, PRIMARY KEY (es_case_id, pr_id)
);
"""


def _conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def init() -> None:
    c = _conn()
    try:
        c.executescript(SCHEMA)
        c.commit()
    finally:
        c.close()


def all_links() -> list[dict]:
    c = _conn()
    try:
        return [dict(r) for r in c.execute("SELECT * FROM links ORDER BY id")]
    finally:
        c.close()


def add(es_case_id: int, pr_id: int, source: str) -> None:
    c = _conn()
    try:
        c.execute("INSERT OR REPLACE INTO links(es_case_id, pr_id, source, created_at) VALUES(?,?,?,?)",
                  (es_case_id, pr_id, source, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        c.execute("DELETE FROM ignored WHERE es_case_id=? AND pr_id=?", (es_case_id, pr_id))
        c.commit()
    finally:
        c.close()


def remove(pr_id: int) -> None:
    c = _conn()
    try:
        row = c.execute("SELECT es_case_id FROM links WHERE pr_id=?", (pr_id,)).fetchone()
        if row:
            c.execute("INSERT OR IGNORE INTO ignored(es_case_id, pr_id) VALUES(?,?)", (row["es_case_id"], pr_id))
        c.execute("DELETE FROM links WHERE pr_id=?", (pr_id,))
        c.commit()
    finally:
        c.close()


def ignored() -> set[tuple[int, int]]:
    c = _conn()
    try:
        return {(r["es_case_id"], r["pr_id"]) for r in c.execute("SELECT * FROM ignored")}
    finally:
        c.close()
