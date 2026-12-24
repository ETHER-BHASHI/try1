"""Old separate ES / PR databases are merged into the one shared database - once, copy-only."""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if os.environ.get("NKRC_UNIFY_TEST_COPY") != "1":
    tmp = Path(tempfile.mkdtemp(prefix="nkrc_unify_test_"))
    dst = tmp / "suite"
    shutil.copytree(HERE, dst, ignore=shutil.ignore_patterns("data", "uploads", "outputs", "es", "hub_data", "__pycache__", "*.db"))
    sys.exit(subprocess.call([sys.executable, str(dst / "tests" / "test_unify.py")], env=dict(os.environ, NKRC_UNIFY_TEST_COPY="1"), cwd=dst))

ROOT = HERE


def run(code, **env):
    e = {k: v for k, v in os.environ.items() if k not in ("NKRC_DB", "NKRC_SUITE_DB")}
    e.update(env)
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=e, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-800:] + r.stderr[-1500:]
    return r.stdout


# ---- 1. make OLD standalone databases exactly the way the two separate tools did
run('''
import sys; sys.path.insert(0, "nkrc_es_system")
from werkzeug.test import Client
import app as es
c = Client(es.app)
r = c.post("/upload", data={"publisher_name": "M/s ASTM Standards + DL (SEDL)"})
cid = int(r.headers["Location"].rstrip("/").split("/")[-1])
r = c.post(f"/generate/{cid}", data={"year": "2026", "vendor_name": "ASTM", "publisher_name": "M/s ASTM Standards + DL (SEDL)",
   "invoice_no": "OLD-ES-1", "invoice_date": "30.06.2026", "currency": "USD", "gst_percent": "18", "exchange_rate": "99",
   "es_date": "18.08.2026", "amount_CSIR": "1000", "no_of_instt_CSIR": "19", "budget_head_CSIR": "P-1", "fund_available_CSIR": "on",
   "gst_mode": "reverse_charge", "subscription_period": "2026"})
assert r.status_code == 302, r.status_code
''')
run('''
import sys; sys.path.insert(0, "nkrc_pr")
from nkrc import db
db.init_db()
db.save_record(dict(year=2026, pub_id=14, invoice_number="OLD-PR-1", invoice_date="2026-06-30", currency_type="USD",
                    exchange_rate="99", csir_amount="500", publisher_name="M/s ASTM Standards + DL (SEDL)", gst_rate="18",
                    gst_treatment="RCM", es_number="NKRC/08(9)/CSIR/2026/ES"), lines=[dict(part="CSIR", inst_label="CSIR-19", amount="500")])
''')
old_es, old_pr = ROOT / "nkrc_es_system/data/nkrc_es.db", ROOT / "nkrc_pr/data/nkrc_pr.db"
assert old_es.exists() and old_pr.exists()
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
before = (sha(old_es), sha(old_pr))

CHECK = '''
import sys, sqlite3
sys.path.insert(0, ".")
from hub.wire import make_wsgi
from hub import model, DB_PATH
make_wsgi()
d = model.build()
c = sqlite3.connect(DB_PATH)
n = lambda t: c.execute(f"select count(*) from {t}").fetchone()[0]
print("cases", n("cases"), "prs", n("payment_requests"), "pubs", n("publishers"), "rows", len(d["rows"]), "done", d["counts"]["es_done"], "draft", d["counts"]["pr_draft"])
'''
# ---- 2. first start of the suite: both old databases are merged
out = run(CHECK)
assert "merged" in out and "cases 1 prs 1" in out and "rows 2" in out, out
assert "pubs 2" in out, out                        # the PR publisher list came across (not duplicated, not lost)
# ---- 3. second start: nothing is merged twice
out2 = run(CHECK)
assert "merged" not in out2 and "cases 1 prs 1" in out2 and "rows 2" in out2, out2
# ---- 4. the old files were only read
assert (sha(old_es), sha(old_pr)) == before
print("old PR database was used as the starting copy; old ES database merged; second start changed nothing")

# ---- 5. other order: the shared database already exists (empty), the old PR database turns up afterwards
shutil.rmtree(ROOT / "data")
shutil.move(str(old_pr), str(old_pr) + ".keep")
run(CHECK)                                          # creates the shared DB (ES legacy merged, PR seeded with defaults)
shutil.move(str(old_pr) + ".keep", str(old_pr))
out3 = run(CHECK)
assert "merged" in out3 and "prs 1" in out3 and "cases 1" in out3, out3
print("late-arriving old PR database merged into an existing shared database")
print("unify tests passed")
