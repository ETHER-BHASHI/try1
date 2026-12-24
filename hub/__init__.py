"""NKRC hub: one start window + dashboard linking the Expenditure Sanction (ES) app and the Payment Release (PR) app.

The two apps keep their own code and databases; the hub only reads them, keeps a small table of ES <-> PR links of
its own (hub_data/nkrc_hub.db) and creates a PR draft from an ES on request.
"""
import os
import sys
from pathlib import Path

SUITE_DIR = Path(__file__).resolve().parent.parent
ES_DIR = SUITE_DIR / "nkrc_es_system"
PR_DIR = SUITE_DIR / "nkrc_pr"
HUB_DATA = SUITE_DIR / "hub_data"                      # (only holds the old separate hub database, if any)
DATA_DIR = SUITE_DIR / "data"
DB_PATH = Path(os.environ.get("NKRC_SUITE_DB", DATA_DIR / "nkrc.db"))
# ONE database file for the ES tool, the PR tool and the hub.  Must be set before either tool is imported.
os.environ["NKRC_DB"] = str(DB_PATH)

for _p in (str(PR_DIR), str(ES_DIR), str(SUITE_DIR)):      # the three code folders, importable side by side
    if _p not in sys.path:
        sys.path.insert(0, _p)
