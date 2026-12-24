"""The ES tool's own two tables, rebuilt as real (vector) tables for the Office Memorandum.

The ES tool prints (nkrc_es_system/generator/xlsx_generator.py)
  1. the invoice table - S No. | Name of the Publisher(s) | Invoice No. & Date | Subscription Period | No. of Instt. |
     Amount <ccy> (without GST) | Budget Head, one row per institute, a TOTAL row, and the '#' note for frozen institutes;
  2. one "Payment Plan for <part> Part" table per funded institute - S No. | No. of Instt. | (Main / *GST) | Amount <ccy> |
     Amount (₹) @ rate | Payment to | Budget Head, with the TOTAL row, and the GST note under it.
Because the ES data is in the database, the OM does not need a picture of the ES: this builds the same tables, same cells,
same merged cells, same words, from that data - sharp at any zoom.  Cell format: nkrc/es_tables.py.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal


def _money(x: Decimal) -> str:
    return f"{x.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):,.2f}"          # the ES uses  #,##0.00


def _d(v, default="0") -> Decimal:
    try:
        return Decimal(str(v).replace(",", "").strip() or default)
    except Exception:  # noqa: BLE001
        return Decimal(default)


def _c(t="", rs=1, cs=1, b=False, a="C") -> dict:
    out = {"t": str(t), "rs": rs, "cs": cs, "a": a}
    if b:
        out["b"] = True
    return out


def build(ff: dict) -> dict | None:
    """ff = the finished ES case's final_fields.  Returns the es_tables structure (mode 'text') or None."""
    from generator.xlsx_generator import _budget_head_for, load_config
    cfg = load_config()
    lab_rows = ff.get("lab_rows") or []
    if not lab_rows:
        return None
    ccy = ff.get("currency") or "USD"
    rate = ff.get("exchange_rate")
    rate_d = _d(rate) if rate not in (None, "", 0, "0") else None
    gst = ff.get("gst_percent", 18)
    gst = 18 if gst in (None, "") else gst
    gst_d = _d(gst)
    gst_mode = ff.get("gst_mode") or ("reimbursement" if ff.get("gst_already_paid_by_vendor") else "none")
    override = ff.get("database_heading_override")
    funded, frozen = ff.get("funded_institutes") or [], ff.get("frozen_institutes") or []
    publisher, vendor = ff.get("publisher_name", ""), ff.get("vendor_name", "")

    def count_text(row):
        inst = row["institute"]
        return f"{inst}- {row['no_of_instt']} {cfg['institutes'].get(inst, {}).get('lab_count_suffix', '')}".strip()

    # ---------------- table 1: invoice summary, every institute (funded and frozen)
    n = len(lab_rows)
    rows = [[_c(h, b=True) for h in ["S No.", "Name of the Publisher(s)", "Invoice No. & Date", "Subscription Period",
                                      "No. of Instt.", f"Amount {ccy} (without GST)", "Budget Head"]]]
    total = Decimal(0)
    for i, row in enumerate(lab_rows):
        amt = _d(row["amount"])
        total += amt
        cells = []
        if i == 0:
            cells += [_c(1, rs=n), _c(publisher, rs=n, a="L"), _c(f"{ff.get('invoice_no', '')}\n{ff.get('invoice_date', '')}", rs=n),
                      _c(ff.get("subscription_period", ""), rs=n)]
        cells += [_c(count_text(row)), _c(_money(amt)), _c(_budget_head_for(cfg, row["institute"], row.get("budget_head"), override))]
        rows.append(cells)
    rows.append([_c("TOTAL", b=True), _c(), _c(), _c(), _c(), _c(_money(total), b=True), _c()])
    note = ""
    if frozen:
        parts = []
        for fi in frozen:
            bh = next((r.get("budget_head") for r in lab_rows if r["institute"] == fi),
                      cfg["institutes"].get(fi, {}).get("budget_head_prefix", ""))
            parts.append(cfg["institutes"].get(fi, {}).get("separate_processing_note", "").format(budget_head=bh, year=ff.get("year", "")))
        note = "# " + " ".join(parts)

    # ---------------- payment plan per funded institute
    if gst_mode == "reverse_charge":
        gst_note = "* GST to be paid directly to the Indian Tax Authority under the ‘Reverse Charge Mechanism’."
    else:
        gst_note = (f"* The GST amount has already been paid by {vendor} to the Indian Tax Authority, Govt. of India, "
                    f"it has to be reimbursed to {vendor} - GST payment proof enclosed.")
    gst_payee = "Indian Tax Authority" if gst_mode == "reverse_charge" else "Indian Tax Authority (via vendor)"
    plain = lambda d: f"{d.normalize():f}"                  # 99.0 -> 99, 99.5 -> 99.5 (the ES form stores numbers as floats)
    inr_header = f"Amount (₹) @ Rs. {plain(rate_d)}/- per {ccy}" if rate_d else "Amount (₹)"
    plans = []
    for inst in funded:
        row = next((r for r in lab_rows if r["institute"] == inst), None)
        if not row:
            continue
        main = _d(row["amount"])
        g = main * gst_d / 100
        bh = _budget_head_for(cfg, inst, row.get("budget_head"), override)
        inr = (lambda x: _money(x * rate_d)) if rate_d else (lambda x: "")
        prow = [
            [_c(h, b=True) for h in ["S No.", "No. of Instt.", "", f"Amount {ccy}", inr_header, "Payment to", "Budget Head"]],
            [_c(1, rs=2), _c(count_text(row), rs=2), _c("Main"), _c(_money(main)), _c(inr(main)), _c(publisher), _c(bh, rs=2)],
            [_c(f"*GST @ {plain(gst_d)}%"), _c(_money(g)), _c(inr(g)), _c(gst_payee)],
            [_c("TOTAL", b=True), _c(), _c(), _c(_money(main + g), b=True), _c(inr(main + g), b=True), _c(), _c()],
        ]
        plans.append({"part": inst, "title": f"Payment Plan for {inst} Part", "rows": prow, "note": gst_note})
    return {"mode": "text", "main": {"rows": rows}, "main_note": note, "plans": plans}
