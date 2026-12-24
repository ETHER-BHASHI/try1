"""
Generates the NKRC Expenditure Sanction as an Excel workbook (.xlsx),
matching the institute's real reference document cell-for-cell: same merges,
same fonts, and REAL FORMULAS (not hardcoded results) so the sheet
recalculates if a number is edited afterwards.

This replaces the old docx generator as the primary/only output format.
"""
import os
import json
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from generator.num_to_words import amount_in_words

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "config", "institutes.json")

THIN = Side(style="thin")
BORDER_ALL = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

F_HINDI = Font(name="Nirmala UI", size=11, bold=True)
F_BOLD10 = Font(name="Calibri", size=10, bold=True)
F_NORMAL10 = Font(name="Calibri", size=10)
F_BOLD9 = Font(name="Arial", size=9, bold=True)
F_BOLD9_BLUE = Font(name="Arial", size=9, bold=True, color="1F4E79")
F_NORMAL9 = Font(name="Arial", size=9)
F_ITALIC8 = Font(name="Arial", size=8, italic=True)
F_BOLD8 = Font(name="Arial", size=8, bold=True)
F_NORMAL8 = Font(name="Arial", size=8)

CENTER = Alignment(horizontal="center", vertical="center")
CENTER_WRAP = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT_WRAP = Alignment(horizontal="left", vertical="center", wrap_text=True)
MONEY_FMT = "#,##0.00"


def load_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _set(ws, coord, value, font=None, align=None, border=None, number_format=None):
    ws[coord] = value
    if font:
        ws[coord].font = font
    if align:
        ws[coord].alignment = align
    if border:
        ws[coord].border = border
    if number_format:
        ws[coord].number_format = number_format


def _budget_head_for(cfg, institute, row_budget_head, database_override):
    """Priority: a Minutes 'Databases' heading override beats everything;
    otherwise CSIR gets its project-code + P-07108 combo; otherwise whatever
    was extracted/entered for this row; otherwise the institute's plain default."""
    if database_override:
        return database_override
    inst_cfg = cfg["institutes"].get(institute, {})
    if institute == "CSIR" and inst_cfg.get("project_code"):
        return f"{inst_cfg['project_code']}\n\n{inst_cfg.get('budget_head_prefix', '')}"
    return row_budget_head or inst_cfg.get("budget_head_prefix", "")


def generate_es_workbook(case_data, output_path):
    """
    case_data expected shape (matches the shape app.py already builds for the
    docx generator, plus a few new fields):
      year, financial_year, vendor_name, publisher_name,
      es_number, es_date, eoffice_comp_no, eoffice_classification,
      minutes_ref: {doc, page, sr_no},
      invoice_no, invoice_date, subscription_period, currency, gst_percent, exchange_rate,
      lab_rows: [{institute, no_of_instt, amount, budget_head}]  -- ALL institutes (funded + frozen)
      funded_institutes: [...], frozen_institutes: [...],
      custom_clauses: {institute: [line, line, ...]},  -- user-edited, one list per funded institute
      gst_mode: "reimbursement" | "reverse_charge"  (falls back to the older
                "gst_already_paid_by_vendor" boolean if gst_mode isn't set),
      prepared_by_name, prepared_by_title,
      database_heading_override: "P-07108" or None,
      extra_notes: str
    """
    cfg = load_config()
    wb = Workbook()
    ws = wb.active
    ws.title = "ES"

    for col, w in {"A": 5, "B": 13, "C": 13.3, "D": 11.1, "E": 12.7, "F": 13.9, "G": 12.7}.items():
        ws.column_dimensions[col].width = w

    issuing = cfg["issuing_office"]
    funded = case_data.get("funded_institutes", [])
    frozen = case_data.get("frozen_institutes", [])
    currency = case_data.get("currency", "USD")
    exchange_rate = case_data.get("exchange_rate")
    gst_percent = case_data.get("gst_percent", 18)
    gst_mode = case_data.get("gst_mode") or ("reimbursement" if case_data.get("gst_already_paid_by_vendor") else "none")
    db_override = case_data.get("database_heading_override")

    # ---- Row 1-2: eOffice header ----
    _set(ws, "A1", f"eOffice: E.Comp. No. {case_data.get('eoffice_comp_no', '')}", font=F_BOLD10, border=BORDER_ALL)
    ws.merge_cells("A1:B1")
    _set(ws, "F1", f"NKRC-{'-'.join(funded)} {case_data.get('year', '')}", font=F_BOLD10, align=CENTER, border=BORDER_ALL)
    _set(ws, "G1", case_data.get("eoffice_classification", ""), font=F_BOLD10, align=CENTER, border=BORDER_ALL)
    ref = case_data.get("minutes_ref", {})
    _set(ws, "F2", "NC Minutes Ref.", font=F_NORMAL9)
    _set(ws, "G2", f"{ref.get('page', '')}/{ref.get('sr_no', '')}", font=F_NORMAL9)

    # ---- Rows 3-7: letterhead ----
    _set(ws, "A3", issuing["name_hindi"], font=F_HINDI, align=CENTER)
    ws.merge_cells("A3:G3")
    _set(ws, "A4", issuing["name_english"], font=F_BOLD10, align=CENTER)
    ws.merge_cells("A4:G4")
    r = 5
    for line in issuing["address_lines"]:
        _set(ws, f"A{r}", line, font=F_NORMAL9, align=CENTER)
        ws.merge_cells(f"A{r}:G{r}")
        r += 1
    _set(ws, f"A{r}", cfg["consortium_name"], font=F_BOLD10, align=CENTER)
    ws.merge_cells(f"A{r}:G{r}")
    r += 2

    # ---- No. / Date ----
    _set(ws, f"A{r}", case_data.get("es_number", ""), font=F_NORMAL10)
    ws.merge_cells(f"A{r}:C{r}")
    _set(ws, f"F{r}", f"Dated: {case_data.get('es_date', '')}", font=F_NORMAL10)
    ws.merge_cells(f"F{r}:G{r}")
    r += 2

    # ---- Subject ----
    subject = (f"Sub: NKRC- Expenditure Sanction: {case_data['vendor_name']} - "
               f"{case_data['publisher_name']} for Subscription Year {case_data['year']}")
    _set(ws, f"A{r}", subject, font=F_BOLD9, align=LEFT_WRAP)
    ws.merge_cells(f"A{r}:G{r}")
    ws.row_dimensions[r].height = 30
    r += 2

    _set(ws, f"A{r}", f"Below placed invoice of {case_data['year']} for payment during the "
                       f"financial year {case_data.get('financial_year', '')}:", font=F_NORMAL9)
    ws.merge_cells(f"A{r}:G{r}")
    r += 1
    _set(ws, f"A{r}", f"Ref: {ref.get('doc', 'NKRC NC Minutes (Main)')}, Pg- {ref.get('page', '')}, "
                       f"Sr No: {ref.get('sr_no', '')}", font=F_NORMAL9)
    ws.merge_cells(f"A{r}:G{r}")
    r += 2

    # ---- Table 1: invoice summary across ALL institutes (active + frozen) ----
    header_row = r
    for i, h in enumerate(["S No.", "Name of the Publisher(s)", "Invoice No. & Date",
                            "Subscription Period", "No. of Instt.",
                            f"Amount {currency} (without GST)", "Budget Head"]):
        _set(ws, f"{get_column_letter(i + 1)}{header_row}", h, font=F_BOLD8, align=CENTER_WRAP, border=BORDER_ALL)

    lab_rows = case_data.get("lab_rows", [])
    n_rows = max(len(lab_rows), 1)
    data_start = header_row + 1
    data_end = data_start + n_rows - 1

    if n_rows > 1:
        for col in ("A", "B", "C", "D"):
            ws.merge_cells(f"{col}{data_start}:{col}{data_end}")
    _set(ws, f"A{data_start}", 1, font=F_NORMAL8, align=CENTER_WRAP, border=BORDER_ALL)
    _set(ws, f"B{data_start}", case_data["publisher_name"], font=F_NORMAL8, align=LEFT_WRAP, border=BORDER_ALL)
    _set(ws, f"C{data_start}", f"{case_data.get('invoice_no', '')}\n{case_data.get('invoice_date', '')}",
         font=F_NORMAL8, align=CENTER_WRAP, border=BORDER_ALL)
    _set(ws, f"D{data_start}", case_data.get("subscription_period", ""), font=F_NORMAL8, align=CENTER_WRAP, border=BORDER_ALL)
    for col in ("A", "B", "C", "D"):
        for rr in range(data_start, data_end + 1):
            ws[f"{col}{rr}"].border = BORDER_ALL

    lab_row_of = {}  # institute -> its row number in Table 1, for formula references later
    for idx, row in enumerate(lab_rows):
        rr = data_start + idx
        inst = row["institute"]
        inst_cfg = cfg["institutes"].get(inst, {})
        count_text = f"{inst}- {row['no_of_instt']} {inst_cfg.get('lab_count_suffix', '')}".strip()
        _set(ws, f"E{rr}", count_text, font=F_NORMAL8, align=CENTER_WRAP, border=BORDER_ALL)
        amt = float(str(row["amount"]).replace(",", ""))
        _set(ws, f"F{rr}", amt, font=F_NORMAL8, align=CENTER_WRAP, border=BORDER_ALL, number_format=MONEY_FMT)
        bh = _budget_head_for(cfg, inst, row.get("budget_head"), db_override)
        _set(ws, f"G{rr}", bh, font=F_NORMAL8, align=CENTER_WRAP, border=BORDER_ALL)
        lab_row_of[inst] = rr

    total_row = data_end + 1
    _set(ws, f"A{total_row}", "TOTAL", font=F_BOLD8, align=CENTER, border=BORDER_ALL)
    for col in ("B", "C", "D", "G"):
        ws[f"{col}{total_row}"].border = BORDER_ALL
    _set(ws, f"E{total_row}", "", border=BORDER_ALL)
    _set(ws, f"F{total_row}", f"=SUM(F{data_start}:F{data_end})", font=F_BOLD8, align=CENTER_WRAP,
         border=BORDER_ALL, number_format=MONEY_FMT)
    r = total_row + 2

    # ---- Frozen-institute footnote ----
    if frozen:
        parts = []
        for finst in frozen:
            finst_cfg = cfg["institutes"].get(finst, {})
            bh = next((rw.get("budget_head") for rw in lab_rows if rw["institute"] == finst),
                      finst_cfg.get("budget_head_prefix", ""))
            parts.append(finst_cfg.get("separate_processing_note", "").format(budget_head=bh, year=case_data.get("year", "")))
        _set(ws, f"A{r}", "# " + " ".join(parts), font=F_ITALIC8, align=LEFT_WRAP)
        ws.merge_cells(f"A{r}:G{r}")
        r += 2

    # ---- Payment Plan table(s) -- one per FUNDED institute, math computed here ----
    summary_rows = []

    for inst in funded:
        row = next((rw for rw in lab_rows if rw["institute"] == inst), None)
        if not row:
            continue
        inst_cfg = cfg["institutes"].get(inst, {})

        _set(ws, f"A{r}", f"Payment Plan for {inst} Part", font=F_BOLD9_BLUE)
        ws.merge_cells(f"A{r}:C{r}")
        r += 1

        header2 = r
        inr_header = f"Amount (\u20b9) @ Rs. {exchange_rate}/- per {currency}" if exchange_rate else "Amount (\u20b9)"
        for i, h in enumerate(["S No.", "No. of Instt.", "", f"Amount {currency}", inr_header, "Payment to", "Budget Head"]):
            _set(ws, f"{get_column_letter(i + 1)}{header2}", h, font=F_BOLD8, align=CENTER_WRAP, border=BORDER_ALL)
        r += 1

        main_row, gst_row, tot_row = r, r + 1, r + 2
        ws.merge_cells(f"A{main_row}:A{gst_row}")
        ws.merge_cells(f"B{main_row}:B{gst_row}")

        _set(ws, f"A{main_row}", 1, font=F_NORMAL8, align=CENTER_WRAP, border=BORDER_ALL)
        count_text = f"{inst}- {row['no_of_instt']} {inst_cfg.get('lab_count_suffix', '')}".strip()
        _set(ws, f"B{main_row}", count_text, font=F_NORMAL8, align=CENTER_WRAP, border=BORDER_ALL)
        _set(ws, f"C{main_row}", "Main", font=F_NORMAL8, align=CENTER_WRAP, border=BORDER_ALL)

        src_row = lab_row_of[inst]
        _set(ws, f"D{main_row}", f"=F{src_row}", font=F_NORMAL8, align=CENTER_WRAP, border=BORDER_ALL, number_format=MONEY_FMT)
        if exchange_rate:
            _set(ws, f"E{main_row}", f"=D{main_row}*{exchange_rate}", font=F_NORMAL8, align=CENTER_WRAP, border=BORDER_ALL, number_format=MONEY_FMT)
        else:
            ws[f"E{main_row}"].border = BORDER_ALL
        _set(ws, f"F{main_row}", f"=B{data_start}", font=F_NORMAL8, align=CENTER_WRAP, border=BORDER_ALL)
        bh = _budget_head_for(cfg, inst, row.get("budget_head"), db_override)
        _set(ws, f"G{main_row}", bh, font=F_NORMAL8, align=CENTER_WRAP, border=BORDER_ALL)
        ws.merge_cells(f"G{main_row}:G{gst_row}")

        for col in ("A", "B"):
            ws[f"{col}{gst_row}"].border = BORDER_ALL
        _set(ws, f"C{gst_row}", f"*GST @ {gst_percent}%", font=F_NORMAL8, align=CENTER_WRAP, border=BORDER_ALL)
        _set(ws, f"D{gst_row}", f"=D{main_row}*{gst_percent}%", font=F_NORMAL8, align=CENTER_WRAP, border=BORDER_ALL, number_format=MONEY_FMT)
        if exchange_rate:
            _set(ws, f"E{gst_row}", f"=D{gst_row}*{exchange_rate}", font=F_NORMAL8, align=CENTER_WRAP, border=BORDER_ALL, number_format=MONEY_FMT)
        else:
            ws[f"E{gst_row}"].border = BORDER_ALL
        gst_payee = "Indian Tax Authority" if gst_mode == "reverse_charge" else "Indian Tax Authority (via vendor)"
        _set(ws, f"F{gst_row}", gst_payee, font=F_NORMAL8, align=CENTER_WRAP, border=BORDER_ALL)

        _set(ws, f"A{tot_row}", "TOTAL", font=F_BOLD8, align=CENTER, border=BORDER_ALL)
        for col in ("B", "C", "F", "G"):
            ws[f"{col}{tot_row}"].border = BORDER_ALL
        _set(ws, f"D{tot_row}", f"=SUM(D{main_row}:D{gst_row})", font=F_BOLD8, align=CENTER_WRAP, border=BORDER_ALL, number_format=MONEY_FMT)
        _set(ws, f"E{tot_row}", f"=SUM(E{main_row}:E{gst_row})", font=F_BOLD8, align=CENTER_WRAP, border=BORDER_ALL, number_format=MONEY_FMT)

        main_amount = float(str(row["amount"]).replace(",", ""))
        gst_amount = round(main_amount * (gst_percent / 100.0), 2)
        total_amt = round(main_amount + gst_amount, 2)
        inr_total = round(total_amt * exchange_rate, 2) if exchange_rate else 0
        summary_rows.append({"institute": inst, "total_row": tot_row, "budget_head": bh,
                              "total_amt": total_amt, "inr_total": inr_total})
        r = tot_row + 2

    # ---- Institute-wise Total Payment summary (only if more than one funded institute) ----
    if len(funded) > 1:
        _set(ws, f"A{r}", "Institute-wise Total Payment", font=F_BOLD9)
        ws.merge_cells(f"A{r}:D{r}")
        r += 1
        for i, h in enumerate(["Institute", f"Amount {currency} (with GST)", "Amount (\u20b9)", "Budget Head"]):
            _set(ws, f"{get_column_letter(i + 1)}{r}", h, font=F_BOLD8, align=CENTER_WRAP, border=BORDER_ALL)
        r += 1
        sum_start = r
        for info in summary_rows:
            _set(ws, f"A{r}", info["institute"], font=F_NORMAL8, border=BORDER_ALL)
            _set(ws, f"B{r}", f"=D{info['total_row']}", font=F_NORMAL8, border=BORDER_ALL, number_format=MONEY_FMT)
            _set(ws, f"C{r}", f"=E{info['total_row']}", font=F_NORMAL8, border=BORDER_ALL, number_format=MONEY_FMT)
            _set(ws, f"D{r}", info["budget_head"], font=F_NORMAL8, border=BORDER_ALL)
            r += 1
        sum_end = r - 1
        _set(ws, f"A{r}", "TOTAL", font=F_BOLD8, border=BORDER_ALL)
        _set(ws, f"B{r}", f"=SUM(B{sum_start}:B{sum_end})", font=F_BOLD8, border=BORDER_ALL, number_format=MONEY_FMT)
        _set(ws, f"C{r}", f"=SUM(C{sum_start}:C{sum_end})", font=F_BOLD8, border=BORDER_ALL, number_format=MONEY_FMT)
        ws[f"D{r}"].border = BORDER_ALL
        grand_usd_row = grand_inr_row = r
        grand_usd_col, grand_inr_col = "B", "C"
        r += 2
    else:
        grand_usd_row = summary_rows[0]["total_row"] if summary_rows else None
        grand_inr_row = summary_rows[0]["total_row"] if summary_rows else None
        grand_usd_col, grand_inr_col = "D", "E"

    # ---- GST footnote ----
    if gst_mode == "reverse_charge":
        _set(ws, f"A{r}", "* GST to be paid directly to the Indian Tax Authority under the "
                           "\u2018Reverse Charge Mechanism\u2019.", font=F_ITALIC8, align=LEFT_WRAP)
    else:
        _set(ws, f"A{r}", f"* The GST amount has already been paid by {case_data['vendor_name']} to the Indian "
                           f"Tax Authority, Govt. of India, it has to be reimbursed to {case_data['vendor_name']} "
                           f"- GST payment proof enclosed.", font=F_ITALIC8, align=LEFT_WRAP)
    ws.merge_cells(f"A{r}:G{r}")
    r += 2

    # ---- Proposal paragraph ----
    if gst_mode == "reverse_charge":
        proposal = (f"It is proposed to release the payment in {currency} currency to {case_data['vendor_name']} "
                    f"and applicable GST in Indian Rs.(\u20b9) to the Indian Tax Authority, Govt. of India as "
                    f"mentioned in the payment plan.")
    else:
        proposal = (f"It is proposed to release the total payment including reimbursement of GST to "
                    f"{case_data['vendor_name']} as mentioned in the payment plan.")
    _set(ws, f"A{r}", proposal, font=F_NORMAL9, align=LEFT_WRAP)
    ws.merge_cells(f"A{r}:G{r}")
    r += 2

    # ---- Director approval line ----
    primary_inst_cfg = cfg["institutes"].get(funded[0] if funded else "CSIR", {})
    _set(ws, f"A{r}", primary_inst_cfg.get("director_line", ""), font=F_NORMAL9, align=LEFT_WRAP)
    ws.merge_cells(f"A{r}:G{r}")
    r += 2

    # ---- Amounts in words ----
    if grand_usd_row:
        # Formulas give the live number; words are computed here from the same
        # underlying case_data values (can't read a live formula result at
        # generation time, but the source numbers are identical either way).
        usd_total = sum(info["total_amt"] for info in summary_rows)
        inr_total = sum(info["inr_total"] for info in summary_rows)

        _set(ws, f"A{r}", currency, font=F_NORMAL9)
        _set(ws, f"B{r}", f"={grand_usd_col}{grand_usd_row}", font=F_NORMAL9, number_format=MONEY_FMT)
        _set(ws, f"C{r}", f"({amount_in_words(usd_total, currency)})", font=F_NORMAL9, align=LEFT_WRAP)
        ws.merge_cells(f"C{r}:G{r}")
        r += 1
        _set(ws, f"A{r}", "\u20b9", font=F_NORMAL9)
        _set(ws, f"B{r}", f"={grand_inr_col}{grand_inr_row}", font=F_NORMAL9, number_format=MONEY_FMT)
        _set(ws, f"C{r}", f"({amount_in_words(inr_total, 'INR')})", font=F_NORMAL9, align=LEFT_WRAP)
        ws.merge_cells(f"C{r}:G{r}")
        r += 2

    # ---- Expenditure met from ----
    for inst in funded:
        inst_cfg = cfg["institutes"].get(inst, {})
        line = inst_cfg.get("expenditure_met_from_line", "").format(
            budget_head=inst_cfg.get("budget_head_prefix", ""),
            budget_head_full_description=inst_cfg.get("budget_head_full_description", ""),
            project_title=inst_cfg.get("project_title", ""),
            project_code=inst_cfg.get("project_code", ""),
        )
        _set(ws, f"A{r}", line, font=F_NORMAL9, align=LEFT_WRAP)
        ws.merge_cells(f"A{r}:G{r}")
        r += 1
    r += 1

    # ---- Agreement period line ----
    if case_data.get("subscription_period"):
        _set(ws, f"A{r}", f"The Agreement between {issuing['name_english']} and {case_data['vendor_name']} "
                           f"has been entered for the period of {case_data['subscription_period']}.",
             font=F_NORMAL9, align=LEFT_WRAP)
        ws.merge_cells(f"A{r}:G{r}")
        r += 2

    # ---- Institute-specific clauses ----
    custom_clauses = case_data.get("custom_clauses", {})
    for inst in funded:
        inst_cfg = cfg["institutes"].get(inst, {})
        lines = custom_clauses.get(inst) or inst_cfg.get("standard_clauses", [])
        for line in lines:
            if line and line.strip():
                _set(ws, f"A{r}", line.strip(), font=F_NORMAL9, align=LEFT_WRAP)
                ws.merge_cells(f"A{r}:G{r}")
                r += 1
    r += 1

    if case_data.get("extra_notes"):
        _set(ws, f"A{r}", case_data["extra_notes"], font=F_NORMAL9, align=LEFT_WRAP)
        ws.merge_cells(f"A{r}:G{r}")
        r += 2

    # ---- Submission line ----
    _set(ws, f"A{r}", primary_inst_cfg.get("submission_line", ""), font=F_NORMAL9, align=LEFT_WRAP)
    ws.merge_cells(f"A{r}:G{r}")
    r += 3

    # ---- Signatures ----
    _set(ws, f"F{r}", case_data.get("prepared_by_name", ""), font=F_NORMAL9)
    _set(ws, f"F{r + 1}", case_data.get("prepared_by_title", ""), font=F_NORMAL9)
    r += 3

    _set(ws, f"A{r}", cfg.get("coordinator_name", ""), font=F_NORMAL9)
    r += 1
    _set(ws, f"A{r}", "Coordinator, NKRC", font=F_NORMAL9)
    r += 3

    for sig in primary_inst_cfg.get("signatories", []):
        if sig.get("role") == "coordinator":
            continue  # already printed above with the coordinator's name
        _set(ws, f"A{r}", sig["title"], font=F_NORMAL9)
        r += 3

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    wb.save(output_path)
    return output_path
