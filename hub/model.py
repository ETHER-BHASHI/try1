"""Reads both databases and joins them into one list of 'purchases' (ES -> PR), without copying any data."""
from __future__ import annotations

import re
from datetime import datetime

from . import links  # noqa: F401  (also puts the three code folders on sys.path)
from . import links as hublinks

PARTS = ["CSIR", "DST", "MoES"]

STAGES = [
    ("es_draft", "ES in progress"),
    ("es_done", "ES done · PR pending"),
    ("pr_draft", "PR in progress"),
    ("pr_done", "PR generated"),
]
STAGE_LABEL = dict(STAGES)


# --------------------------------------------------------------------------- small helpers
def to_float(v, default=0.0) -> float:
    try:
        return float(str(v).replace(",", "").strip())
    except (ValueError, TypeError):
        return default


def norm_inv(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def es_key(s) -> tuple[str, str] | None:
    """'NKRC/08(14)/CSIR-DST/2026/ES' -> ('14', '2026').  The serial + year identify an ES whatever the part text says."""
    m = re.search(r"\((\d+)\)", s or "")
    y = re.search(r"(20\d\d)", s or "")
    return (m.group(1), y.group(1)) if (m and y) else None


def iso_date(s) -> str:
    """dd.mm.yyyy / dd-mm-yyyy / dd/mm/yyyy / yyyy-mm-dd -> yyyy-mm-dd ('' when unreadable)."""
    s = (s or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return s
    m = re.fullmatch(r"(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{4})", s)
    if m:
        try:
            return datetime(int(m[3]), int(m[2]), int(m[1])).strftime("%Y-%m-%d")
        except ValueError:
            return ""
    return ""


def dmy(s) -> str:
    iso = iso_date(s)
    return f"{iso[8:]}.{iso[5:7]}.{iso[:4]}" if iso else (s or "")


# --------------------------------------------------------------------------- loading
def load_es() -> list[dict]:
    from database import db as es_db
    out = []
    for row in es_db.list_cases(limit=100000):
        c = es_db.get_case(row["id"])
        if not c:
            continue
        ff = c.get("final_fields") if isinstance(c.get("final_fields"), dict) else {}
        inv = c.get("invoice_fields") if isinstance(c.get("invoice_fields"), dict) else {}
        done = c.get("status") == "finalized" and bool(ff)
        amounts = {p: 0.0 for p in PARTS}
        labs = {}
        for r in ff.get("lab_rows", []) or []:
            if r.get("institute") in amounts:
                amounts[r["institute"]] = to_float(r.get("amount"))
                labs[r["institute"]] = r
        out.append({
            "id": c["id"], "done": done, "status": c.get("status"), "created_at": c.get("created_at", ""),
            "year": str(ff.get("year") or c.get("year") or ""), "financial_year": ff.get("financial_year", ""),
            "publisher": ff.get("publisher_name") or c.get("publisher_name") or "",
            "vendor": ff.get("vendor_name") or c.get("vendor_name") or "",
            "es_number": ff.get("es_number") or c.get("es_number") or "", "es_date": ff.get("es_date", ""),
            "invoice_no": ff.get("invoice_no") or inv.get("invoice_no") or "",
            "invoice_date": ff.get("invoice_date") or inv.get("invoice_date") or "",
            "currency": ff.get("currency", ""), "gst_percent": ff.get("gst_percent"), "exchange_rate": ff.get("exchange_rate"),
            "gst_mode": ff.get("gst_mode", ""), "subscription_period": ff.get("subscription_period", ""),
            "amounts": amounts, "labs": labs,
            "funded": ff.get("funded_institutes", []) or [], "frozen": ff.get("frozen_institutes", []) or [],
            "has_xlsx": bool(c.get("xlsx_path")), "final": ff,
        })
    return out


def _inr_parts(rec: dict, released: set[str]) -> dict:
    """Final INR per part, worked out by the PR engine's own rules (voucher amount = grand total rounded to the rupee).
    spent = parts whose PR has been generated; pending = parts of the record not generated yet."""
    from nkrc import compute
    out = {"spent": 0.0, "spent_gst": 0.0, "pending": 0.0, "parts": {}}
    for part in compute.active_parts(rec):
        d = compute.derive(rec, part)
        total, gst = float(d["total_inr_rounded"]), float(d["gst_inr"])
        out["parts"][part] = {"total": total, "gst": gst, "released": part in released}
        if part in released:
            out["spent"] += total
            out["spent_gst"] += gst
        else:
            out["pending"] += total
    return out


def _inr_estimate(es: dict) -> dict:
    """What a finished ES without a PR will cost in INR (ES amounts at the ES exchange rate and GST) - an estimate."""
    from decimal import Decimal
    from nkrc import compute
    from .create import GST_MAP
    treat = GST_MAP.get(es["gst_mode"])
    if treat is None:
        treat = "NONE" if to_float(es["gst_percent"]) == 0 else "RCM"
    parts, total = {}, 0.0
    for part in PARTS:
        if es["amounts"][part]:
            d = compute.derive_core(Decimal(str(es["amounts"][part])), es["currency"] or "USD", es["exchange_rate"] or 0,
                                    es["gst_percent"] or 0, treat, part=part)
            parts[part] = float(d["total_inr_rounded"])
            total += parts[part]
    return {"parts": parts, "total": total}


def load_pr() -> list[dict]:
    from nkrc import db as pr_db
    out = []
    for r in pr_db.list_records():
        gens = pr_db.generated_for(r["id"])
        files = {}
        for g in gens:                       # newest per part wins
            files[g["part"]] = g
        full = pr_db.get_record(r["id"])
        inr = _inr_parts(full[0], {p for p, g in files.items() if g.get("pdf_path")}) if full else \
            {"spent": 0.0, "spent_gst": 0.0, "pending": 0.0, "parts": {}}
        out.append({
            "id": r["id"], "status": r.get("status") or "draft", "year": str(r.get("year") or ""),
            "publisher": r.get("publisher_name") or "", "pub_id": r.get("pub_id"),
            "es_number": r.get("es_number") or "", "es_date": r.get("es_date") or "",
            "invoice_no": r.get("invoice_number") or "", "invoice_date": r.get("invoice_date") or "",
            "currency": r.get("currency_type") or "", "pr_date": r.get("pr_date") or "",
            "amounts": {"CSIR": to_float(r.get("csir_amount")), "DST": to_float(r.get("dst_amount")),
                        "MoES": to_float(r.get("moes_amount"))},
            "files": [{"part": p, "gid": g["id"], "pdf": bool(g.get("pdf_path"))} for p, g in sorted(files.items())],
            "inr": inr,
            "updated_at": r.get("updated_at", ""),
        })
    return out


# --------------------------------------------------------------------------- linking
def sync_links(es_list: list[dict], pr_list: list[dict]) -> None:
    """Link PRs that already name their ES (same serial + year) or the same invoice number in the same year."""
    existing = {l["pr_id"]: l["es_case_id"] for l in hublinks.all_links()}
    es_ids = {e["id"] for e in es_list}
    for pr_id, es_id in list(existing.items()):                # an ES / PR that no longer exists: drop the link
        if es_id not in es_ids or pr_id not in {p["id"] for p in pr_list}:
            hublinks.remove(pr_id)
            existing.pop(pr_id)
    skip = hublinks.ignored()
    for p in pr_list:
        if p["id"] in existing:
            continue
        cands = []
        k = es_key(p["es_number"])
        if k:
            cands = [e for e in es_list if es_key(e["es_number"]) == k]
        if not cands and norm_inv(p["invoice_no"]):
            cands = [e for e in es_list if norm_inv(e["invoice_no"]) == norm_inv(p["invoice_no"]) and e["year"] == p["year"]]
        cands = [e for e in cands if (e["id"], p["id"]) not in skip]
        if len(cands) == 1:
            hublinks.add(cands[0]["id"], p["id"], "auto")


def mismatches(es: dict, pr: dict) -> list[str]:
    out = []
    if es["invoice_no"] and pr["invoice_no"] and norm_inv(es["invoice_no"]) != norm_inv(pr["invoice_no"]):
        out.append(f"Invoice number: ES {es['invoice_no']} / PR {pr['invoice_no']}")
    if es["currency"] and pr["currency"] and es["currency"].upper() != pr["currency"].upper():
        out.append(f"Currency: ES {es['currency']} / PR {pr['currency']}")
    if es["year"] and pr["year"] and es["year"] != pr["year"]:
        out.append(f"Year: ES {es['year']} / PR {pr['year']}")
    for part in PARTS:
        a, b = es["amounts"][part], pr["amounts"][part]
        if abs(a - b) > 0.011 and (a or b):
            out.append(f"{part} amount: ES {a:,.2f} / PR {b:,.2f}")
    return out


# --------------------------------------------------------------------------- the joined view
_CACHE: dict = {}


def _db_stamp():
    import os
    from . import DB_PATH
    st = []
    for suf in ("", "-wal", "-shm"):
        try:
            x = os.stat(str(DB_PATH) + suf)
            st.append((x.st_mtime_ns, x.st_size))
        except OSError:
            st.append(None)
    return tuple(st)


def build() -> dict:
    key = _db_stamp()
    hit = _CACHE.get("v")
    if hit and hit[0] == key:
        return hit[1]
    out = _build()
    _CACHE["v"] = (key, out)
    return out


def _build() -> dict:
    hublinks.init()
    es_list, pr_list = load_es(), load_pr()
    sync_links(es_list, pr_list)
    link_of = {l["pr_id"]: l for l in hublinks.all_links()}
    prs_by_es: dict[int, list[dict]] = {}
    pr_only = []
    for p in pr_list:
        l = link_of.get(p["id"])
        p["link_source"] = l["source"] if l else None
        if l:
            prs_by_es.setdefault(l["es_case_id"], []).append(p)
        else:
            pr_only.append(p)

    rows = []
    for e in es_list:
        prs = prs_by_es.get(e["id"], [])
        if prs:
            stage = "pr_done" if all(p["status"] == "generated" for p in prs) else "pr_draft"
        else:
            stage = "es_done" if e["done"] else "es_draft"
        warn = [m for p in prs for m in mismatches(e, p)] if e["done"] else []
        rows.append({"es": e, "prs": prs, "stage": stage, "warn": warn})
    for p in pr_only:
        rows.append({"es": None, "prs": [p], "stage": "pr_done" if p["status"] == "generated" else "pr_draft", "warn": []})

    for r in rows:
        src = r["es"] or r["prs"][0]
        r["year"] = src["year"] or ""
        r["publisher"] = (r["es"]["publisher"] or r["es"]["vendor"]) if r["es"] else r["prs"][0]["publisher"]
        r["publisher"] = r["publisher"] or "(unnamed)"
        r["invoice_no"] = src["invoice_no"]
        r["currency"] = src["currency"]
        r["amounts"] = (r["es"]["amounts"] if r["es"] else {p: sum(x["amounts"][p] for x in r["prs"]) for p in PARTS})
        r["steps"] = [bool(r["es"]), bool(r["es"] and r["es"]["done"]) or (r["es"] is None and None),
                      bool(r["prs"]), bool(r["prs"]) and all(p["status"] == "generated" for p in r["prs"])]
        r["sort"] = (r["es"]["created_at"] if r["es"] else r["prs"][0]["updated_at"]) or ""
    rows.sort(key=lambda r: r["sort"], reverse=True)

    # ---- money in INR: spent (PR generated) / in progress (PR drafted, not generated) / sanctioned (ES done, no PR yet, estimate)
    money = {"spent": 0.0, "spent_gst": 0.0, "pending": 0.0, "sanctioned": 0.0,
             "by_part": {p: {"spent": 0.0, "pending": 0.0, "sanctioned": 0.0} for p in PARTS}}
    for r in rows:
        r["inr"] = {"spent": 0.0, "pending": 0.0, "sanctioned": 0.0}
        for p in r["prs"]:
            r["inr"]["spent"] += p["inr"]["spent"]
            r["inr"]["pending"] += p["inr"]["pending"]
            money["spent_gst"] += p["inr"]["spent_gst"]
            for part, v in p["inr"]["parts"].items():
                money["by_part"][part]["spent" if v["released"] else "pending"] += v["total"]
        if r["es"] is not None and r["es"]["done"] and not r["prs"]:
            est = _inr_estimate(r["es"])
            r["inr"]["sanctioned"] = est["total"]
            for part, v in est["parts"].items():
                money["by_part"][part]["sanctioned"] += v
        for k in ("spent", "pending", "sanctioned"):
            money[k] += r["inr"][k]

    counts = {k: 0 for k, _ in STAGES}
    for r in rows:
        counts[r["stage"]] += 1
    years: dict[str, dict] = {}
    value: dict[str, dict[str, float]] = {p: {} for p in PARTS}
    for r in rows:
        y = years.setdefault(r["year"] or "—", {"total": 0, "done": 0, "spent": 0.0})
        y["spent"] += r["inr"]["spent"]
        y["total"] += 1
        y["done"] += 1 if r["stage"] == "pr_done" else 0
        if r["es"] is not None and not r["es"]["done"]:
            continue
        for part in PARTS:
            if r["amounts"][part]:
                ccy = r["currency"] or "?"
                value[part][ccy] = value[part].get(ccy, 0.0) + r["amounts"][part]
    return {"rows": rows, "counts": counts, "years": dict(sorted(years.items(), reverse=True)), "value": value,
            "money": money, "es_list": es_list, "pr_list": pr_list, "n_warn": sum(1 for r in rows if r["warn"])}
