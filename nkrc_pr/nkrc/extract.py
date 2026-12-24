"""ES + invoice  ->  pre-filled record.

Pipeline per document:
  1. PyMuPDF reads the PDF.  Text layer present -> use the text.  Scanned -> rasterise pages for a vision model.
  2. Ollama returns JSON that matches a fixed schema (temperature 0).
  3. For invoices that have a text layer a regex pass runs too; it fills any gap and flags disagreements.
  4. Results are merged, matched to the publisher master, and returned with warnings.
Nothing here writes to the database; the web form shows everything for review first.
"""
from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from . import db, ollama_client as oc
from .compute import default_financial_year
from .money import D

# --------------------------------------------------------------------------- PDF reading


def read_pdf(path: Path, max_pages: int = 3, dpi: int = 110, want_images: bool = False) -> dict:
    import pymupdf as fitz
    doc = fitz.open(str(path))
    text = "\n".join(doc[i].get_text("text") for i in range(min(len(doc), 6)))
    scanned = len(re.sub(r"\s+", "", text)) < 80
    images = []
    if scanned or want_images:
        dpi = min(int(dpi), 130)
        for i in range(min(len(doc), max_pages)):
            images.append(doc[i].get_pixmap(dpi=dpi).tobytes("png"))
    n = len(doc)
    doc.close()
    return {"text": text, "scanned": scanned, "images": images, "pages": n}


# --------------------------------------------------------------------------- schemas / prompts
ES_SCHEMA = {
    "type": "object",
    "properties": {
        "es_number": {"type": "string"}, "es_date": {"type": "string"},
        "publisher_name": {"type": "string"}, "invoice_number": {"type": "string"}, "invoice_date": {"type": "string"},
        "currency": {"type": "string"}, "exchange_rate": {"type": "number"}, "gst_rate_percent": {"type": "number"},
        "agreement_period": {"type": "string"},
        "lines": {"type": "array", "items": {"type": "object", "properties": {
            "part": {"type": "string", "enum": ["CSIR", "DST", "MoES"]}, "inst_label": {"type": "string"},
            "period": {"type": "string"}, "amount": {"type": "number"}}, "required": ["part", "amount"]}},
        "payment_main": {"type": "number"}, "payment_gst": {"type": "number"}, "payment_total": {"type": "number"},
        "budget_head": {"type": "string"},
    },
    "required": ["es_number", "invoice_number", "lines"],
}

ES_PROMPT = """You are reading an Expenditure Sanction (ES) note of CSIR-NIScPR / NKRC for a publisher subscription.
Extract these fields exactly as printed; use null/empty when absent. Dates as DD-MM-YYYY. Numbers without commas.
- es_number: the 'No. NKRC/08(NN)/.../ES' reference.   - es_date: 'Dated'.
- publisher_name: the publisher row ('Name of the Publisher(s)').
- invoice_number / invoice_date: from the 'Invoice No. & Date' column.
- currency: ISO code of the sanction amounts (USD, GBP, EUR, INR).
- exchange_rate: the rate in 'Amount (Rs) @ Rs. XX per <currency>' in the Payment Plan.
- gst_rate_percent: from '*GST @ 18%' in the Payment Plan.
- agreement_period: the 'Agreement ... entered for the period of' text.
- lines: EVERY row of the budget table ('No. of Instt.' / amount without GST): part = CSIR if the label starts CSIR,
  DST if DST, MoES if MoES; inst_label e.g. 'CSIR-19' or 'DST-2'; period = that row's subscription period;
  amount = 'Amount (without GST)'. Do NOT include the TOTAL row.
- payment_main / payment_gst / payment_total: the foreign-currency amounts of the Payment Plan (Main, GST, TOTAL).
- budget_head: the CSIR budget head code (like P-07108).
Return JSON only."""

INV_SCHEMA = {
    "type": "object",
    "properties": {
        "invoice_number": {"type": "string"}, "invoice_date": {"type": "string"}, "seller_name": {"type": "string"},
        "seller_address": {"type": "string"}, "currency": {"type": "string"}, "amount_ex_gst": {"type": "number"},
        "amount_inr": {"type": "number"}, "gst_rate_percent": {"type": "number"}, "gst_amount": {"type": "number"},
        "payable_amount": {"type": "number"}, "exchange_rate": {"type": "number"},
        "subscription_from": {"type": "string"}, "subscription_to": {"type": "string"},
        "beneficiary": {"type": "string"}, "bank_name": {"type": "string"}, "bank_address": {"type": "string"},
        "account_no": {"type": "string"}, "ifsc": {"type": "string"}, "swift": {"type": "string"}, "aba": {"type": "string"},
    },
    "required": ["invoice_number", "invoice_date"],
}

INV_PROMPT = """You are reading a publisher's tax invoice / invoice for an e-resource subscription.
Extract the fields exactly as printed (null/empty if absent). Dates as DD-MM-YYYY. Numbers without commas.
- invoice_number, invoice_date, seller_name (who issued it), seller_address.
- currency: the price currency of the subscription line (e.g. USD, GBP; INR if priced only in rupees).
- amount_ex_gst: line value in that currency BEFORE tax (unit rate x qty).   - amount_inr: value in rupees before GST, if shown.
- gst_rate_percent, gst_amount (total GST in rupees or invoice currency), payable_amount (grand total).
- exchange_rate: 'Conversion Rate: INR xx to 1 <currency>' if present.
- subscription_from / subscription_to.
- beneficiary, bank_name, bank_address, account_no, ifsc (Indian banks), swift (BIC), aba (US routing number).
Return JSON only."""

_CELL = {"type": "object", "properties": {"text": {"type": "string"}, "rowspan": {"type": "integer"},
                                          "colspan": {"type": "integer"}}, "required": ["text"]}
_ROWS = {"type": "array", "items": {"type": "array", "items": _CELL}}
ES_TABLES_SCHEMA = {
    "type": "object",
    "properties": {
        "main_table": {"type": "object", "properties": {"rows": _ROWS}, "required": ["rows"]},
        "main_note": {"type": "string"},
        "plans": {"type": "array", "items": {"type": "object", "properties": {
            "title": {"type": "string"}, "part": {"type": "string", "enum": ["CSIR", "DST", "MoES", ""]},
            "rows": _ROWS, "note": {"type": "string"}}, "required": ["title", "rows"]}},
    },
    "required": ["main_table", "plans"],
}

ES_TABLES_PROMPT = """ES-TABLE-COPY. This page is an Expenditure Sanction (ES) note. Copy its TABLES exactly as printed.
Copy character for character: do not calculate, correct, round, translate or re-format anything. Keep Indian digit
grouping (1,91,991.01), symbols (Rs., rupee sign, #, *, %) and spelling exactly as printed.

Return JSON with:
- main_table: the FIRST (top-most) table - normally with the columns S No., Name of the Publisher(s), Invoice No. & Date,
  Subscription Period, No. of Instt., Amount ... (without GST), Budget Head - including its header row and its TOTAL row.
- main_note: the text printed immediately below that table (for example a line starting with '#'). Empty string if none.
- plans: one entry for each table headed 'Payment Plan for <X> Part' (usually only the part being sanctioned):
    title = the heading text exactly as printed, part = CSIR, DST or MoES, rows = the table (header row, Main row,
    GST row, TOTAL row), note = the text line printed immediately below that table (for example the line that
    starts with '*'). Empty string if none.

How to write a table: rows is a list of rows; each row is a list of cells from left to right; each cell is
{"text": "...", "rowspan": 1, "colspan": 1}. A cell that is merged over several rows or columns is written ONCE, in the
first row / first column where it starts, with rowspan / colspan greater than 1; the positions it covers are NOT
written again in the later rows. Use \\n inside text only where the printed cell has separate lines of its own
(such as an invoice number above its date), never for ordinary word wrapping.
Structure example (placeholder text only): a first column merged over two rows is written
[[{"text":"A","rowspan":2,"colspan":1},{"text":"B"}],[{"text":"C"}]].
Return JSON only."""


def extract_es_tables(es_path: Path, doc: dict, cfg: dict, warnings: list):
    """The ES's own tables, for the OM.  Returns (tables|None, how).

    * ES with a text layer  -> read straight from the PDF (exact, typed).
    * Scanned ES            -> (1) picture copy: the ruled tables are found on the page and cropped (exact, no AI);
                               (2) the vision model also types them out (editable); the picture is what prints by default.
    """
    from . import es_tables as est, es_picture
    if not doc["scanned"]:
        try:
            t = est.from_text_layer(es_path)
        except Exception:  # noqa: BLE001
            t = None
        if t and est.has_main(t):
            return t, "text layer"
    pics = []
    if doc["scanned"]:
        try:
            pics = es_picture.crop_tables(es_path, Path(es_path).parent, Path(es_path).stem + "_tbl")
        except Exception as e:  # noqa: BLE001
            warnings.append(f"ES tables: could not cut the tables out of the scan ({e}).")
    typed = None
    ai_warn: list[str] = []
    main_pic0 = next((p for p in pics if p["kind"] == "main"), None)
    res = model = None
    if cfg.get("type_es_tables") or not main_pic0:   # the picture copy is enough; typing it out costs minutes
        res, model = _ollama_extract(doc, ES_TABLES_PROMPT, ES_TABLES_SCHEMA, cfg, ai_warn, "ES tables")
    if res:
        typed = est.normalize(res)
    main_pic = next((p for p in pics if p["kind"] == "main"), None)
    if not main_pic:
        if typed and typed["main"]["rows"]:
            return typed, f"AI ({model})"
        warnings += ai_warn
        warnings.append("ES tables could not be copied automatically - the OM will use the computed tables. "
                        "You can type them into 'ES tables copied into the OM' on this form.")
        return None, None
    tabs = typed or {"main": {"rows": []}, "main_note": "", "plans": []}
    tabs["main"]["image"] = est.rel_path(main_pic["path"])
    plans = tabs.setdefault("plans", [])
    for i, pp in enumerate([p for p in pics if p["kind"] == "plan"]):
        if i < len(plans):
            plans[i]["image"] = est.rel_path(pp["path"])
        else:
            plans.append({"part": "", "title": "", "rows": [], "note": "", "image": est.rel_path(pp["path"])})
    tabs["mode"] = "picture"
    if not typed:
        warnings.append("ES tables: copied as pictures from the scan (no typed version - the vision model was not available).")
    return tabs, "picture copy of the scan" + (f" + typed by AI ({model})" if typed else "")


# --------------------------------------------------------------------------- small parsers
_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def norm_date(s) -> str:
    """Any common date text -> ISO yyyy-mm-dd ('' if it cannot be read)."""
    s = (str(s) if s is not None else "").strip()
    if not s:
        return ""
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.fullmatch(r"(\d{1,2})[./\-\s](\d{1,2})[./\-\s](\d{2,4})", s)
        if m:
            d, mo, y = map(int, m.groups())
        else:
            m = re.fullmatch(r"(\d{1,2})[\s\-]+([A-Za-z]{3})[a-z]*[\s,\-]+(\d{4})", s)
            if not m:
                return ""
            d, y = int(m.group(1)), int(m.group(3))
            mo = _MONTHS.get(m.group(2).lower(), 0)
    if y < 100:
        y += 2000
    try:
        return datetime(y, mo, d).strftime("%Y-%m-%d")
    except ValueError:
        return ""


def _num(v):
    if v in (None, ""):
        return None
    d = D(v)
    return float(d) if d != 0 or str(v).strip() in ("0", "0.0") else None


def es_number_parts(es_number: str) -> dict:
    """NKRC/08(48)/CSIR-LL/2026/ES -> pub_id 48, series CSIR-LL, year 2026."""
    m = re.search(r"\((\d+)\)\s*/\s*([A-Za-z\-]+)\s*/\s*(\d{4})", es_number or "")
    return {"pub_id": int(m.group(1)), "series": m.group(2), "year": int(m.group(3))} if m else {}


def pretty_date_range(a: str, b: str) -> str:
    a, b = norm_date(a), norm_date(b)
    if not (a and b):
        return ""
    f = lambda iso: datetime.strptime(iso, "%Y-%m-%d").strftime("%d.%m.%Y")  # noqa: E731
    return f"{f(a)} to {f(b)}"


def regex_invoice(text: str) -> dict:
    """Deterministic pass for invoices that carry a text layer (works for the BSB Edge style)."""
    out: dict = {}

    def g(pat, flags=re.I):
        m = re.search(pat, text, flags)
        return m.group(1).strip() if m else None

    out["invoice_number"] = g(r"Invoice\s*No\.?\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/]+)")
    out["invoice_date"] = g(r"Invoice\s*Date\s*[:\-]?\s*(\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4})")
    m = re.search(r"Conversion\s*Rate\s*[:\-]?\s*INR\s*([\d.,]+)\s*to\s*1\s*([A-Z]{3})", text, re.I)
    if m:
        out["exchange_rate"] = float(D(m.group(1)))
        out["currency"] = m.group(2).upper()
    m = re.search(r"\b([A-Z]{3})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+(\d{1,2}(?:\.\d+)?)\s+[\d,]+\.\d{2}", text)
    if m and m.group(1) not in ("INR",):
        out["currency"] = out.get("currency") or m.group(1)
        out["amount_ex_gst"] = float(D(m.group(2)))
        out["amount_inr"] = float(D(m.group(3)))
        out["gst_rate_percent"] = float(D(m.group(4)))
    pay = g(r"Payable\s*Amount\s*[:\-]?\s*([\d,]+\.\d{2})")
    if pay:
        out["payable_amount"] = float(D(pay))
    m = re.search(r"Subscription\s*from\s*[:\-]?\s*(\d{1,2}/\d{1,2}/\d{4})\s*to\s*(\d{1,2}/\d{1,2}/\d{4})", text, re.I)
    if m:
        out["subscription_from"], out["subscription_to"] = m.group(1), m.group(2)
    out["beneficiary"] = g(r"Beneficiary\s*:\s*(.+)")
    out["bank_name"] = g(r"(HDFC Bank[^\n]*|ICICI Bank[^\n]*|State Bank[^\n]*|Axis Bank[^\n]*)")
    out["account_no"] = g(r"(?:Current\s*)?Account\s*No\.?\s*[:\-]?\s*(\d{6,})")
    out["ifsc"] = g(r"IFSC\s*Code\s*[:\-]?\s*([A-Z]{4}0[A-Z0-9]{6})")
    m = re.search(r"\n\s*([A-Z][A-Z .&]+(?:PRIVATE|PVT|LIMITED|LTD)[A-Z .]*)\s{3,}", text)
    out["seller_name"] = m.group(1).strip() if m else None
    return {k: v for k, v in out.items() if v not in (None, "")}


# --------------------------------------------------------------------------- orchestration
import time as _time

MAX_CALL_SECONDS = 75      # hard cap per AI call, whatever an old stored setting says
TOTAL_BUDGET_SECONDS = 70  # all AI work for one upload


def _remaining(cfg: dict) -> int:
    dl = cfg.get("_deadline")
    cap = min(int(cfg.get("timeout_seconds", MAX_CALL_SECONDS) or MAX_CALL_SECONDS), MAX_CALL_SECONDS)
    if dl is None:
        return cap
    return max(0, min(cap, int(dl - _time.time())))

def _ollama_extract(doc: dict, prompt: str, schema: dict, cfg: dict, warnings: list, label: str):
    """Returns (json|None, model|None)."""
    try:
        installed = oc.list_models(cfg["url"])
    except oc.OllamaError as e:
        warnings.append(f"{label}: {e}")
        return None, None
    txt_m, vis_m = oc.pick_models(installed, cfg.get("text_model", ""), cfg.get("vision_model", ""))
    t_left = _remaining(cfg)
    if t_left < 8:
        warnings.append(f"{label}: skipped the AI step - the time limit for this upload was used up. Fill the fields by hand.")
        return None, None
    try:
        if doc["scanned"]:
            if not vis_m:
                warnings.append(f"{label}: this PDF is a scan and no vision model is installed in Ollama "
                                f"(try `ollama pull qwen2.5vl:7b`). Fill the fields by hand.")
                return None, None
            res = oc.chat_json(cfg["url"], vis_m, prompt, schema, images=doc["images"][:2], timeout=t_left)
            return res, vis_m
        model = txt_m or vis_m
        if not model:
            warnings.append(f"{label}: no model installed in Ollama.")
            return None, None
        res = oc.chat_json(cfg["url"], model, prompt + "\n\nDOCUMENT TEXT:\n" + doc["text"][:6000], schema,
                           timeout=t_left)
        return res, model
    except oc.OllamaError as e:
        warnings.append(f"{label}: {e}")
        return None, None


def extract_documents(es_path: Path | None, inv_path: Path | None) -> dict:
    cfg = dict(db.get_setting("ollama"))
    cfg["_deadline"] = _time.time() + TOTAL_BUDGET_SECONDS
    warnings: list[str] = []
    raw: dict = {"es": None, "invoice": None, "invoice_regex": None, "es_tables": None}
    models: dict = {}
    texts: dict = {}
    es = inv = None

    if es_path:
        doc = read_pdf(Path(es_path), int(cfg.get("max_scan_pages", 3)), int(cfg.get("scan_dpi", 110)))
        texts["ES"] = doc["text"]
        es, models["ES"] = _ollama_extract(doc, ES_PROMPT, ES_SCHEMA, cfg, warnings, "ES")
        raw["es"] = es
        if es is None and not doc["scanned"]:
            warnings.append("ES: has a text layer but the AI step failed; fields left blank.")
        es_tabs, how = extract_es_tables(Path(es_path), doc, cfg, warnings)
        raw["es_tables"] = es_tabs
        models["ES tables"] = how
    if inv_path:
        doc = read_pdf(Path(inv_path), min(2, int(cfg.get("max_scan_pages", 3))), int(cfg.get("scan_dpi", 110)))
        texts["INVOICE"] = doc["text"]
        rx = regex_invoice(doc["text"]) if not doc["scanned"] else {}
        raw["invoice_regex"] = rx
        if rx.get("invoice_number") and (rx.get("amount_ex_gst") or rx.get("payable_amount")):
            inv, models["INVOICE"] = None, "text layer (no AI needed)"
        else:
            inv, models["INVOICE"] = _ollama_extract(doc, INV_PROMPT, INV_SCHEMA, cfg, warnings, "Invoice")
        raw["invoice"] = inv
        if rx:
            inv = {**(inv or {}), **{k: v for k, v in rx.items() if (inv or {}).get(k) in (None, "")}}
            if raw["invoice"] and rx.get("invoice_number") and raw["invoice"].get("invoice_number") not in (None, "", rx["invoice_number"]):
                warnings.append(f"Invoice number: AI read '{raw['invoice']['invoice_number']}' but the text layer says "
                                f"'{rx['invoice_number']}' - using the text layer.")
                inv["invoice_number"] = rx["invoice_number"]
            if not raw["invoice"] and not models.get("INVOICE", "").startswith("text layer"):
                warnings.append("Invoice: filled from the PDF text layer without AI (AI unavailable or too slow).")
    result = build_prefill(es or {}, inv or {}, warnings)
    result["record"]["es_tables"] = raw.get("es_tables")
    result.update({"raw": raw, "models": models, "texts": texts, "warnings": warnings})
    return result


def build_prefill(es: dict, inv: dict, warnings: list[str]) -> dict:
    """Merge the two documents into form fields + ES lines (+ which source supplied what)."""
    src: dict[str, str] = {}
    rec: dict = {}

    def put(field, value, source):
        if value not in (None, "", []):
            rec[field] = value
            src[field] = source

    num = es_number_parts(es.get("es_number") or "")
    put("es_number", (es.get("es_number") or "").strip(), "ES")
    put("es_date", norm_date(es.get("es_date")), "ES")
    if num.get("year"):
        put("year", num["year"], "ES")
    if num.get("series"):
        put("series", num["series"], "ES")

    pub = db.find_publisher(name=es.get("publisher_name") or inv.get("seller_name") or inv.get("beneficiary"),
                            pub_id=num.get("pub_id"))
    if not pub and inv.get("beneficiary"):
        pub = db.find_publisher(name=inv["beneficiary"])
    if pub:
        src["pub_id"] = "ES number" if num.get("pub_id") == pub["pub_id"] else "name match"
        rec["pub_id"] = pub["pub_id"]
        if es.get("publisher_name") and num.get("pub_id") == pub["pub_id"] and \
                db.find_publisher(name=es["publisher_name"]) is None:
            warnings.append(f"The ES names the publisher '{es['publisher_name']}' but the number NKRC/08({pub['pub_id']}) "
                            f"belongs to '{pub['name']}'. Check the ES wording.")
    else:
        rec["new_publisher_name"] = es.get("publisher_name") or inv.get("seller_name") or ""
        warnings.append("Publisher is not in the publisher list yet - review 'Or Enter New Publisher' and the bank fields.")

    # invoice
    es_inv, in_inv = (es.get("invoice_number") or "").strip(), (inv.get("invoice_number") or "").strip()
    if es_inv and in_inv and re.sub(r"\W", "", es_inv).lower() != re.sub(r"\W", "", in_inv).lower():
        warnings.append(f"Invoice number differs: ES says '{es_inv}', invoice says '{in_inv}'.")
    put("invoice_number", in_inv or es_inv, "invoice" if in_inv else "ES")
    put("invoice_date", norm_date(inv.get("invoice_date")) or norm_date(es.get("invoice_date")),
        "invoice" if norm_date(inv.get("invoice_date")) else "ES")

    ccy = (es.get("currency") or inv.get("currency") or "").upper()
    put("currency_type", ccy, "ES" if es.get("currency") else "invoice")
    put("exchange_rate", _num(es.get("exchange_rate")) or _num(inv.get("exchange_rate")),
        "ES" if _num(es.get("exchange_rate")) else "invoice")
    put("gst_rate", _num(es.get("gst_rate_percent")) if es.get("gst_rate_percent") is not None else _num(inv.get("gst_rate_percent")),
        "ES" if es.get("gst_rate_percent") is not None else "invoice")
    if es.get("budget_head"):
        put("budget_head_csir", es["budget_head"].strip(), "ES")
    sub = pretty_date_range(inv.get("subscription_from"), inv.get("subscription_to"))

    # ES lines -> parts
    lines = []
    for ln in es.get("lines") or []:
        part = ln.get("part") if ln.get("part") in ("CSIR", "DST", "MoES") else "CSIR"
        lines.append({"part": part, "inst_label": (ln.get("inst_label") or "").strip(), "period": (ln.get("period") or "").strip(),
                      "amount": _num(ln.get("amount"))})
    for part, key in (("CSIR", "csir"), ("DST", "dst"), ("MoES", "moes")):
        pl = [l for l in lines if l["part"] == part]
        if pl:
            put(f"{key}_amount", float(sum(D(l["amount"]) for l in pl)), "ES")
            labels = []
            for l in pl:
                lab = re.sub(r"\s*#\s*$", "", l["inst_label"]).strip()
                if lab and lab not in labels:
                    labels.append(lab)
            put(f"{key}_lab_no", ", ".join(labels), "ES")
    if not lines and (inv.get("amount_ex_gst") or inv.get("amount_inr")):
        base = inv.get("amount_ex_gst") if (ccy and ccy != "INR") else inv.get("amount_inr")
        put("csir_amount", _num(base), "invoice")
        warnings.append("No ES lines were read - the whole invoice value was put under CSIR. Split it across CSIR/DST/MoES if needed.")
    total = float(sum(D(l["amount"]) for l in lines)) if lines else _num(inv.get("amount_ex_gst"))
    put("currency_value", total, "ES lines" if lines else "invoice")
    periods = []
    for l in lines:
        if l["period"] and l["period"] not in periods:
            periods.append(l["period"])
    put("subscription_period", " & ".join(periods) if periods else sub, "ES" if periods else "invoice")
    put("agreement_period", (es.get("agreement_period") or "").strip(), "ES")

    # bank from invoice (used only when the publisher is new / has no bank saved)
    bank = {"bank_account_name": inv.get("beneficiary") or inv.get("seller_name"),
            "bank_address": inv.get("bank_address") or inv.get("bank_name"), "bank_number": inv.get("account_no"),
            "aba_number": inv.get("ifsc") or inv.get("aba"), "sort_code_bic": inv.get("swift")}
    rec["invoice_bank"] = {k: v for k, v in bank.items() if v}
    if inv.get("seller_address"):
        rec["invoice_seller_address"] = inv["seller_address"]
    # consistency checks against the payment plan in the ES
    csir_sum = sum((D(l["amount"]) for l in lines if l["part"] == "CSIR"), Decimal(0))
    if es.get("payment_main") and lines and ccy != "INR":
        pm = D(es["payment_main"])
        if abs(pm - csir_sum) > Decimal("0.01") and abs(pm - D(total)) > Decimal("0.01"):
            warnings.append(f"ES payment-plan 'Main' ({es['payment_main']}) matches neither the CSIR rows ({csir_sum}) nor all rows ({total}) - re-check the amounts.")
    if inv.get("amount_ex_gst") and total and ccy != "INR" and abs(D(inv["amount_ex_gst"]) - D(total)) > Decimal("0.01"):
        warnings.append(f"Invoice value ({inv['amount_ex_gst']}) differs from ES lines total ({total}).")
    rec["_sources"] = src
    return {"record": rec, "lines": lines}


def finalize_prefill(prefill: dict, year_hint: int | None = None) -> dict:
    """Fill the remaining defaults from the publisher master / settings so the form opens complete."""
    rec = dict(prefill["record"])
    parts = db.get_setting("parts")
    pub = db.get_publisher(rec["pub_id"]) if rec.get("pub_id") else None
    today = datetime.now().strftime("%Y-%m-%d")
    rec.setdefault("year", year_hint or datetime.now().year)
    rec.setdefault("pr_date", today)
    rec["financial_year"] = default_financial_year(rec["pr_date"], rec["year"])
    rec.setdefault("budget_head_csir", parts["CSIR"]["budget_head"])
    if pub:
        rec["publisher_name"] = pub["name"]
        for k_rec, k_pub in (("pay_to", "pay_to"), ("publisher_address", "address"), ("bank_account_name", "bank_account_name"),
                             ("bank_account_holder", "bank_account_holder"), ("bank_address", "bank_address"),
                             ("bank_number", "bank_number"), ("aba_number", "aba_number"), ("sort_code_bic", "sort_code_bic"),
                             ("fax_tax_info", "fax_tax_info")):
            rec[k_rec] = pub.get(k_pub) or ""
        rec.setdefault("series", pub.get("default_series") or "CSIR")
        rec["payment_mode"] = pub.get("default_payment_mode") or ("WIRE" if rec.get("currency_type", "INR") != "INR" else "NEFT")
        rec["gst_treatment"] = pub.get("default_gst_treatment") or "NONE"
        if rec.get("gst_rate") in (None, ""):
            rec["gst_rate"] = pub.get("default_gst_rate")
        rec.setdefault("currency_type", pub.get("default_currency") or "")
    else:
        b = rec.get("invoice_bank", {})
        for k, v in b.items():
            rec[k] = v
        rec["pay_to"] = b.get("bank_account_name", "")
        rec["publisher_address"] = rec.get("invoice_seller_address", "")
        domestic = bool(b.get("aba_number") and re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", b.get("aba_number", "")))
        rec["payment_mode"] = "NEFT" if domestic else "WIRE"
        rec["gst_treatment"] = "REIMBURSE" if domestic else "RCM"
        rec.setdefault("series", "CSIR")
    rec.setdefault("agreement_period", rec.get("subscription_period", ""))
    return {"record": rec, "lines": prefill["lines"]}
