"""End-to-end test of the combined workbench: ES -> dashboard -> PR (made from the ES) -> links.
Runs in a throw-away copy of the suite so no real data is touched."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if os.environ.get("NKRC_HUB_TEST_COPY") != "1":
    tmp = Path(tempfile.mkdtemp(prefix="nkrc_hub_test_"))
    dst = tmp / "suite"
    shutil.copytree(HERE, dst, ignore=shutil.ignore_patterns("data", "uploads", "outputs", "es", "hub_data", "__pycache__", "*.db"))
    env = dict(os.environ, NKRC_HUB_TEST_COPY="1")
    sys.exit(subprocess.call([sys.executable, str(dst / "tests" / "test_hub.py")], env=env, cwd=dst))

sys.path.insert(0, str(HERE))
from werkzeug.test import Client                                  # noqa: E402
from hub.wire import make_wsgi                                    # noqa: E402
from hub import links, model                                      # noqa: E402

wsgi, hub_app, es_app, pr_app = make_wsgi()
c = Client(wsgi)
from nkrc import db as pr_db                                      # noqa: E402

pub = pr_db.list_publishers()[0]
print("publisher used:", pub["name"])


def text(r):
    return r.get_data(as_text=True)


def make_es(invoice, serial_hint=""):
    r = c.post("/es/upload", data={"publisher_name": pub["name"], "vendor_name": pub["name"]})
    assert r.status_code == 302, r.status_code
    case_id = int(r.headers["Location"].rstrip("/").split("/")[-1])
    r = c.post(f"/es/generate/{case_id}", data={
        "year": "2026", "financial_year": "2026-27", "vendor_name": pub["name"], "publisher_name": pub["name"],
        "invoice_no": invoice, "invoice_date": "30.06.2026", "subscription_period": "01.01.2026 to 31.12.2026",
        "currency": "USD", "gst_percent": "18", "exchange_rate": "99", "es_date": "18.08.2026",
        "amount_CSIR": "191991.01", "no_of_instt_CSIR": "19", "budget_head_CSIR": "P-07108", "fund_available_CSIR": "on",
        "amount_DST": "30314.37", "no_of_instt_DST": "3", "budget_head_DST": "P-90807",
        "gst_mode": "reverse_charge"})
    assert r.status_code == 302 and "/result/" in r.headers["Location"], (r.status_code, r.headers.get("Location"), text(r)[:300])
    return case_id


# 1. an unfinished ES shows up as 'ES in progress'
r = c.post("/es/upload", data={"publisher_name": pub["name"]})
draft_id = int(r.headers["Location"].rstrip("/").split("/")[-1])
d = model.build()
assert d["counts"]["es_draft"] == 1, d["counts"]
html = text(c.get("/"))
assert "What do you want to do?" in html and "ES in progress" in html and "Create PR from an ES" in html

# 2. a finished ES -> 'ES done - PR pending' and it is offered on the PR start page
es1 = make_es("INV-A-1")
d = model.build()
row = next(r for r in d["rows"] if r["es"] and r["es"]["id"] == es1)
assert row["stage"] == "es_done" and row["amounts"]["CSIR"] == 191991.01 and "DST" in row["es"]["frozen"], row["stage"]
assert "NKRC/08(" in row["es"]["es_number"]
assert "Create PR" in text(c.get("/hub/pr-start")) and f"/hub/es/{es1}/create-pr" in text(c.get("/hub/pr-start"))
assert "Create the Payment Release from it" in text(c.get(f"/es/result/{es1}")), "ES page banner missing"
assert f"Home" in text(c.get(f"/es/result/{es1}"))
# ES document editor: edit a cell, insert a row and a column, restore
import json as _j
pg = c.get(f"/es/edit/{es1}"); assert pg.status_code == 200 and "Edit the document" in text(pg)
from openpyxl import load_workbook as _lw
_p = [x for x in __import__("glob").glob("**/ES_*_%d.xlsx" % es1, recursive=True)][0]
_wb = _lw(_p); _ws = _wb.worksheets[0]; _t = _wb.worksheets[0].title; _r0, _c0 = _ws.max_row, _ws.max_column
_cell = next((cc for row in _ws.iter_rows() for cc in row if isinstance(cc.value, str) and cc.value and not cc.value.startswith("=")), None)
assert _cell is not None
r = c.post(f"/es/edit/{es1}/apply", json={"sheet": _t, "values": {f"{_cell.row},{_cell.column}": "EDITED TEXT"}}); assert r.get_json().get("ok"), r.data
r = c.post(f"/es/edit/{es1}/apply", json={"sheet": _t, "op": "insert_row", "index": 2}); assert r.get_json().get("ok"), r.data
r = c.post(f"/es/edit/{es1}/apply", json={"sheet": _t, "op": "insert_col", "index": 2}); assert r.get_json().get("ok"), r.data
_ws2 = _lw(_p).worksheets[0]; assert _ws2.max_row == _r0 + 1 and _ws2.max_column == _c0 + 1, (_ws2.max_row, _r0, _ws2.max_column, _c0)
assert any(cc.value == "EDITED TEXT" for row in _ws2.iter_rows() for cc in row)
assert "EDITED TEXT" in text(c.get(f"/es/edit/{es1}"))
c.post(f"/es/edit/{es1}/apply", json={"restore": True}); _ws3 = _lw(_p).worksheets[0]; assert _ws3.max_row == _r0
print("ES editor: cell edit, insert row/col, restore ok")

# 3. create the PR from the ES - everything is carried over
page = text(c.get(f"/hub/es/{es1}/create-pr"))
assert pub["name"] in page and "INV-A-1" in page
scan = next((p for p in (Path("/mnt/user-data/uploads/NKRC_ES-14-_CSIR_2026_A-3_ASTM_SEDL_Approved.pdf"),
                         Path(os.environ.get("NKRC_TEST_ES_SCAN", "/nonexistent"))) if p.exists()), None)
print("scanned ES for the table copy:", scan or "none found (that part is skipped)")
data = {}
if scan:
    data["es_scan"] = (open(scan, "rb"), scan.name)
r = c.post(f"/hub/es/{es1}/create-pr", data=data, content_type="multipart/form-data")
assert r.status_code == 302 and r.headers["Location"].startswith("/pr/record/"), (r.status_code, r.headers.get("Location"), text(r)[:300])
rid = int(r.headers["Location"].rsplit("/", 1)[1])
rec, lines = pr_db.get_record(rid)
assert rec["invoice_number"] == "INV-A-1" and rec["csir_amount"] == 191991.01 and rec["dst_amount"] == 30314.37
assert rec["gst_treatment"] == "RCM" and rec["currency_type"] == "USD" and rec["exchange_rate"] == 99.0
assert rec["es_number"] == row["es"]["es_number"] and rec["es_date"] == "2026-08-18" and rec["invoice_date"] == "2026-06-30"
assert rec["csir_lab_no"] == "CSIR-19" and rec["dst_lab_no"] == "DST-3"
assert [l["inst_label"] for l in lines] == ["CSIR-19", "DST-3 #"], lines
assert "DST funds were pending" in (rec["notes"] or "")
assert rec["bank_number"] == pub.get("bank_number")
# the ES was made here, so the OM gets the ES tool's own tables as REAL tables (not a picture of a scan)
tabs = rec["es_tables"]
assert tabs and tabs["mode"] == "text" and (bool(scan) == bool(tabs["main"].get("image"))), tabs
hdr = [c["t"] for c in tabs["main"]["rows"][0]]
assert hdr == ["S No.", "Name of the Publisher(s)", "Invoice No. & Date", "Subscription Period", "No. of Instt.",
               "Amount USD (without GST)", "Budget Head"], hdr
r1, r2, rt = tabs["main"]["rows"][1:4]
assert r1[0]["rs"] == 2 and r1[2]["t"] == "INV-A-1\n30.06.2026" and r1[5]["t"] == "191,991.01"
assert r2[1]["t"] == "30,314.37" and r2[2]["t"] == "P-90807" and r2[0]["t"].startswith("DST- 3"), r2
assert rt[0]["t"] == "TOTAL" and rt[5]["t"] == "222,305.38", rt
assert tabs["main_note"].startswith("# "), tabs["main_note"]
plan = tabs["plans"][0]
assert plan["part"] == "CSIR" and plan["title"] == "Payment Plan for CSIR Part"
pr_rows = [[c["t"] for c in r] for r in plan["rows"]]
assert pr_rows[0][4] == "Amount (\u20b9) @ Rs. 99/- per USD", pr_rows[0]
assert pr_rows[1][3] == "191,991.01" and pr_rows[1][4] == "19,007,109.99" and pr_rows[1][5] == pub["name"], pr_rows[1]
assert pr_rows[2][:4] == ["*GST @ 18%", "34,558.38", "3,421,279.80", "Indian Tax Authority"], pr_rows[2]
assert pr_rows[3][3] == "226,549.39" and pr_rows[3][4] == "22,428,389.79", pr_rows[3]
assert "Reverse Charge" in plan["note"]
print("OM tables: native (real) tables built from the ES data")
page = text(c.get(f"/pr/record/{rid}"))
if scan:
    # the scan was attached in the create step: real tables stay the default, and the PICTURES are there to choose
    assert tabs["mode"] == "text" and tabs["main"].get("image") and tabs["plans"][0].get("image"), tabs
    assert 'value="picture"  disabled' not in page and 'name="es_mode" value="picture"' in page
    import re as _r
    assert not _r.search(r'value="picture"[^>]*disabled', page), "picture option must be selectable once a scan is attached"
    print("picture option available:", tabs["main"]["image"])
assert "Linked Expenditure Sanction" in page and 'NKRC_BASE="/pr"' in page and "Home" in page
d = model.build()
row = next(r for r in d["rows"] if r["es"] and r["es"]["id"] == es1)
assert row["stage"] == "pr_done" and row["prs"][0]["files"] and row["prs"][0]["id"] == rid and not row["warn"], (row["stage"], row["warn"])
assert links.all_links()[0]["source"] == "created"
assert "Open PR #" in text(c.get(f"/es/result/{es1}"))

# 4. generate the PR in the combined app (the real PR engine) and see it on the dashboard
r = c.post(f"/hub/pr/{rid}/generate"); assert r.status_code == 302
r = c.post(f"/pr/record/{rid}/generate")
assert r.status_code in (302, 307), r.status_code
rec, _ = pr_db.get_record(rid)
d = model.build()
row = next(r for r in d["rows"] if r["es"] and r["es"]["id"] == es1)
print("after generate: PR status =", rec["status"], "| stage =", row["stage"], "| files =", row["prs"][0]["files"])
assert row["stage"] in ("pr_draft", "pr_done")
if row["prs"][0]["files"]:
    gid = row["prs"][0]["files"][0]["gid"]
    rr = c.get(f"/pr/file/{gid}/pdf")
    assert rr.status_code == 200 and rr.data[:4] == b"%PDF", rr.status_code
    import pymupdf
    pdf = pymupdf.open(stream=rr.data, filetype="pdf")
    alltext = "\n".join(pg.get_text() for pg in pdf)
    for needle in ("Name of the Publisher(s)", "Payment Plan for CSIR Part", "19,007,109.99", "34,558.38", "TOTAL"):
        assert needle in alltext, needle                      # real text in the PDF = a real table, not a picture
from nkrc import compute                                          # noqa: E402
exp = sum(float(compute.derive(rec, part)["total_inr_rounded"]) for part in ("CSIR", "DST"))
m = d["money"]
assert abs(m["spent"] - exp) < 0.01 and m["pending"] == 0 and m["sanctioned"] == 0, (m, exp)
assert m["by_part"]["CSIR"]["spent"] > m["by_part"]["DST"]["spent"] > 0
assert d["years"]["2026"]["spent"] == m["spent"]
html = text(c.get("/"))
from hub.app import inr                                           # noqa: E402
assert "Total amount spent" in html and inr(exp) in html, inr(exp)
print("total spent shown on the dashboard:", inr(exp))
assert "compare" in html and "differs" not in text(c.get(f"/hub/compare/{es1}/{rid}"))

# 4b. an OLD script (written before the wording change) prints the new first-page wording when it is run again
import re as _re                                                    # noqa: E402
script = HERE / "nkrc_pr" / "es" / "2026" / "astm_sedl_PR_csir.py"
src = script.read_text(encoding="utf-8")
assert "Subscription period: {agreement_period}" in src
old_script = script.with_name("old_wording_test.py")
old_script.write_text(src.replace("Subscription period: {agreement_period}", "Agreement is for the period of {agreement_period}")
                      .replace("astm_sedl_PR_csir.pdf", "old_wording_test.pdf"), encoding="utf-8")
env = dict(os.environ, PYTHONPATH=str(HERE / "nkrc_pr"))
rr = subprocess.run([sys.executable, str(old_script)], cwd=old_script.parent, env=env, capture_output=True, text=True)
assert rr.returncode == 0, rr.stdout[-500:] + rr.stderr[-1500:]
import pymupdf as _fz                                               # noqa: E402
first = _fz.open(old_script.with_name("old_wording_test.pdf"))[0].get_text()
assert "Subscription period: " in first and "Agreement is for" not in first, first[-600:]
print("old script prints the new wording: ok")

# 5. a mismatch is flagged
rec["csir_amount"] = 100.0
pr_db.save_record(rec, lines, record_id=rid)
d = model.build()
row = next(r for r in d["rows"] if r["es"] and r["es"]["id"] == es1)
assert any("CSIR amount" in w for w in row["warn"]), row["warn"]
assert "differs" in text(c.get(f"/hub/compare/{es1}/{rid}"))

# 6. unlink / link by hand
c.post("/hub/unlink", data={"pr_id": str(rid)})
d = model.build()
assert any(r["es"] is None and r["prs"][0]["id"] == rid for r in d["rows"]), "unlinked PR should stand alone (and stay unlinked)"
c.post("/hub/link", data={"pr_id": str(rid), "es_id": str(es1)})
assert any(l["pr_id"] == rid and l["source"] == "manual" for l in links.all_links())

# 7. a PR made elsewhere that names its ES is linked automatically
es2 = make_es("INV-B-2")
d = model.build()
est = next(r for r in d["rows"] if r["es"] and r["es"]["id"] == es2)["inr"]
assert est["sanctioned"] > 0 and est["spent"] == 0, est         # finished ES without a PR: estimated, not 'spent'
e2 = next(e for e in model.load_es() if e["id"] == es2)
serial = model.es_key(e2["es_number"])[0]
rec2 = dict(rec, invoice_number="DIFFERENT", es_number=f"NKRC/08({serial})/CSIR/2026/ES", csir_amount=191991.01)
rid2 = pr_db.save_record(rec2, lines)
d = model.build()
assert any(l["pr_id"] == rid2 and l["es_case_id"] == es2 and l["source"] == "auto" for l in links.all_links()), links.all_links()

# 8. standalone apps still answer on their own paths
for u in ("/es/", "/es/new", "/pr/", "/pr/records", "/pr/publishers", "/pr/settings", "/hub/pr-start"):
    assert c.get(u).status_code == 200, u
# 9. ONE database file; the old separate files are not created; the theme is served by all three apps
import sqlite3                                                    # noqa: E402
from hub import DB_PATH                                           # noqa: E402
assert DB_PATH.exists()
tables = {r[0] for r in sqlite3.connect(DB_PATH).execute("select name from sqlite_master where type='table'")}
assert {"cases", "payment_requests", "publishers", "links"} <= tables, tables
assert not (HERE / "nkrc_pr" / "data" / "nkrc_pr.db").exists() and not (HERE / "nkrc_es_system" / "data" / "nkrc_es.db").exists()
for u in ("/hub-static/nkrc-dark.css", "/es/static/nkrc-dark.css", "/pr/static/nkrc-dark.css"):
    r = c.get(u)
    assert r.status_code == 200 and b"--bg:#12161c" in r.data, u
for u in ("/", "/es/", "/pr/records"):
    assert "nkrc-dark.css" in text(c.get(u)), u
print("hub tests passed")
