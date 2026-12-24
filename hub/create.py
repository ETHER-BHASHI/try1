"""Make a Payment Release draft from a finished Expenditure Sanction."""
from __future__ import annotations

from datetime import datetime

from . import links as hublinks
from .model import PARTS, dmy, iso_date, to_float

GST_MAP = {"reimbursement": "REIMBURSE", "reverse_charge": "RCM", "none": None}


def find_publisher(es: dict):
    from nkrc import db as pr_db
    for name in (es["publisher"], es["vendor"]):
        if name:
            p = pr_db.find_publisher(name=name)
            if p:
                return p
    return None


def prefill(es: dict, pub: dict) -> tuple[dict, list[dict]]:
    """ES data -> PR record + budget lines.  Everything the ES already knows is carried over, nothing is typed twice."""
    from nkrc import db as pr_db
    from nkrc.compute import default_financial_year
    ff = es["final"]
    today = datetime.now().strftime("%Y-%m-%d")
    year = int(es["year"]) if str(es["year"]).isdigit() else datetime.now().year
    gst_pct = es["gst_percent"]
    gst_treat = GST_MAP.get(es["gst_mode"])
    if gst_treat is None:
        gst_treat = "NONE" if to_float(gst_pct) == 0 else (pub.get("default_gst_treatment") or "RCM")
    ccy = es["currency"] or pub.get("default_currency") or "USD"
    parts_cfg = pr_db.get_setting("parts")
    rec = {
        "year": year, "financial_year": es["financial_year"] or default_financial_year(today, year),
        "pub_id": pub["pub_id"], "series": pub.get("default_series") or "CSIR",
        "invoice_number": es["invoice_no"], "invoice_date": iso_date(es["invoice_date"]),
        "subscription_period": es["subscription_period"], "agreement_period": "",
        "budget_head_csir": (es["labs"].get("CSIR") or {}).get("budget_head") or parts_cfg["CSIR"]["budget_head"],
        "currency_type": ccy, "currency_value": round(sum(es["amounts"].values()), 2),
        "exchange_rate": es["exchange_rate"] or "", "forex_date": "",
        "gst_rate": gst_pct if gst_pct not in (None, "") else (pub.get("default_gst_rate") or ""),
        "gst_treatment": gst_treat,
        "payment_mode": pub.get("default_payment_mode") or ("NEFT" if ccy == "INR" else "WIRE"),
        "pr_date": today, "es_number": es["es_number"], "es_date": iso_date(es["es_date"]),
        "most_urgent": 0,
        "publisher_name": pub["name"], "pay_to": pub.get("pay_to"), "publisher_address": pub.get("address"),
        "bank_account_name": pub.get("bank_account_name"), "bank_account_holder": pub.get("bank_account_holder"),
        "bank_address": pub.get("bank_address"), "bank_number": pub.get("bank_number"),
        "aba_number": pub.get("aba_number"), "sort_code_bic": pub.get("sort_code_bic"),
        "fax_tax_info": pub.get("fax_tax_info"),
    }
    lines, notes = [], []
    for part in PARTS:
        amt = es["amounts"][part]
        key = part.lower() if part != "MoES" else "moes"
        lab = es["labs"].get(part) or {}
        no = str(lab.get("no_of_instt") or "").strip()
        frozen = part in es["frozen"]
        label = (f"{part}-{no}" if no else part)
        rec[f"{key}_lab_no"] = label if amt else ""
        rec[f"{key}_amount"] = amt if amt else ""
        if amt:
            lines.append({"part": part, "inst_label": label + (" #" if frozen else ""),
                          "period": es["subscription_period"], "amount": amt})
        if frozen and amt:
            notes.append(f"{part} funds were pending in the ES - generate the {part} PR when funds are received.")
    rec["notes"] = " ".join(notes)
    return rec, lines


def create_pr(es: dict, pub: dict) -> tuple[int, bool]:
    """Returns (pr_id, created).  If the same year + publisher + invoice already has a PR, that one is linked instead."""
    from nkrc import db as pr_db
    rec, lines = prefill(es, pub)
    existing = pr_db.find_record(rec["year"], pub["pub_id"], rec["invoice_number"]) if rec["invoice_number"] else None
    if existing:
        hublinks.add(es["id"], existing["id"], "manual")
        return existing["id"], False
    rid = pr_db.save_record(rec, lines)
    hublinks.add(es["id"], rid, "created")
    set_native_tables(rid, es)
    return rid, True


def set_native_tables(rid: int, es: dict) -> bool:
    """Put the ES tool's own tables (rebuilt as real tables, not a picture) into the PR so the OM prints them."""
    from nkrc import db as pr_db
    from . import es_tables_build
    tabs = es_tables_build.build(es["final"])
    if not tabs:
        return False
    from nkrc import es_tables as est
    pr_db.set_es_tables(rid, est.normalize(tabs))
    return True


def attach_es_scan(rid: int, file_storage, year: int, replace_tables: bool = True) -> list[str]:
    """Store the signed / approved ES scan with the PR.  Unless replace_tables is False its tables are cut from the scan for
    the Office Memorandum (a picture); an ES made in this system already gives exact tables, so those are kept.  Returns warnings."""
    from nkrc import db as pr_db, extract, generator as gen
    from nkrc.web.app import save_upload
    warnings: list[str] = []
    path, sha = save_upload(file_storage, year, "ES")
    cfg = pr_db.get_setting("ollama")
    doc = extract.read_pdf(path, int(cfg.get("max_scan_pages", 3)), int(cfg.get("scan_dpi", 160)))
    tabs, how = extract.extract_es_tables(path, doc, cfg, warnings)
    pr_db.add_document(rid, "ES", file_storage.filename, gen.rel_to_base(path), sha, path.stat().st_size,
                       doc.get("text"), None, how)
    if tabs and replace_tables:
        pr_db.set_es_tables(rid, tabs)
        warnings.insert(0, f"ES tables copied from the scan ({how}).")
    elif tabs:
        if _add_pictures(rid, tabs):
            warnings.insert(0, "Pictures of the ES tables were cut from the scan - choose \"Picture cut from the ES\" on the PR page to print them instead of the real tables.")
        else:
            warnings.insert(0, "The ES scan was attached, but no table could be found on it - use the 'Mark the tables on the ES page myself' tool on the PR page.")
    return warnings


def _add_pictures(rid: int, scanned: dict) -> bool:
    """Keep the PR's real tables (mode stays 'text') and add the cut pictures, so the PR page can print either."""
    from nkrc import db as pr_db, es_tables as est
    cur = (pr_db.get_record(rid) or [{}])[0].get("es_tables")
    pics = [p for p in (scanned.get("plans") or []) if p.get("image")]
    main_img = (scanned.get("main") or {}).get("image")
    if not cur or not main_img:
        return False
    cur["main"]["image"] = main_img
    for i, pl in enumerate(cur.get("plans") or []):
        m = next((q for q in pics if q.get("part") and q["part"] == pl.get("part")), None) or (pics[i] if i < len(pics) else None)
        if m:
            pl["image"] = m["image"]
    pr_db.set_es_tables(rid, est.normalize(cur))
    return True
