import os, sys, tempfile, pathlib, shutil
tmp = tempfile.mkdtemp()
os.environ["NKRC_DATA_DIR"] = tmp + "/data"; os.environ["NKRC_ES_DIR"] = tmp + "/es"
ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from nkrc import db, generator
db.init_db()
rid = db.save_record(dict(year=2026, financial_year="2026-27", pub_id=14, series="CSIR", invoice_number="9861566",
    invoice_date="2026-06-30", subscription_period="01 Jan 2026 to 31 Dec 2026", currency_type="USD", exchange_rate=99,
    gst_rate=18, gst_treatment="RCM", payment_mode="WIRE", pr_date="2026-08-27", csir_lab_no="CSIR-19", csir_amount=191991.01,
    dst_lab_no="DST-2, DST-1", dst_amount=30314.37, publisher_name="M/s ASTM Standards + DL (SEDL)",
    bank_account_name="M/s ASTM International", bank_address="Truist Bank", bank_number="1390004241750", aba_number="031309123",
    sort_code_bic="BRBTUS33"),
    lines=[dict(part="CSIR", inst_label="CSIR-19", amount=191991.01), dict(part="DST", inst_label="DST-2 #", amount=20209.58),
           dict(part="DST", inst_label="DST-1 #", amount=10104.79)])
res = generator.generate(rid)
assert [r["part"] for r in res] == ["CSIR", "DST"], res
for r in res:
    assert r["error"] is None, r["error"]; assert r["pdf"].exists()
py = res[0]["py"]; print(py, py.stat().st_size)
assert py.name == "astm_sedl_PR_csir.py" and py.parent.name == "2026"
# hand edit, regenerate -> archived
py.write_text(py.read_text().replace("Placed below the file", "Placed below the FILE"))
res2 = generator.generate(rid, parts=["CSIR"])
assert "hand-edited" in res2[0]["note"], res2[0]["note"]
assert list((py.parent / "_history").glob("*.py"))
# second invoice, same publisher + year -> distinct file name
rid2 = db.save_record(dict(year=2026, pub_id=14, invoice_number="INV-2", currency_type="USD", exchange_rate=99, gst_rate=18,
    gst_treatment="RCM", payment_mode="WIRE", csir_amount=1000, publisher_name="M/s ASTM Standards + DL (SEDL)"))
r3 = generator.generate(rid2, parts=["CSIR"]); assert r3[0]["py"].name != py.name and r3[0]["error"] is None, r3
print("generator tests passed")
