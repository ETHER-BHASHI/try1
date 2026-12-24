import os, sys, tempfile, pathlib
tmp = tempfile.mkdtemp(); os.environ["NKRC_DATA_DIR"] = tmp + "/data"
ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import fake_ollama
from nkrc import db, extract
UP = pathlib.Path("/mnt/user-data/uploads")
import shutil
ES = pathlib.Path(tmp) / "ES.pdf"; shutil.copy(UP / "NKRC_ES-14-_CSIR_2026_A-3_ASTM_SEDL_Approved.pdf", ES)   # crops are written next to the ES
INV = UP / "ST13-01013.pdf"
db.init_db()
srv, url = fake_ollama.start()
cfg = db.get_setting("ollama"); cfg["url"] = url; db.set_setting("ollama", cfg)

# 1. ASTM ES (scanned -> vision model gets images); invoice absent
r = extract.extract_documents(ES, None)
rec = r["record"]; print({k: rec[k] for k in ("pub_id","year","series","currency_type","exchange_rate","gst_rate","csir_amount","dst_amount","dst_lab_no","subscription_period","es_date")})
assert rec["pub_id"] == 14 and rec["csir_amount"] == 191991.01 and abs(rec["dst_amount"] - 30314.37) < 1e-6
assert rec["dst_lab_no"] == "DST-2, DST-1" and rec["es_date"] == "2026-08-18" and rec["series"] == "CSIR"
call = fake_ollama.STATE["calls"][0]; assert call["model"] == "qwen2.5vl:7b" and call["has_images"], call
assert isinstance(call["format"], dict)           # structured-output schema was sent
f = extract.finalize_prefill(r)["record"]
assert f["bank_number"] == "1390004241750" and f["payment_mode"] == "WIRE" and f["gst_treatment"] == "RCM" and f["financial_year"].startswith("20")

# 2. BSB: real invoice text layer parsed by regex (AI returns nothing useful), ES from fake
fake_ollama.STATE["es"] = fake_ollama.ES_BSB; fake_ollama.STATE["inv"] = {}
r = extract.extract_documents(ES, INV)
rec = r["record"]; print({k: rec.get(k) for k in ("pub_id","series","invoice_number","invoice_date","currency_type","exchange_rate","gst_rate","csir_amount","subscription_period")})
assert rec["pub_id"] == 48 and rec["series"] == "CSIR-LL" and rec["invoice_number"] == "ST13-01013" and rec["invoice_date"] == "2026-07-07"
assert rec["exchange_rate"] == 129.17 and rec["gst_rate"] == 5 and rec["csir_amount"] == 7627.6
f = extract.finalize_prefill(r)["record"]; assert f["payment_mode"] == "NEFT" and f["gst_treatment"] == "REIMBURSE"
print("warnings:", r["warnings"])

# 3. Ollama down -> graceful, invoice still read by regex
cfg["url"] = "http://127.0.0.1:9"; db.set_setting("ollama", cfg)
r = extract.extract_documents(None, INV)
assert r["record"]["invoice_number"] == "ST13-01013" , r["warnings"]
print("extract tests passed")
