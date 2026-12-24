import os, sys, tempfile, pathlib, re
tmp = tempfile.mkdtemp(); os.environ["NKRC_DATA_DIR"] = tmp + "/data"; os.environ["NKRC_ES_DIR"] = tmp + "/es"
ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import fake_ollama
from nkrc import db
from nkrc.web.app import app
UP = pathlib.Path("/mnt/user-data/uploads")
db.init_db(); srv, url = fake_ollama.start()
cfg = db.get_setting("ollama"); cfg["url"] = url; cfg["type_es_tables"] = True; db.set_setting("ollama", cfg)
c = app.test_client()
assert c.get("/").status_code == 200 and b"Connected to" in c.get("/").data
for path in ("/records", "/publishers", "/settings", "/record/new"):
    assert c.get(path).status_code == 200, path

def upload(es, inv):
    import time as _tm
    r0 = c.post("/extract", data={"year": "2026", "es": (open(es, "rb"), "es.pdf"), "invoice": (open(inv, "rb"), "inv.pdf")},
                content_type="multipart/form-data")
    jid = re.search(r'extract/([0-9a-f]{12})/status', r0.data.decode()).group(1)
    for _ in range(120):
        st = c.get(f"/extract/{jid}/status").get_json()
        if st["state"] != "running":
            break
        _tm.sleep(0.5)
    assert st["state"] == "done", st
    return c.get(f"/extract/{jid}/result")
# --- BSB (INR payment) using fake BSB ES + real invoice
fake_ollama.STATE["es"] = fake_ollama.ES_BSB
r = upload(UP / "NKRC_ES-14-_CSIR_2026_A-3_ASTM_SEDL_Approved.pdf", UP / "ST13-01013.pdf")
assert r.status_code == 200; html = r.data.decode()
assert 'value="ST13-01013"' in html and 'value="129.17"' in html and "Review extracted data" in html, html[:500]
doc_ids = re.findall(r'name="doc_id" value="(\d+)"', html); assert len(doc_ids) == 2

def form_from(html_):
    vals = {}
    for m in re.finditer(r'<input[^>]*name="([^"]+)"[^>]*value="([^"]*)"', html_):
        vals.setdefault(m.group(1), m.group(2))
    for m in re.finditer(r'<input[^>]*value="([^"]*)"[^>]*name="([^"]+)"', html_):
        vals.setdefault(m.group(2), m.group(1))
    return vals
v = form_from(html); v.pop("_pub_select", None)
v["pub_id"] = "48"; v["action"] = "generate"
v["gst_treatment"] = "REIMBURSE"; v["payment_mode"] = "NEFT"
data = {k: x for k, x in v.items() if k not in ("line_part", "line_label", "line_period", "line_amount", "doc_id")}
data["doc_id"] = doc_ids
data.update(line_part=["CSIR"], line_label=["CSIR-NAL"], line_period=["28.11.2026 to 27.11.2027"], line_amount=["7627.60"])
r = c.post("/record/save", data=data, follow_redirects=True)
html = r.data.decode(); assert r.status_code == 200
print(re.findall(r'class="flash [^"]*">([^<]*)<', html))
assert "bsb_edge_bsi_custom_PR_csir.py" in html and "PDF" in html, html[-3000:]
rid = db.list_records()[0]["id"]
pdf = next((pathlib.Path(tmp) / "es" / "2026").glob("*.pdf")); print(pdf, pdf.stat().st_size)
import pymupdf; d = pymupdf.open(pdf); print("pages", len(d)); assert len(d) > 5          # PR pages + ES + invoice appended
txt = "".join(p.get_text() for p in d)
assert "10,34,519.95" in txt and "NKRC/08(48)/CSIR-LL/2026/PR" in txt and "ST13-01013" in txt
# duplicate save refused
r2 = c.post("/record/save", data={**data, "record_id": ""}, follow_redirects=True)
assert "already exists" in r2.data.decode()
# preview api
pv = c.post("/api/preview", data={"currency_type": "USD", "exchange_rate": "99", "gst_rate": "18", "gst_treatment": "RCM", "csir_amount": "191991.01"}).get_json()
assert pv["parts"][0]["total_inr"] == "2,24,28,389.79", pv
# edit page, records filter, hide / restore
assert c.get(f"/record/{rid}").status_code == 200 and b"Change history" in c.get(f"/record/{rid}").data
assert b"bsb" in c.get("/records?year=2026").data.lower()
c.post(f"/record/{rid}/delete"); assert db.list_records() == []; c.post(f"/record/{rid}/restore"); assert len(db.list_records()) == 1
# --- ES tables: extract -> editor on the form -> save -> OM prints them; re-read route
import json
from nkrc import config
from es_sample import ASTM_AI
fake_ollama.STATE["es"] = fake_ollama.ES_ASTM; fake_ollama.STATE["tables"] = ASTM_AI
r = upload(UP / "NKRC_ES-14-_CSIR_2026_A-3_ASTM_SEDL_Approved.pdf", UP / "ST13-01013.pdf")
html = r.data.decode(); assert r.status_code == 200
assert 'id="es_tables_json"' in html and "Main table (first table of the ES)" in html and "1,90,07,109.99" in html and "Payment Plan for CSIR Part" in html
assert "ES tables copied into the OM" in html and 'id="use_es_tables"' in html
v = form_from(html); v.pop("_pub_select", None); v["pub_id"] = "14"; v["action"] = "save"
v["invoice_number"] = "9861566"
doc_ids = re.findall(r'name="doc_id" value="(\d+)"', html)
from nkrc import es_tables as est
data = {k: x for k, x in v.items() if k not in ("line_part", "line_label", "line_period", "line_amount", "doc_id")}
data["doc_id"] = doc_ids; data["use_es_tables"] = "1"
data["es_tables_json"] = json.dumps(est.normalize(ASTM_AI))      # what form.js writes from the editor boxes
data.update(line_part=["CSIR", "DST", "DST"], line_label=["CSIR-19", "DST-2 #", "DST-1 #"], line_period=["", "", ""],
            line_amount=["191991.01", "20209.58", "10104.79"])
r = c.post("/record/save", data=data, follow_redirects=True); html = r.data.decode()
assert "Saved record" in html, re.findall(r'class="flash [^"]*">([^<]*)<', html)
rid2 = [x for x in db.list_records() if x["invoice_number"] == "9861566"][0]["id"]
assert db.get_record(rid2)[0]["es_tables"]["plans"][0]["rows"][1][0]["t"] == "1"
html = c.get(f"/record/{rid2}").data.decode()
assert "Main table (first table of the ES)" in html and "Re-read the tables from the stored ES" in html
# edit a cell through the form data and save again
tabs = est.normalize(ASTM_AI); tabs["main_note"] = "# edited note"
data["record_id"] = str(rid2); data["es_tables_json"] = json.dumps(tabs)
c.post("/record/save", data=data, follow_redirects=True)
assert db.get_record(rid2)[0]["es_tables"]["main_note"] == "# edited note"
# untick -> kept in the database but not printed
data.pop("use_es_tables"); c.post("/record/save", data=data, follow_redirects=True)
assert db.get_record(rid2)[0]["use_es_tables"] == 0 and db.get_record(rid2)[0]["es_tables"]["main_note"] == "# edited note"
fake_ollama.STATE["tables"] = ASTM_AI
r = c.post(f"/record/{rid2}/reread-tables", follow_redirects=True)
assert db.get_record(rid2)[0]["es_tables"]["main_note"].startswith("# DST Fund"), r.data.decode()[:300]
# --- document editor: reword a sentence, add a table column, regenerate
rec_, _l = db.get_record(rid2)
page = c.get(f"/record/{rid2}/editor"); assert page.status_code == 200 and b"note_agreement" in page.data and b"OFFICE MEMORANDUM" in page.data
tabs = rec_["es_tables"]; tabs["main"]["rows"][0].append({"t": "Remarks", "cs": 1, "rs": 1, "b": True})
for r_ in tabs["main"]["rows"][1:]: r_.append({"t": "ok-extra", "cs": 1, "rs": 1})
form = {"t__note_agreement": "Agreement is for period of: {agreement_period} (edited)", "t__most_urgent": "Most Urgent",
        "tables_json": json.dumps(tabs), "print_typed": "1", "action": "generate"}
r = c.post(f"/record/{rid2}/editor", data=form, follow_redirects=True)
assert r.status_code == 200 and "1 wording change" in r.data.decode(), r.data.decode()[:400]
ov = db.get_record(rid2)[0]["text_overrides"]; assert list(ov) == ["note_agreement"], ov
assert any("Remarks" in str(x) for x in db.get_record(rid2)[0]["es_tables"]["main"]["rows"][0])
gens_ = db.generated_for(rid2); assert gens_ and gens_[0]["pdf_path"], gens_
src_ = (config.BASE_DIR / gens_[0]["py_path"]).read_text(encoding="utf-8"); assert "(edited)" in src_
r = c.post(f"/record/{rid2}/editor", data={"t__note_agreement": "Subscription period: {agreement_period}", "action": "save"}, follow_redirects=True)
assert db.get_record(rid2)[0]["text_overrides"] == {}
print("web tests passed")
