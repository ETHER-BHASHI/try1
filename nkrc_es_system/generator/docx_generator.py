"""
Builds the Expenditure Sanction (ES) document as a .docx, laid out to match
the real legal-note-sheet draft (header block, invoice summary table, GST/INR
table, one payment-plan table PER funded institute, a final institute-wise
total summary table, approval clauses, signature block).

One ES document can cover MULTIPLE institutes at once (e.g. CSIR + DST are
funded and paid together; MoES is frozen pending funds and gets a note
instead of a payment-plan table, to be processed later once available).

Institute-specific wording (CSIR/DST/MoES) is pulled from config/institutes.json
at generation time -- nothing institute-specific is hard-coded here. The
document's own issuing/signing office is always CSIR-NIScPR (the NKRC
coordinating institute), regardless of which institutes' funds are being
released -- this matches how real NKRC ES letters are actually issued.
"""
import os
import json
import re
from docx import Document
from docx.shared import Pt, Cm, Mm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

from generator.num_to_words import amount_in_words

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "config", "institutes.json")

ISSUING_INSTITUTE = "CSIR"  # NIScPR is always the issuing/approving office

# XML 1.0 forbids most control characters (only tab/newline/carriage-return are
# allowed below U+0020). Real scanned-PDF OCR output not-infrequently contains
# stray control characters from noisy scans; without stripping them, python-docx
# raises a hard ValueError the moment such text is written, crashing generation
# with no useful message to the user. Every piece of text that reaches the
# document goes through this first.
_ILLEGAL_XML_CHARS_RE = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f\ud800-\udfff\ufdd0-\ufdef\ufffe\uffff]"
)


def _clean(value):
    """Coerces to str and strips characters that would crash python-docx/XML."""
    if value is None:
        return ""
    text = str(value)
    return _ILLEGAL_XML_CHARS_RE.sub("", text)


def load_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _set_cell_text(cell, text, bold=False, size=10, align=None):
    cell.text = ""
    p = cell.paragraphs[0]
    if align:
        p.alignment = align
    run = p.add_run(_clean(text))
    run.bold = bold
    run.font.size = Pt(size)


def _add_paragraph(doc, text, bold=False, size=11, align=WD_ALIGN_PARAGRAPH.LEFT, space_after=6):
    p = doc.add_paragraph()
    p.alignment = align
    p.paragraph_format.space_after = Pt(space_after)
    run = p.add_run(_clean(text))
    run.bold = bold
    run.font.size = Pt(size)
    return p


def _shade_cell(cell, color_hex="D9D9D9"):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), color_hex)
    tcPr.append(shd)


def generate_es_document(case_data, output_path):
    """
    case_data: dict assembled by the review screen, expected shape:
      {
        year, vendor_name, publisher_name, es_number, es_date,
        minutes_ref: {doc, page, sr_no},
        invoice_no, invoice_date, subscription_period,
        currency, gst_percent, exchange_rate,
        lab_rows: [{institute, no_of_instt, amount, budget_head, funded}],
                  -- ALL institutes on the invoice, funded or not (Tables 1/2
                     are informational and show everything that was invoiced)
        funded_institutes: [institute codes actually being paid in this doc],
        frozen_institutes: [institute codes NOT being paid this time],
        custom_clauses: {institute: [clause, ...]} -- user-edited, per funded institute
        gst_already_paid_by_vendor: bool,
        extra_notes: str (optional, free text the user can add)
      }
    """
    cfg = load_config()
    issuing = cfg["issuing_office"]
    issuing_inst_cfg = cfg["institutes"][ISSUING_INSTITUTE]

    lab_rows = case_data.get("lab_rows", [])
    funded_institutes = case_data.get("funded_institutes", [])
    frozen_institutes = case_data.get("frozen_institutes", [])
    currency = case_data.get("currency", "USD")
    gst_percent = case_data.get("gst_percent", 18)
    exchange_rate = case_data.get("exchange_rate")

    doc = Document()

    # ---- Page setup: legal / note-sheet size ----
    section = doc.sections[0]
    section.page_width = Mm(215.9)
    section.page_height = Mm(355.6)
    section.top_margin = Cm(2)
    section.bottom_margin = Cm(2)
    section.left_margin = Cm(2.5)
    section.right_margin = Cm(2)

    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)

    # ---- Header block ----
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    comp_no = case_data.get("eoffice_comp_no", "")
    classification = case_data.get("eoffice_classification") or issuing.get("eoffice_default_classification", "")
    run = p.add_run(f"eOffice: E. Comp. No. {comp_no}\t\t{classification}")
    run.font.size = Pt(9)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    run = p.add_run(case_data.get("priority", issuing.get("priority_default", "")))
    run.bold = True
    run.font.size = Pt(9)

    _add_paragraph(doc, issuing["name_hindi"], bold=True, size=13, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0)
    _add_paragraph(doc, issuing["name_english"], bold=True, size=13, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0)
    for line in issuing["address_lines"]:
        _add_paragraph(doc, line, size=10, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0)
    _add_paragraph(doc, cfg["consortium_name"], bold=True, size=11, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=12)

    # ---- No. / Date line ----
    table = doc.add_table(rows=1, cols=2)
    table.autofit = True
    table.cell(0, 0).text = _clean(f"No. {case_data.get('es_number', '')}")
    table.cell(0, 1).text = _clean(f"Date: {case_data.get('es_date', '')}")
    table.cell(0, 1).paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
    doc.add_paragraph()

    # ---- Subject (lists every funded institute this document actually pays) ----
    parts_label = "/".join(funded_institutes) if funded_institutes else "-"
    subject = (f"Sub: NKRC- Expenditure Sanction: {case_data['vendor_name']}- "
               f"{case_data['publisher_name']} {case_data['year']} {parts_label} Part")
    _add_paragraph(doc, subject, bold=True, size=11, space_after=10)

    # ---- Intro + Minutes reference ----
    _add_paragraph(
        doc,
        f"Below placed invoice of {case_data['year']} for payment during the financial year "
        f"{case_data.get('financial_year', '')}:",
        space_after=2
    )
    ref = case_data.get("minutes_ref", {})
    ref_line = f"Ref: {ref.get('doc', 'NKRC NC Minutes (Main)')}, Pg- {ref.get('page','')}, Sr No: {ref.get('sr_no','')}"
    _add_paragraph(doc, ref_line, size=10, space_after=10)

    # ---- Table 1: Invoice summary -- EVERY institute on the invoice, funded or frozen ----
    t1 = doc.add_table(rows=1, cols=6)
    t1.style = "Table Grid"
    hdr = t1.rows[0].cells
    headers1 = ["S No.", "Name of the Publisher(s)", "Invoice No. & Date", "Subscription Period",
                "No. of Instt.", f"Amount {currency} (without GST)"]
    for i, h in enumerate(headers1):
        _set_cell_text(hdr[i], h, bold=True, size=9)
        _shade_cell(hdr[i])

    total_amount = 0.0
    for idx, row in enumerate(lab_rows):
        cells = t1.add_row().cells
        _set_cell_text(cells[0], str(idx + 1) if idx == 0 else "")
        _set_cell_text(cells[1], case_data["publisher_name"] if idx == 0 else "")
        _set_cell_text(cells[2], f"{case_data.get('invoice_no','')}    {case_data.get('invoice_date','')}" if idx == 0 else "")
        _set_cell_text(cells[3], case_data.get("subscription_period", "") if idx == 0 else "")
        suffix = cfg["institutes"].get(row["institute"], {}).get("lab_count_suffix", "")
        frozen_tag = "  (funds pending)" if row["institute"] in frozen_institutes else ""
        _set_cell_text(cells[4], f"{row['institute']}- {row['no_of_instt']} {suffix}{frozen_tag}".strip())
        amt = float(str(row["amount"]).replace(",", ""))
        total_amount += amt
        _set_cell_text(cells[5], f"{amt:,.2f}")

    trow = t1.add_row().cells
    _set_cell_text(trow[0], "TOTAL", bold=True)
    _set_cell_text(trow[5], f"{total_amount:,.2f}", bold=True)

    doc.add_paragraph()

    # Note for frozen institutes -- funds not yet available, will be processed later
    if frozen_institutes:
        note_parts = []
        for fi in frozen_institutes:
            row = next((r for r in lab_rows if r["institute"] == fi), None)
            bh = row.get("budget_head", "") if row else ""
            note_parts.append(
                f"Payment for {fi} Labs ({bh}) for the subscription year {case_data['year']} "
                f"is currently held pending confirmation of fund availability, and will be "
                f"processed separately once funds are confirmed available."
            )
        _add_paragraph(doc, "# " + " ".join(note_parts), size=9, space_after=10)

    # ---- Table 2: GST / INR conversion -- also every institute on the invoice ----
    _add_paragraph(
        doc,
        f"Details of the invoice for {case_data['publisher_name']} in Indian Rs. Payable to {case_data['vendor_name']}",
        bold=True, size=10, space_after=6
    )

    t2 = doc.add_table(rows=1, cols=7)
    t2.style = "Table Grid"
    headers2 = ["S No.", "No. of Instt.", f"Price {currency}", f"GST @ {gst_percent}%. ({currency})",
                f"Total payable Amount {currency} with GST",
                f"**Amount (Rs) @ Rs. {exchange_rate} per {currency}" if exchange_rate else "Amount (Rs)",
                "Budget Head"]
    for i, h in enumerate(headers2):
        _set_cell_text(t2.rows[0].cells[i], h, bold=True, size=8)
        _shade_cell(t2.rows[0].cells[i])

    total_price = total_gst = total_with_gst = total_inr = 0.0
    for idx, row in enumerate(lab_rows):
        cells = t2.add_row().cells
        price = float(str(row["amount"]).replace(",", ""))
        gst_amt = round(price * (gst_percent / 100.0), 2)
        with_gst = round(price + gst_amt, 2)
        inr_amt = round(with_gst * exchange_rate, 2) if exchange_rate else None

        total_price += price
        total_gst += gst_amt
        total_with_gst += with_gst
        if inr_amt:
            total_inr += inr_amt

        suffix = cfg["institutes"].get(row["institute"], {}).get("lab_count_suffix", "")
        _set_cell_text(cells[0], str(idx + 1) if idx == 0 else "")
        _set_cell_text(cells[1], f"{row['institute']}- {row['no_of_instt']} {suffix}".strip())
        _set_cell_text(cells[2], f"{price:,.2f}")
        _set_cell_text(cells[3], f"{gst_amt:,.2f}")
        _set_cell_text(cells[4], f"{with_gst:,.2f}")
        _set_cell_text(cells[5], f"{inr_amt:,.2f}" if inr_amt else "-")
        _set_cell_text(cells[6], row.get("budget_head", ""))

    trow2 = t2.add_row().cells
    _set_cell_text(trow2[0], "TOTAL", bold=True)
    _set_cell_text(trow2[2], f"{total_price:,.2f}", bold=True)
    _set_cell_text(trow2[3], f"{total_gst:,.2f}", bold=True)
    _set_cell_text(trow2[4], f"{total_with_gst:,.2f}", bold=True)
    _set_cell_text(trow2[5], f"{total_inr:,.2f}" if exchange_rate else "-", bold=True)

    doc.add_paragraph()

    # ---- One Payment Plan table PER FUNDED institute ----
    grand_total_currency = 0.0
    grand_total_inr = 0.0
    summary_rows = []  # for the final institute-wise summary table

    for institute in funded_institutes:
        row = next((r for r in lab_rows if r["institute"] == institute), None)
        if not row:
            continue
        inst_cfg = cfg["institutes"][institute]
        suffix = inst_cfg.get("lab_count_suffix", "")

        main_amount = float(str(row["amount"]).replace(",", ""))
        gst_amount = round(main_amount * (gst_percent / 100.0), 2)
        total_amt = round(main_amount + gst_amount, 2)
        inr_main = round(main_amount * exchange_rate, 2) if exchange_rate else None
        inr_gst = round(gst_amount * exchange_rate, 2) if exchange_rate else None
        inr_total = round(total_amt * exchange_rate, 2) if exchange_rate else None

        grand_total_currency += total_amt
        if inr_total:
            grand_total_inr += inr_total
        summary_rows.append({
            "institute": institute, "amount": total_amt, "inr": inr_total,
            "budget_head": row.get("budget_head", "")
        })

        _add_paragraph(doc, f"Payment Plan for {institute} Part", bold=True, size=11, space_after=6)

        t3 = doc.add_table(rows=1, cols=7)
        t3.style = "Table Grid"
        headers3 = ["S No.", "No. of Instt.", "", f"Amount {currency}",
                    "Amount (₹)" + (f" @ Rs. {exchange_rate} per {currency}" if exchange_rate else ""),
                    "Payment to", "Budget Head"]
        for i, h in enumerate(headers3):
            _set_cell_text(t3.rows[0].cells[i], h, bold=True, size=8)
            _shade_cell(t3.rows[0].cells[i])

        main_row = t3.add_row().cells
        _set_cell_text(main_row[0], "1")
        _set_cell_text(main_row[1], f"{institute}- {row['no_of_instt']} {suffix}".strip())
        _set_cell_text(main_row[2], "Main")
        _set_cell_text(main_row[3], f"{main_amount:,.2f}")
        _set_cell_text(main_row[4], f"{inr_main:,.2f}" if inr_main else "-")
        _set_cell_text(main_row[5], case_data["vendor_name"])
        _set_cell_text(main_row[6], row.get("budget_head", ""))

        gst_row = t3.add_row().cells
        _set_cell_text(gst_row[2], f"*GST @ {gst_percent}%")
        _set_cell_text(gst_row[3], f"{gst_amount:,.2f}")
        _set_cell_text(gst_row[4], f"{inr_gst:,.2f}" if inr_gst else "-")

        total_row = t3.add_row().cells
        _set_cell_text(total_row[0], "Total", bold=True)
        _set_cell_text(total_row[3], f"{total_amt:,.2f}", bold=True)
        _set_cell_text(total_row[4], f"{inr_total:,.2f}" if inr_total else "-", bold=True)

        doc.add_paragraph()

    # ---- Final summary table: Institute-wise Total Payment ----
    if len(summary_rows) > 1:
        _add_paragraph(doc, "Institute-wise Total Payment", bold=True, size=11, space_after=6)
        t4 = doc.add_table(rows=1, cols=4)
        t4.style = "Table Grid"
        headers4 = ["Institute", f"Amount {currency} (with GST)", "Amount (₹)", "Budget Head"]
        for i, h in enumerate(headers4):
            _set_cell_text(t4.rows[0].cells[i], h, bold=True, size=9)
            _shade_cell(t4.rows[0].cells[i])
        for sr in summary_rows:
            cells = t4.add_row().cells
            _set_cell_text(cells[0], sr["institute"])
            _set_cell_text(cells[1], f"{sr['amount']:,.2f}")
            _set_cell_text(cells[2], f"{sr['inr']:,.2f}" if sr["inr"] else "-")
            _set_cell_text(cells[3], sr["budget_head"])
        trow4 = t4.add_row().cells
        _set_cell_text(trow4[0], "TOTAL", bold=True)
        _set_cell_text(trow4[1], f"{grand_total_currency:,.2f}", bold=True)
        _set_cell_text(trow4[2], f"{grand_total_inr:,.2f}" if grand_total_inr else "-", bold=True)
        doc.add_paragraph()

    # ---- Footnotes: GST reimbursement + exchange rate source ----
    if case_data.get("gst_already_paid_by_vendor"):
        _add_paragraph(doc, cfg["gst_reimbursement_clause"].format(vendor=case_data["vendor_name"]), size=9, space_after=4)
    if exchange_rate:
        _add_paragraph(doc, cfg["exchange_rate_clause"].format(
            vendor=case_data["vendor_name"], invoice_date=case_data.get("invoice_date", "")
        ), size=9, space_after=10)

    # ---- Proposal + approval sentence (grand total across all funded institutes) ----
    parts_label_and = " & ".join(funded_institutes) if funded_institutes else "-"
    _add_paragraph(
        doc,
        f"It is proposed to release the total payment of Rs.{grand_total_inr:,.2f} only "
        f"{'including reimbursement of GST ' if case_data.get('gst_already_paid_by_vendor') else ''}"
        f"to {case_data['vendor_name']} for {parts_label_and} Part",
        space_after=10
    )

    _add_paragraph(doc, issuing_inst_cfg["director_line"], space_after=6)

    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(4)
    p.add_run(f"{currency}\t{grand_total_currency:,.2f}\t({amount_in_words(grand_total_currency, currency)}) equivalent to").font.size = Pt(11)

    p2 = doc.add_paragraph()
    p2.paragraph_format.space_after = Pt(10)
    p2.add_run(f"₹\t{grand_total_inr:,.2f}\t({amount_in_words(grand_total_inr, 'INR')}) {parts_label_and} Part.").font.size = Pt(11)

    _add_paragraph(doc, "The Expenditure may be met from:", space_after=2)
    for sr in summary_rows:
        _add_paragraph(doc, f"{cfg['consortium_name'].split('(')[-1].strip(')')} {sr['budget_head']} for {sr['institute']} Labs",
                       size=10, space_after=2)
    doc.add_paragraph()

    # ---- Institute-specific standard clauses (editable on the review screen;
    # falls back to config/institutes.json defaults if the user didn't touch them).
    # Shown once per funded institute; identical boilerplate text shared across
    # institutes is de-duplicated so it doesn't repeat 2-3 times. ----
    custom_clauses = case_data.get("custom_clauses") or {}
    seen_clause_text = set()
    for institute in funded_institutes:
        clauses = custom_clauses.get(institute) or cfg["institutes"][institute].get("standard_clauses", [])
        new_clauses = [c for c in clauses if c not in seen_clause_text]
        if not new_clauses:
            continue
        if len(funded_institutes) > 1:
            _add_paragraph(doc, f"{institute}:", bold=True, size=10, space_after=2)
        for clause in new_clauses:
            _add_paragraph(doc, clause, size=10, space_after=8)
            seen_clause_text.add(clause)

    if case_data.get("extra_notes"):
        _add_paragraph(doc, case_data["extra_notes"], size=10, space_after=10)

    _add_paragraph(doc, issuing_inst_cfg.get("submission_line", ""), space_after=30)

    # ---- Signature block: always the issuing office's (CSIR-NIScPR), regardless
    # of which institutes' funds are being released in this document ----
    for sig in issuing_inst_cfg.get("signatories", []):
        _add_paragraph(doc, sig["title"], bold=False, size=11, align=WD_ALIGN_PARAGRAPH.RIGHT, space_after=36)

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    doc.save(output_path)
    return output_path
