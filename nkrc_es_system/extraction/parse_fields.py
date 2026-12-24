"""
Heuristic field-extraction from OCR'd text of the three source documents:
  - Minutes of Meeting  -> which publisher/subscription, which labs, prev/this year
  - PO (Purchase Order) -> subscription period
  - Invoice             -> vendor, invoice no/date, amount, currency, lab-wise split

OCR text is messy (broken lines, misread characters), so every extractor:
  - is tolerant of noise (loose regexes, multiple fallback patterns)
  - NEVER silently guesses when confidence is low -- it leaves the field
    blank/None and flags it, so the review screen prompts the user to fill
    it in by hand rather than baking in a wrong number.

Nothing here is exact NLP; it's pattern-matching tuned to the layout the
NKRC ES documents use. Extend the regex lists as you see more real samples.
"""
import re

CURRENCY_SYMBOLS = {
    "USD": ["USD", "US$", "$", "US Dollar"],
    "INR": ["INR", "Rs.", "Rs", "₹", "Indian Rs"],
    "EUR": ["EUR", "€", "Euro"],
    "GBP": ["GBP", "£", "Pound"],
}

INSTITUTES = ["CSIR", "DST", "MoES", "MOES"]

DATE_PATTERN = r"(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})"
# Minutes' "Negotiated and Agreed" table writes dates as "15 June 2025", not "15.06.2025"
MONTH_NAME_DATE_PATTERN = r"(\d{1,2}\s+[A-Za-z]+\s+\d{4})"
# Matches amounts with OR without thousands-commas: "44100.00", "44,100.00", "441", etc.
# (the previous version required a comma to capture more than 3 digits, silently
# truncating plain numbers like "44100.00" down to "441")
AMOUNT_PATTERN = r"(\d[\d,]*(?:\.\d{1,2})?)"

_MONTHS = {m.lower(): i for i, m in enumerate(
    ["", "January", "February", "March", "April", "May", "June",
     "July", "August", "September", "October", "November", "December"])}


def _normalize_month_name_date(date_str):
    """'15 June 2025' -> '15.06.2025', to match the DD.MM.YYYY format used
    everywhere else in the app (and on the printed ES document)."""
    m = re.match(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", date_str.strip())
    if not m:
        return date_str
    day, month_name, year = m.groups()
    month_num = _MONTHS.get(month_name.lower())
    if not month_num:
        return date_str
    return f"{int(day):02d}.{month_num:02d}.{year}"


def _find(pattern, text, flags=re.IGNORECASE, group=1):
    m = re.search(pattern, text, flags)
    return m.group(group).strip() if m else None


def _find_all(pattern, text, flags=re.IGNORECASE):
    return [m.group(0).strip() for m in re.finditer(pattern, text, flags)]


def detect_currency(text):
    for code, tokens in CURRENCY_SYMBOLS.items():
        for tok in tokens:
            if tok.lower() in text.lower():
                return code
    return None


def parse_invoice(text):
    """Extract vendor, invoice no/date, currency, GST%, exchange rate, and
    per-institute lab-count/amount breakdown from invoice OCR text."""
    result = {
        "vendor_name": None,
        "invoice_no": None,
        "invoice_date": None,
        "currency": None,
        "gst_percent": None,
        "exchange_rate": None,
        "lab_breakdown": [],   # [{institute, no_of_instt, amount}]
        "total_amount": None,
        "budget_heads": {},    # {institute: budget_head_code}
        "confidence_notes": [],
    }

    # Vendor: "M/s <Name>" -- capture the whole line (company names routinely contain
    # periods, e.g. "Pvt. Ltd."), then trim only a trailing keyword like "Invoice"/"GST"
    # if OCR ran it onto the same line.
    vendor = _find(r"M/s\.?\s+([^\n]{3,90})", text)
    if vendor:
        vendor = re.split(r"\s{2,}|(?:\bInvoice\b|\bGST\b|\bTAX\b)", vendor)[0]
        result["vendor_name"] = "M/s " + vendor.strip(" .,")
    else:
        result["confidence_notes"].append("Vendor name (M/s ...) not confidently found -- please enter manually.")

    # Invoice number: near the word "Invoice"
    inv_no = _find(r"Invoice\s*(?:No\.?|Number|#)\s*[:\-]?\s*([A-Za-z0-9/\-]{4,30})", text)
    result["invoice_no"] = inv_no

    # Invoice date: a date near "Invoice" and "Date"
    inv_date = _find(r"(?:Invoice\s*Date|Dated|Date)\s*[:\-]?\s*" + DATE_PATTERN, text)
    if not inv_date:
        # fallback: first date-like token in the text
        dates = _find_all(DATE_PATTERN, text)
        inv_date = dates[0] if dates else None
    result["invoice_date"] = inv_date

    # Currency
    result["currency"] = detect_currency(text)
    if not result["currency"]:
        result["confidence_notes"].append("Currency not detected -- please select manually.")

    # GST %
    gst = _find(r"GST\s*@?\s*(\d{1,2})\s*%", text)
    result["gst_percent"] = float(gst) if gst else None

    # Exchange rate: "Rs. 86.45 per USD" pattern
    ex_rate = _find(r"Rs\.?\s*([\d]+(?:\.\d+)?)\s*per\s*USD", text)
    result["exchange_rate"] = float(ex_rate) if ex_rate else None

    # Per-institute lab breakdown: lines like "CSIR- 42+1 #   44,100.00   P-07108"
    for inst in ["CSIR", "DST", "MoES"]:
        pattern = inst + r"[\-\s]+(\d+(?:\+\d+)?)\s*#?.{0,60}?" + AMOUNT_PATTERN
        m = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
        if m:
            result["lab_breakdown"].append({
                "institute": inst,
                "no_of_instt": m.group(1),
                "amount": m.group(2),
            })

    # Budget head codes: "P-07108", "P-90807 (DST)", "P-90807 (MoES)"
    for m in re.finditer(r"(P-\d{4,6}(?:\s*\([A-Za-z]+\))?)", text):
        code = m.group(1)
        for inst in ["CSIR", "DST", "MoES"]:
            if inst.lower() in code.lower():
                result["budget_heads"][inst] = code
        if "(" not in code and "CSIR" not in result["budget_heads"]:
            result["budget_heads"].setdefault("CSIR", code)

    # Total amount: number after the word TOTAL
    total = _find(r"TOTAL\s*[:\-]?\s*" + AMOUNT_PATTERN, text)
    result["total_amount"] = total

    if not result["lab_breakdown"]:
        result["confidence_notes"].append(
            "Could not confidently detect per-institute lab counts/amounts -- please fill the breakdown table manually."
        )

    return result


def parse_po(text):
    """Extract PO number, PO date, and subscription period from PO OCR text."""
    result = {
        "po_no": None,
        "po_date": None,
        "subscription_start": None,
        "subscription_end": None,
        "confidence_notes": [],
    }

    po_no = _find(r"P\.?O\.?\s*(?:No\.?|Number)\s*[:\-]?\s*([A-Za-z0-9/\-]{3,30})", text)
    result["po_no"] = po_no

    po_date = _find(r"P\.?O\.?\s*Date\s*[:\-]?\s*" + DATE_PATTERN, text)
    result["po_date"] = po_date

    period_connector = r"\s*(?:to|-|–|till|until)\s*"

    # First, try to anchor the search near an actual "period/validity/subscription"
    # keyword -- this avoids accidentally grabbing an unrelated pair of dates
    # elsewhere in the PO (e.g. the PO's own issue-date field).
    period = None
    kw_match = re.search(
        r"(?:subscription\s*period|period\s*of\s*subscription|validity|duration)"
        r"[^\d]{0,40}" + DATE_PATTERN + period_connector + DATE_PATTERN,
        text, re.IGNORECASE | re.DOTALL
    )
    if kw_match:
        period = kw_match

    # Fall back to any "<date> to/-/till <date>" pair anywhere in the document.
    if not period:
        period = re.search(DATE_PATTERN + period_connector + DATE_PATTERN, text, re.IGNORECASE)

    if period:
        result["subscription_start"] = period.group(1)
        result["subscription_end"] = period.group(2)
    else:
        # Last resort: if exactly two distinct dates appear anywhere in the whole
        # document, assume the first is the start and the second is the end.
        dates = _find_all(DATE_PATTERN, text)
        unique_dates = list(dict.fromkeys(dates))  # dedupe, keep order
        if len(unique_dates) == 2:
            result["subscription_start"], result["subscription_end"] = unique_dates
            result["confidence_notes"].append(
                "Subscription period guessed from the only two dates found in the PO -- please verify this is correct."
            )
        else:
            result["confidence_notes"].append("Subscription period not confidently found -- please enter start/end dates manually.")

    return result


def parse_minutes(page_texts, publisher_hint=None):
    """Extract the Minutes reference (page/serial no.) and, if possible,
    which labs/institutes want the subscription, for the given publisher.

    page_texts: list[str], one entry per PDF page (NOT the whole document as
    one string) -- this lets us report the actual PDF page number where the
    publisher was found. Trying to regex-match a printed "Pg. X" label in the
    text (the old approach) essentially never worked, since real Minutes
    documents don't usually print their own page number inline near each
    agenda item -- the actual PDF page index is the only reliable source.
    """
    result = {
        "ref_document": "NKRC NC Minutes (Main)",
        "page_no": None,
        "sr_no": None,
        "labs_mentioned": [],
        "prev_year_note": None,
        "this_year_note": None,
        "confidence_notes": [],
    }

    if isinstance(page_texts, str):
        page_texts = [page_texts]  # tolerate being passed a single string

    full_text = "\n".join(page_texts)

    for inst in INSTITUTES:
        if inst.lower() in full_text.lower():
            result["labs_mentioned"].append("MoES" if inst.upper() == "MOES" else inst)
    result["labs_mentioned"] = sorted(set(result["labs_mentioned"]))

    if publisher_hint:
        found_page = None
        found_text = None
        for page_no, page_text in enumerate(page_texts, start=1):
            if publisher_hint.lower() in page_text.lower():
                found_page = page_no
                found_text = page_text
                break  # first match; a specific enough publisher name is usually unique

        if found_page:
            result["page_no"] = str(found_page)
            sr = _find(r"Sr\.?\s*No\.?\s*[:\-]?\s*([IVXLCDM\d]+)", found_text)
            result["sr_no"] = sr

            idx = found_text.lower().find(publisher_hint.lower())
            window = found_text[max(0, idx - 200): idx + 400]
            prev = re.search(r"(previous year|last year|" + r"20\d{2}[\-/]20?\d{2}).{0,80}", window, re.IGNORECASE)
            if prev:
                result["prev_year_note"] = prev.group(0).strip()
        else:
            result["confidence_notes"].append(
                f"Couldn't find \"{publisher_hint}\" verbatim anywhere in the Minutes text -- "
                f"OCR may have misread the name, or it may be worded differently there. "
                f"Please check the page/Sr. No. manually."
            )
    else:
        result["confidence_notes"].append(
            "No publisher name given, so the Minutes page/Sr. No. couldn't be searched for -- "
            "enter it manually, or go back and fill in the Publisher field first."
        )

    return result


SECTION_HEADING_PATTERN = re.compile(r"(?:\A|\n)\s*([IVXLCDM]+)\.\s+([A-Z][^\n]{1,90})\n")


DATABASE_HEADING_PATTERN = re.compile(r"\(\s*Databases?\s*(?:/\s*Standards?\s*)?\s*\)", re.IGNORECASE)


def _is_under_database_heading(text, window_start):
    """Some Minutes documents group resources under category headings like
    'List of Lab Level e-resources for SY 2026 - (Databases):' or
    '(Databases/Standards)'. Anything listed under such a heading should use
    budget head P-07108 regardless of which institute it's for -- this scans
    backward from where the publisher's own section starts to find the
    nearest preceding category heading, and checks whether it says
    'Databases'."""
    preceding_text = text[:window_start]
    matches = list(DATABASE_HEADING_PATTERN.finditer(preceding_text))
    if not matches:
        return False
    # Only counts if this is the NEAREST preceding category-style heading --
    # if a different (non-database) category heading comes after the last
    # database one but before our section, we're no longer under it.
    last_db_heading_pos = matches[-1].start()
    other_category_pattern = re.compile(r"List of Lab Level.{0,60}?\(", re.IGNORECASE)
    other_matches = [m for m in other_category_pattern.finditer(preceding_text) if m.start() > last_db_heading_pos]
    return len(other_matches) == 0


def _locate_publisher_section(text, publisher_hint):
    """Finds the Roman-numeral-headed section for this publisher (e.g.
    'XIV. Grammarly'), and returns (window_text, found_heading, window_start)
    -- window runs from that heading to the start of the NEXT such heading,
    or to the end of the text if it's the last one. Falls back to a
    fixed-size window around the first plain-text mention of the publisher
    if no heading matches (some Minutes don't use Roman-numeral section
    headings)."""
    headings = list(SECTION_HEADING_PATTERN.finditer(text))
    if publisher_hint:
        for i, h in enumerate(headings):
            if publisher_hint.lower() in h.group(2).lower():
                start = h.start()
                end = headings[i + 1].start() if i + 1 < len(headings) else len(text)
                return text[start:end], True, start

    # Fallback: no matching heading found -- just a SMALL window around the
    # first plain mention of the publisher name. Kept deliberately tight
    # (not a generous window) because without a heading to bound it, a wide
    # window risks bleeding into the NEXT publisher's data entirely.
    if publisher_hint:
        idx = text.lower().find(publisher_hint.lower())
        if idx != -1:
            start = max(0, idx - 50)
            return text[start: idx + 900], False, start

    return text, False, 0


def parse_negotiated_pricing_table(text, publisher_hint=None):
    """
    Real Minutes documents describe each publisher's pricing as THREE
    side-by-side blocks: Paid Price (last year) | Quoted Price (this year,
    pre-negotiation) | Negotiated and Agreed (final, this year). Two hard
    problems in practice:

    1. Only SOME table styles literally print the words "Negotiated and
       Agreed" (typically single-institute Standards/BIS renewal tables).
       Multi-institute consortium tables (Grammarly, Clarivate, ASTM, etc --
       the ones this app actually needs) usually DON'T print that heading at
       all, just three unlabeled blocks.
    2. When a 3-column PDF layout is converted to plain text, the columns
       routinely get interleaved in an unpredictable order -- not cleanly
       column-by-column, not cleanly row-by-row.

    The one reliable rule, verified against real extracted text: whichever
    institute count / per-user price / subscription period appears LAST
    within a publisher's section is the negotiated (final) one -- the
    rightmost column's content still ultimately comes out after the earlier
    two, however scrambled the order in between.

    Returns None if no institute counts could be found at all for this
    publisher (so callers can safely fall back to other extraction methods).
    """
    window, found_heading, window_start = _locate_publisher_section(text, publisher_hint)

    result = {
        "found": False,
        "found_via_heading": found_heading,
        "total_price": None,
        "users_per_institute": None,
        "price_per_user": None,
        "subscription_start": None,
        "subscription_end": None,
        "institute_counts": {},   # {"CSIR": 41, "DST": 23, "MoES": 11} -- last-occurring (negotiated) values
        "computed_lab_breakdown": [],  # [{"institute","no_of_instt","amount"}] -- amount = count * users * price_per_user
        "confidence_notes": [],
        "subscription_mode": None,  # "consortium" (CSIR/DST/MoES counts) or "single_lab" (one named CSIR lab)
        # If this publisher falls under a "(Databases)"-style category heading in the
        # Minutes, budget head is P-07108 regardless of institute -- see _is_under_database_heading().
        "budget_head_override": "P-07108" if _is_under_database_heading(text, window_start) else None,
    }

    # Total price: last standalone "USD <amount>" (or "Rs/INR <amount>") that
    # ISN'T a per-user price. Computed early since both subscription modes
    # below need it. (Checking the "per user" exclusion in Python, not via a
    # regex lookahead, to avoid a backtracking bug where the lookahead caused
    # the amount itself to get truncated, e.g. "5.25" wrongly matching as "5.2".)
    total_matches = []
    for m in re.finditer(r"(?:USD|Rs\.?|INR)\s*" + AMOUNT_PATTERN, window, re.IGNORECASE):
        tail = window[m.end():m.end() + 20]
        if not re.match(r"\s*per\s*user", tail, re.IGNORECASE):
            total_matches.append(m)
    if total_matches:
        result["total_price"] = float(total_matches[-1].group(1).replace(",", ""))

    # MODE 1: consortium-wide subscription -- bare "CSIR: NN" / "DST: NN" /
    # "MoES: NN" counts (Grammarly, Clarivate, CAS, iThenticate, Scopus style).
    # Take the LAST match for each institute in the section.
    for inst in ["CSIR", "DST", "MoES"]:
        matches = _find_all(inst + r"\s*:?\s*(\d+)", window)
        if matches:
            last_match = re.search(r"(\d+)", matches[-1])
            if last_match:
                result["institute_counts"][inst] = int(last_match.group(1))

    if result["institute_counts"]:
        result["found"] = True
        result["subscription_mode"] = "consortium"

    # MODE 2: single-lab subscription -- "Paid Institutes: CSIR-NEIST",
    # "Paid Institute: CSIR-NAL", etc. This is actually the MORE common
    # pattern in practice (ACI, SAE, Indian Standards, Reaxys, AACR,
    # Rockefeller, ASPET, Wiley Current Protocols, and most Section XXIII/XXIV
    # "Lab Level Resources" entries are all single-lab, not consortium-wide).
    # No count to multiply -- the Total Price found above IS this one lab's
    # full negotiated amount. Take the LAST lab code mentioned (negotiated
    # column), same "last occurrence wins" rule as everywhere else.
    if not result["institute_counts"]:
        lab_matches = _find_all(r"CSIR[\s-]+([A-Z]{2,10})\b", window)
        if lab_matches:
            lab_code_match = re.search(r"CSIR[\s-]+([A-Z]{2,10})", lab_matches[-1])
            if lab_code_match and result["total_price"]:
                lab_code = lab_code_match.group(1)
                result["found"] = True
                result["subscription_mode"] = "single_lab"
                result["single_lab_code"] = lab_code
                result["computed_lab_breakdown"] = [{
                    "institute": "CSIR",
                    "no_of_instt": f"1 ({lab_code})",
                    "amount": result["total_price"],
                }]

    if not result["found"]:
        return None  # nothing usable found for this publisher at all

    # Users-per-institute and price-per-user: also take the last occurrence.
    users_matches = _find_all(r"\d+\s*users?\s*per\s*institute", window)
    if users_matches:
        n = re.search(r"\d+", users_matches[-1])
        result["users_per_institute"] = int(n.group()) if n else None

    ppu_matches = _find_all(r"(?:Pricing|Price)\s*:?\s*USD\s*[\d.]+\s*per\s*user", window)
    if ppu_matches:
        n = re.search(r"[\d.]+", ppu_matches[-1])
        result["price_per_user"] = float(n.group()) if n else None

    # Alternative pricing pattern (Clarivate/ASTM-style): a flat "Per
    # Institute unit price: USD X" instead of Grammarly's users x per-user
    # structure. Also take the last occurrence.
    unit_price_matches = _find_all(r"Per\s+Institute\s+unit\s+price\s*:?\s*USD\s*" + AMOUNT_PATTERN, window)
    if unit_price_matches:
        n = re.search(AMOUNT_PATTERN, unit_price_matches[-1])
        result["per_institute_unit_price"] = float(n.group(1).replace(",", "")) if n else None
    else:
        result["per_institute_unit_price"] = None

    # Subscription period: last DD-Month-YYYY .. DD-Month-YYYY match (falls
    # back to numeric DD.MM.YYYY style if that's what the document uses).
    period_matches = list(re.finditer(MONTH_NAME_DATE_PATTERN + r"\s*to\s*" + MONTH_NAME_DATE_PATTERN, window, re.IGNORECASE))
    if period_matches:
        last = period_matches[-1]
        result["subscription_start"] = _normalize_month_name_date(last.group(1))
        result["subscription_end"] = _normalize_month_name_date(last.group(2))
    else:
        period_numeric = list(re.finditer(DATE_PATTERN + r"\s*to\s*" + DATE_PATTERN, window))
        if period_numeric:
            last = period_numeric[-1]
            result["subscription_start"] = last.group(1)
            result["subscription_end"] = last.group(2)

    # Compute each institute's dollar amount using whichever pricing pattern
    # this publisher actually uses -- these tables give building blocks
    # rather than a literal per-institute total, and different publishers
    # state the building blocks differently:
    #   Grammarly-style:          count x users-per-institute x price-per-user
    #   Clarivate/ASTM-style:     count x flat per-institute unit price
    # (Single-lab mode already has its one-row breakdown filled in above --
    # there's no count to multiply, the Total Price found IS the amount.)
    if result["subscription_mode"] == "consortium":
        if result["users_per_institute"] and result["price_per_user"]:
            per_institute_cost = result["users_per_institute"] * result["price_per_user"]
        elif result.get("per_institute_unit_price"):
            per_institute_cost = result["per_institute_unit_price"]
        else:
            per_institute_cost = None

        if per_institute_cost:
            computed_total = 0.0
            for inst, count in result["institute_counts"].items():
                amount = round(count * per_institute_cost, 2)
                computed_total += amount
                result["computed_lab_breakdown"].append({
                    "institute": inst, "no_of_instt": str(count), "amount": amount
                })
            if result["total_price"] and abs(computed_total - result["total_price"]) > 0.05:
                result["confidence_notes"].append(
                    f"Computed per-institute amounts (summing to {computed_total:,.2f}) don't quite match "
                    f"the last stated total ({result['total_price']:,.2f}) -- please double-check the breakdown."
                )
        else:
            result["confidence_notes"].append(
                "Found institute counts, but couldn't find a per-institute price (neither "
                "'users per institute' + 'price per user', nor a flat 'Per Institute unit price') to "
                "compute dollar amounts -- please fill the Amount column in manually."
            )

    if not found_heading:
        result["confidence_notes"].append(
            "Couldn't find a numbered section heading for this publisher in the Minutes (e.g. 'XIV. "
            "Grammarly') -- used a text window around the first mention instead, which is less precise. "
            "Double-check these numbers carefully."
        )

    return result


def parse_po_lab_level_table(text):
    """
    Some subscriptions are ordered for a SINGLE lab, not the whole CSIR/DST/MoES
    consortium -- these come with a Purchase Order that already has a clean,
    simple table:
        S.No. | Lab Name | Product Title | Subscription Period | Agreed Price
        1     | CSIR-NAL, Bangalore | BS CUSTOM COLLECTION ... | 28.11.2025 - 27.11.2026 | GBP 7,405.44
                                                            TOTAL | GBP 7,405.44

    This table is far more reliable to parse than hunting through Minutes text
    for a single-lab entry (which often has no dollar figure attached at all,
    just an institute name) -- when a PO has this table, prefer it.

    Returns a dict with a 'rows' list (one entry per lab/institute row found),
    or None if this table format wasn't detected at all (caller should fall
    back to the general parse_po() + Minutes-based extraction instead).
    """
    if not re.search(r"Lab\s*Name", text, re.IGNORECASE) or not re.search(r"Agreed\s*Price", text, re.IGNORECASE):
        return None  # doesn't look like this table format at all

    result = {"found": True, "rows": [], "currency": None, "total_amount": None, "confidence_notes": []}

    period_connector = r"\s*(?:to|-|–|—|till|until)\s*"

    # Each data row starts with an institute-prefixed lab name (optionally after
    # an S.No. column digit), e.g. "1 CSIR- NAL, Bangalore". The subscription
    # period and amount that belong to it often land a few lines further down
    # (real PDF/OCR text extraction frequently splits a single table cell's
    # wrapped text, or even a single date range like "28.11.2025 -" / "27.11.2026",
    # across multiple lines) -- so rather than requiring everything on one line,
    # we take a window of the following lines and search within that combined text.
    lines = text.split("\n")
    inst_pattern = re.compile(r"^\s*(?:\d+\s*[.)]?\s*)?(CSIR|DST|MoES|MOES)[\s\-]+([A-Z]{2,15}(?:,\s*[A-Za-z]+)?)", re.IGNORECASE)

    match_line_indices = [i for i, line in enumerate(lines) if inst_pattern.match(line)]

    for idx, line_no in enumerate(match_line_indices):
        m = inst_pattern.match(lines[line_no])
        institute = "MoES" if m.group(1).upper() == "MOES" else m.group(1).upper()
        lab_name = m.group(2).strip(" ,.")

        window_end = match_line_indices[idx + 1] if idx + 1 < len(match_line_indices) else min(line_no + 12, len(lines))
        window_text = " ".join(lines[line_no:window_end])

        row = {"institute": institute, "lab_name": lab_name,
               "subscription_start": None, "subscription_end": None, "amount": None, "currency": None}

        period_match = re.search(DATE_PATTERN + period_connector + DATE_PATTERN, window_text)
        if period_match:
            row["subscription_start"] = period_match.group(1)
            row["subscription_end"] = period_match.group(2)

        amount_match = re.search(r"(USD|GBP|EUR|INR|£|\$|€|₹)\s*" + AMOUNT_PATTERN, window_text, re.IGNORECASE)
        if amount_match:
            row["amount"] = float(amount_match.group(2).replace(",", ""))
            for code, tokens in CURRENCY_SYMBOLS.items():
                if amount_match.group(1).upper() in [t.upper() for t in tokens]:
                    row["currency"] = code
                    break

        result["rows"].append(row)

    # Top-level currency: only set if every row agrees (common case is a single
    # currency for the whole PO) -- otherwise leave it None so the caller
    # doesn't silently assume one row's currency applies to all of them.
    row_currencies = {r["currency"] for r in result["rows"] if r["currency"]}
    if len(row_currencies) == 1:
        result["currency"] = row_currencies.pop()
    elif len(row_currencies) == 0:
        result["currency"] = detect_currency(text)
    # else: genuinely mixed currencies across rows -- leave top-level None,
    # each row's own 'currency' field is the reliable source in that case.

    total_match = re.search(r"TOTAL\s*[:\-]?\s*(?:USD|GBP|EUR|INR|£|\$|€|₹)?\s*" + AMOUNT_PATTERN, text, re.IGNORECASE)
    if total_match:
        result["total_amount"] = float(total_match.group(1).replace(",", ""))

    if not result["rows"]:
        result["confidence_notes"].append(
            "Detected a lab-level PO table (found 'Lab Name' / 'Agreed Price' headers) but couldn't "
            "confidently extract the institute, period, and amount from it -- please fill the breakdown "
            "table manually using the PO."
        )

    return result
