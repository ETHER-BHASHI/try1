import os, sys, tempfile, pathlib
tmp = tempfile.mkdtemp()
os.environ["NKRC_DATA_DIR"] = tmp
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from nkrc import db

def run():
    db.init_db()
    assert {p["pub_id"] for p in db.list_publishers()} == {14, 48}
    assert db.find_publisher("ASTM International")["pub_id"] == 14
    assert db.find_publisher("BSB Edge Private Limited")["pub_id"] == 48
    assert db.find_publisher(pub_id=14)["name"].startswith("M/s ASTM")
    assert db.find_publisher("Some Other Publisher") is None
    rid = db.save_record(dict(year=2026, pub_id=14, invoice_number="9861566", invoice_date="2026-06-30",
                              currency_type="USD", exchange_rate="99", csir_amount="1,91,991.01",
                              publisher_name="M/s ASTM Standards + DL (SEDL)", overrides={"total_inr": ""}),
                         lines=[dict(part="CSIR", inst_label="CSIR-19", period="01.01.2026 to 31.12.2026", amount="191991.01"),
                                dict(part="DST", inst_label="DST-2 #", amount="20209.58")])
    rec, lines = db.get_record(rid)
    assert rec["csir_amount"] == 191991.01 and len(lines) == 2 and rec["overrides"] == {}
    # duplicate (same year/pub/invoice) must be rejected
    try:
        db.save_record(dict(year=2026, pub_id=14, invoice_number="9861566")); raise SystemExit("dup allowed!")
    except Exception as e:
        assert "UNIQUE" in str(e)
    db.save_record({**rec, "exchange_rate": "99.5"}, lines=lines[:1], record_id=rid)
    log = db.audit_for("payment_requests", rid)
    assert any(a["field"] == "exchange_rate" and a["old_value"] == "99" for a in log), log
    assert any(a["field"] == "es_lines" for a in log)
    db.set_deleted(rid, True); assert db.list_records() == []
    db.set_deleted(rid, False); assert len(db.list_records(year=2026)) == 1
    # year 2027 coexists
    rid2 = db.save_record(dict(year=2027, pub_id=14, invoice_number="9861566"))
    assert len(db.list_records()) == 2 and len(db.list_records(year=2027)) == 1
    assert 2027 in db.years_available() and 2026 in db.years_available()
    assert list((pathlib.Path(tmp)/"backups").glob("*.db"))
    print("db tests passed; tmp =", tmp)
run()
