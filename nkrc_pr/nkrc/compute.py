"""Derive every printed amount for one part (CSIR / DST / MoES) of a record.

The rules were reverse-engineered from the two approved sample PRs so the
numbers match them to the paisa:

* GST (foreign currency)   = round(main x rate%, 2)           e.g. 34,558.38 USD
* INR for the main line    = round(main x fx, 2)
* INR for the GST line     = round(main x rate% x fx, 2)      (un-rounded GST x fx)
* INR grand total          = round(main x (1 + rate%) x fx, 2)
  -> the rows may differ from the total by a paisa; that is what the approved
     PRs show (USD sample 2,24,28,389.79 / GBP sample 10,34,519.95).
* Voucher / "Encl." INR    = grand total rounded to the nearest rupee.

Manual overrides (record['overrides']) win over computed values.
"""
from __future__ import annotations

from decimal import Decimal

from .money import D, q2, q0, fmt_indian, fmt_rate, amount_in_words

PARTS = ("CSIR", "DST", "MoES")
PART_KEY = {"CSIR": "csir", "DST": "dst", "MoES": "moes"}

GST_TREATMENTS = {
    "RCM": "GST paid directly to Indian Tax Authority (Reverse Charge Mechanism)",
    "REIMBURSE": "GST already paid by publisher - reimbursed to publisher",
    "NONE": "No GST",
}
PAYMENT_MODES = {
    "WIRE": "Wire Transfer (foreign currency)",
    "NEFT": "NEFT/RTGS (INR)",
}


def part_amount(rec: dict, part: str) -> Decimal:
    return D(rec.get(f"{PART_KEY[part]}_amount"))


def active_parts(rec: dict) -> list[str]:
    return [p for p in PARTS if part_amount(rec, p) > 0]


def derive(rec: dict, part: str = "CSIR") -> dict:
    """Amounts for one part of a database record."""
    return derive_core(
        main=part_amount(rec, part), currency=rec.get("currency_type"), exchange_rate=rec.get("exchange_rate"),
        gst_rate=rec.get("gst_rate"), treatment=rec.get("gst_treatment"), payment_mode=rec.get("payment_mode"),
        overrides=rec.get("overrides"), part=part)


def derive_core(main, currency, exchange_rate, gst_rate, treatment, payment_mode=None,
                overrides=None, part: str = "CSIR") -> dict:
    ccy = (currency or "INR").strip().upper()
    foreign = ccy != "INR"
    fx = D(exchange_rate) if foreign else Decimal(1)
    if foreign and fx <= 0:
        fx = Decimal(0)
    treatment = (treatment or "NONE").upper()
    rate = D(gst_rate) if treatment != "NONE" else Decimal(0)
    ov = overrides or {}

    main = q2(main)
    gst_exact = main * rate / Decimal(100)
    gst_fc = q2(ov["gst_fc"]) if ov.get("gst_fc") not in (None, "") else q2(gst_exact)
    total_fc = main + gst_fc

    if foreign:
        main_inr = q2(main * fx)
        gst_inr = q2(gst_exact * fx)
        total_inr = q2((main + gst_exact) * fx)
    else:
        main_inr, gst_inr, total_inr = main, gst_fc, total_fc
    if ov.get("main_inr") not in (None, ""):
        main_inr = q2(ov["main_inr"])
    if ov.get("gst_inr") not in (None, ""):
        gst_inr = q2(ov["gst_inr"])
    if ov.get("total_inr") not in (None, ""):
        total_inr = q2(ov["total_inr"])
    total_inr_rounded = q0(total_inr)

    out = {
        "part": part,
        "ccy": ccy,
        "foreign": foreign,
        "fx": fx,
        "fx_text": fmt_rate(fx),
        "gst_rate": rate,
        "gst_rate_text": f"{rate.normalize():f}" if rate else "0",
        "treatment": treatment,
        "payment_mode": (payment_mode or ("WIRE" if foreign else "NEFT")).upper(),
        "main_fc": main, "gst_fc": gst_fc, "total_fc": total_fc,
        "main_inr": main_inr, "gst_inr": gst_inr, "total_inr": total_inr,
        "total_inr_rounded": total_inr_rounded,
    }
    for k in ("main_fc", "gst_fc", "total_fc", "main_inr", "gst_inr", "total_inr", "total_inr_rounded"):
        out[k + "_s"] = fmt_indian(out[k])
    out["main_fc_words"] = amount_in_words(main, ccy)
    out["gst_fc_words"] = amount_in_words(gst_fc, ccy)
    out["total_fc_words"] = amount_in_words(total_fc, ccy)
    out["total_inr_words"] = amount_in_words(total_inr, "INR", prefix="\u20b9")
    out["total_inr_plain_words"] = amount_in_words(total_inr, "INR")
    out["total_inr_rounded_words"] = amount_in_words(total_inr_rounded, "INR")
    out["has_gst"] = gst_fc > 0
    return out


def default_financial_year(pr_date_iso: str | None, year: int | None = None) -> str:
    """Indian FY (Apr-Mar) of the PR date, e.g. 2026-08-27 -> '2026-27'."""
    y, m = None, None
    if pr_date_iso and len(pr_date_iso) >= 7:
        try:
            y, m = int(pr_date_iso[:4]), int(pr_date_iso[5:7])
        except ValueError:
            y = None
    if y is None:
        y, m = (year or 2026), 4
    start = y if m >= 4 else y - 1
    return f"{start}-{(start + 1) % 100:02d}"


def validate(rec: dict, lines: list[dict]) -> list[str]:
    """Human-readable warnings shown above the form (never block saving)."""
    w = []
    amts = {p: part_amount(rec, p) for p in PARTS}
    total_parts = sum(amts.values())
    cv = D(rec.get("currency_value"))
    if cv > 0 and total_parts > 0 and abs(cv - total_parts) > Decimal("0.01"):
        w.append(f"Currency Value ({fmt_indian(cv)}) differs from CSIR + DST + MoES amounts ({fmt_indian(total_parts)}).")
    if lines:
        by_part: dict[str, Decimal] = {}
        for ln in lines:
            by_part[ln.get("part", "CSIR")] = by_part.get(ln.get("part", "CSIR"), Decimal(0)) + D(ln.get("amount"))
        for p, s in by_part.items():
            if abs(s - amts.get(p, Decimal(0))) > Decimal("0.01"):
                w.append(f"ES lines for {p} add up to {fmt_indian(s)} but the {p} Amount field is {fmt_indian(amts.get(p, 0))}.")
    if (rec.get("currency_type") or "INR").upper() != "INR" and D(rec.get("exchange_rate")) <= 0:
        w.append("Foreign currency selected but exchange rate is empty.")
    if not rec.get("invoice_number"):
        w.append("Invoice number is empty.")
    if not rec.get("invoice_date"):
        w.append("Invoice date is empty.")
    if not active_parts(rec):
        w.append("No part (CSIR / DST / MoES) has an amount, so no PR can be generated yet.")
    return w
