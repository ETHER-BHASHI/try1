"""ES tables copied verbatim into the OM: text-layer reader, AI path (fake Ollama), DB round trip + migration, PDF output."""
import os, sys, tempfile, pathlib, sqlite3, re
tmp = tempfile.mkdtemp(); os.environ["NKRC_DATA_DIR"] = tmp + "/data"; os.environ["NKRC_ES_DIR"] = tmp + "/es"
ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import fake_ollama
from es_sample import ASTM_AI
from nkrc import config, db, es_tables as est, extract, generator

# ---- 1. migration: a database created before this feature keeps its data and gains the new columns
config.DATA_DIR.mkdir(parents=True, exist_ok=True)
conn = sqlite3.connect(config.DB_PATH)
conn.executescript(db.MIGRATIONS[0]); conn.execute("PRAGMA user_version = 1")
conn.execute("INSERT INTO publishers(pub_id,name,created_at,updated_at) VALUES(14,'ASTM','x','x')")
conn.execute("INSERT INTO payment_requests(year,pub_id,invoice_number,created_at,updated_at) VALUES(2025,14,'OLD-1','x','x')")
conn.commit(); conn.close()
db.init_db()
rec, _ = db.get_record(1)
assert rec["invoice_number"] == "OLD-1" and rec["es_tables"] is None and rec["use_es_tables"] == 1
assert list(config.BACKUP_DIR.glob("*before_migration*")), "no backup before migration"

# ---- 2. normalise / layout / checks
tabs = est.normalize(ASTM_AI)
n, m, placed = est.layout(tabs["main"]["rows"]); assert (n, m) == (5, 7), (n, m)
assert est.plan_for_part(tabs, "CSIR")["part"] == "CSIR" and est.plan_for_part(tabs, "DST") is None
lines = [{"amount": 191991.01}, {"amount": 20209.58}, {"amount": 10104.79}]
assert est.check(tabs, lines, {"CSIR": 1}) == []
bad = est.normalize({**ASTM_AI, "main_table": {"rows": [[{"text": "TOTAL"}, {"text": "9,99.00"}]]}})
assert any("TOTAL" in w for w in est.check(bad, lines))
assert est.normalize({}) is None and est.normalize({"main_table": {"rows": []}, "plans": []}) is None

# ---- 3. text-layer ES (no AI): build one with real tables and read it back
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors
pdf = pathlib.Path(tmp) / "es_text.pdf"; ss = getSampleStyleSheet()["Normal"]
t1 = Table([["S No.", "Name", "Instt.", "Amount USD"], ["1", "M/S X", "CSIR-19", "1,91,991.01"], ["", "", "DST-2 #", "20,209.58"],
            ["TOTAL", "", "", "2,12,200.59"]], colWidths=[50, 120, 80, 100])
t1.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .7, colors.black), ("SPAN", (0, 1), (0, 2)), ("SPAN", (1, 1), (1, 2)), ("SPAN", (0, 3), (2, 3))]))
t2 = Table([["S No.", "Main", "Amount USD"], ["1", "Main", "1,91,991.01"], ["TOTAL", "", "2,26,549.39"]], colWidths=[50, 120, 100])
t2.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .7, colors.black), ("SPAN", (0, 2), (1, 2))]))
SimpleDocTemplate(str(pdf), pagesize=A4).build([Paragraph("Below placed invoice of 2026", ss), Spacer(1, 6), t1, Spacer(1, 6),
    Paragraph("# DST Fund yet to be received.", ss), Spacer(1, 14), Paragraph("Payment Plan for CSIR Part", ss), Spacer(1, 4), t2,
    Paragraph("* GST to be paid directly to the Indian Tax Authority.", ss)])
got = est.from_text_layer(pdf)
assert got and got["main"]["rows"][0][0]["t"] == "S No.", got
nn, mm, pl = est.layout(got["main"]["rows"]); assert (nn, mm) == (4, 4)
assert any(rs == 2 and cs == 1 and c["t"] == "1" for _, _, rs, cs, c in pl), "merged cell lost"
assert any(cs == 3 and c["t"] == "TOTAL" for _, _, rs, cs, c in pl), "merged TOTAL lost"
assert "DST Fund" in got["main_note"], got["main_note"]
assert got["plans"][0]["part"] == "CSIR" and got["plans"][0]["title"] == "Payment Plan for CSIR Part"
assert got["plans"][0]["note"].startswith("* GST"), got["plans"][0]["note"]

# ---- 4. scanned ES: picture copy (no AI) + typed copy (fake Ollama).  Work on a copy so nothing is written to the uploads.
import shutil
srv, url = fake_ollama.start()
db_cfg = db.get_setting("ollama"); db_cfg["url"] = url; db_cfg["type_es_tables"] = True; db.set_setting("ollama", db_cfg)
fake_ollama.STATE["tables"] = ASTM_AI
UP = pathlib.Path("/mnt/user-data/uploads")
src_dir = pathlib.Path(tmp) / "es" / "2026" / "_source"; src_dir.mkdir(parents=True, exist_ok=True)
es_scan = src_dir / "ES_ASTM.pdf"; shutil.copy(UP / "NKRC_ES-14-_CSIR_2026_A-3_ASTM_SEDL_Approved.pdf", es_scan)
res = extract.extract_documents(es_scan, None)
tt = res["record"]["es_tables"]
assert tt["mode"] == "picture" and tt["main"]["image"] and len(tt["plans"]) == 1 and tt["plans"][0]["image"], tt
assert est.abs_path(tt["main"]["image"]).exists() and est.abs_path(tt["plans"][0]["image"]).exists()
assert tt["plans"][0]["title"] == "Payment Plan for CSIR Part" and tt["main"]["rows"], "typed copy missing"
assert res["models"]["ES tables"].startswith("picture copy") and "typed by AI" in res["models"]["ES tables"]
from PIL import Image as _I
w_, h_ = _I.open(est.abs_path(tt["main"]["image"])).size; assert w_ > 800 and 250 < h_ < 700, (w_, h_)
# AI unusable -> picture copy still there, only the typed version is missing
fake_ollama.STATE["tables"] = {"main_table": {"rows": []}, "plans": []}
res2 = extract.extract_documents(es_scan, None)
t2 = res2["record"]["es_tables"]; assert t2["mode"] == "picture" and not t2["main"]["rows"] and t2["plans"][0]["image"]
assert any("copied as pictures" in w for w in res2["warnings"])
# a PDF with no ruled tables and no AI -> nothing, with a clear warning
blank = pathlib.Path(tmp) / "blank.pdf"
import pymupdf as _fz; _d = _fz.open(); _d.new_page(); _d.save(blank)
res3 = extract.extract_documents(blank, None)
assert res3["record"]["es_tables"] is None and any("computed tables" in w for w in res3["warnings"]), res3["warnings"]

# ---- 5. DB round trip + generator + PDF text
common = dict(year=2026, financial_year="2026-27", pub_id=14, series="CSIR", invoice_number="9861566", invoice_date="2026-06-30",
              subscription_period="01 Jan 2026 to 31 Dec 2026", currency_type="USD", exchange_rate=99, gst_rate=18, gst_treatment="RCM",
              payment_mode="WIRE", pr_date="2026-08-27", csir_lab_no="CSIR-19", csir_amount=191991.01, dst_lab_no="DST-2, DST-1",
              dst_amount=30314.37, publisher_name="M/s ASTM Standards + DL (SEDL)", bank_account_name="M/s ASTM International",
              bank_address="Truist Bank", bank_number="1390004241750", aba_number="031309123", sort_code_bic="BRBTUS33")
lines_db = [dict(part="CSIR", inst_label="CSIR-19", amount=191991.01), dict(part="DST", inst_label="DST-2 #", amount=20209.58),
            dict(part="DST", inst_label="DST-1 #", amount=10104.79)]
rid = db.save_record({**common, "es_tables": {**tabs, "mode": "text"}}, lines_db)
rec, _ = db.get_record(rid); assert rec["es_tables"] == est.normalize({**tabs, "mode": "text"})
db.save_record({**common, "pr_date": "2026-08-28"}, lines_db, record_id=rid)            # caller unaware of tables: kept
assert db.get_record(rid)[0]["es_tables"] == est.normalize({**tabs, "mode": "text"})
import pymupdf
def om_text(r):
    return pymupdf.open(r["pdf"])[1].get_text()
res = generator.generate(rid, attach=False)
csir, dst = res
assert csir["error"] is None and dst["error"] is None, (csir["error"], dst["error"])
t = om_text(csir)
for needle in ("Payment Plan for CSIR Part", "# DST Fund (P-90807)", "1,90,07,109.99", "*GST @ 18%", "34,21,279.80", "2,22,305.38",
               "* GST to be paid directly to the Indian Tax Authority under the 'Reverse Charge Mechanism'."):
    assert needle in t, needle
src = csir["py"].read_text(encoding="utf-8"); assert "'es_tables':" in src and "*GST @ 18%" in src       # plain text, editable
td = om_text(dst); assert "# DST Fund (P-90807)" in td and "Payment Plan for DST Part" in td         # DST: ES main table + computed plan
# hand edit of a cell in the script is honoured
csir["py"].write_text(src.replace("1,90,07,109.99", "1,90,07,110.00"), encoding="utf-8")
import subprocess; subprocess.run([sys.executable, str(csir["py"])], check=True, capture_output=True)
assert "1,90,07,110.00" in pymupdf.open(csir["pdf"])[1].get_text()
# switch off -> computed tables again
db.save_record({**common, "es_tables": {**tabs, "mode": "text"}, "use_es_tables": 0}, lines_db, record_id=rid)
r3 = generator.generate(rid, parts=["CSIR"], attach=False)[0]; assert "Payment Plan for CSIR Part" in om_text(r3) and "# DST Fund" in om_text(r3)
d = generator.build_part_data(db.get_record(rid)[0], lines_db, "CSIR"); assert d["es_tables"] is None
# ---- 6. picture mode prints the cropped pictures (images, not text) and keeps the rest of the OM
db.save_record({**common, "es_tables": tt, "use_es_tables": 1}, lines_db, record_id=rid)
rp = generator.generate(rid, parts=["CSIR"], attach=False)[0]; assert rp["error"] is None, rp["error"]
page = pymupdf.open(rp["pdf"])[1]
assert len(page.get_images()) >= 3, len(page.get_images())              # letterhead + main picture + plan picture
assert "Payment Plan for CSIR Part" not in page.get_text() and "1,90,07,109.99" not in page.get_text()   # it is a picture
assert "Wire Transfer" in page.get_text() and "Account Name" in page.get_text()                          # bank block still typed
# DST part: main picture, no DST plan picture in the ES -> computed plan table (typed)
rd = generator.generate(rid, parts=["DST"], attach=False)[0]; pd = pymupdf.open(rd["pdf"])[1]
assert "Payment Plan for DST Part" in pd.get_text() and len(pd.get_images()) >= 2
# the picture file is referenced from the plain-text script (editable) and a missing file falls back gracefully
src = rp["py"].read_text(encoding="utf-8"); assert "'mode': 'picture'" in src and "_tbl_p1_main.png" in src
est.abs_path(tt["main"]["image"]).rename(str(est.abs_path(tt["main"]["image"])) + ".bak")
subprocess.run([sys.executable, str(rp["py"])], check=True, capture_output=True)       # main picture gone -> typed main table
assert "2,22,305.38" in pymupdf.open(rp["pdf"])[1].get_text()
print("es_tables tests passed")
