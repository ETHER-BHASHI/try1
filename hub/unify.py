"""One database for everything.

nkrc_suite/data/nkrc.db holds the ES tables (cases, ...), the PR tables (payment_requests, publishers, ...) and the hub's
links.  Databases from the old separate installs are merged in once, copy-only (the old files are never changed):
    nkrc_pr/data/nkrc_pr.db        nkrc_es_system/data/nkrc_es.db        hub_data/nkrc_hub.db
"""
from __future__ import annotations

import shutil
import sqlite3
from datetime import datetime

from . import DB_PATH, ES_DIR, HUB_DATA, PR_DIR

LEGACY = {
    "pr": PR_DIR / "data" / "nkrc_pr.db",
    "es": ES_DIR / "data" / "nkrc_es.db",
    "hub": HUB_DATA / "nkrc_hub.db",
}
# parents before children; tables that the tools fill with defaults on first start are replaced, not appended to
ORDER = {"pr": ["publishers", "settings", "payment_requests", "es_lines", "documents", "generated_files", "audit_log"],
         "es": ["cases", "es_serial_counter", "doc_chunks", "chat_history"], "hub": ["links", "ignored"]}
REPLACE = {"pr": {"publishers", "settings"}, "es": {"es_serial_counter"}, "hub": set()}


def _conn():
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def prepare() -> bool:
    """Before the tools start: if there is no shared database yet but an old PR database exists, start from a copy of
    it (keeps its schema version and all data).  Returns True when that happened."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not DB_PATH.exists() and LEGACY["pr"].exists():
        shutil.copy2(LEGACY["pr"], DB_PATH)
        c = _conn()
        try:
            c.execute("CREATE TABLE IF NOT EXISTS hub_imported (source TEXT PRIMARY KEY, at TEXT)")
            c.execute("INSERT OR REPLACE INTO hub_imported VALUES('pr', ?)", (datetime.now().isoformat(timespec="seconds"),))
            c.commit()
        finally:
            c.close()
        return True
    return False


def _copy_table(c: sqlite3.Connection, table: str, replace: bool) -> int:
    new = [r[1] for r in c.execute(f"PRAGMA main.table_info({table})")]
    old = [r[1] for r in c.execute(f"PRAGMA old.table_info({table})")]
    cols = [x for x in old if x in new]
    if not new or not cols:
        return 0
    if replace:
        c.execute(f"DELETE FROM main.{table}")
    elif c.execute(f"SELECT COUNT(*) FROM main.{table}").fetchone()[0]:
        return 0
    lst = ",".join(cols)
    return c.execute(f"INSERT INTO main.{table}({lst}) SELECT {lst} FROM old.{table}").rowcount


def import_legacy() -> list[str]:
    """After the tools have created their tables: merge each old database once.  Returns a log of what was merged."""
    log = []
    c = _conn()
    try:
        c.execute("CREATE TABLE IF NOT EXISTS hub_imported (source TEXT PRIMARY KEY, at TEXT)")
        done = {r[0] for r in c.execute("SELECT source FROM hub_imported")}
        for name, path in LEGACY.items():
            if name in done or not path.exists():
                continue
            c.execute("PRAGMA foreign_keys = OFF")
            c.execute("ATTACH DATABASE ? AS old", (str(path),))
            try:
                present = {r[0] for r in c.execute("SELECT name FROM old.sqlite_master WHERE type='table'")}
                total = 0
                for t in ORDER[name]:
                    if t in present:
                        if name == "pr" and t in REPLACE["pr"] and c.execute("SELECT COUNT(*) FROM old.payment_requests").fetchone()[0] == 0:
                            continue          # an empty old PR database has nothing worth replacing the defaults with
                        total += max(0, _copy_table(c, t, t in REPLACE[name]))
                c.execute("INSERT OR REPLACE INTO hub_imported VALUES(?,?)", (name, datetime.now().isoformat(timespec="seconds")))
                c.commit()
                log.append(f"merged {total} rows from the old {name.upper()} database ({path.name})")
            finally:
                c.execute("DETACH DATABASE old")
    finally:
        c.close()
    return log
