"""
Two capabilities built on top of ai/ollama_client.py + ai/retrieval.py:

1. answer_question(case_id, question) -- free-form Q&A grounded in the
   uploaded Minutes/PO/Invoice text. Retrieves the most relevant chunks,
   hands ONLY those to the model (not all 40 pages), and asks it to answer
   using only that context, citing page numbers.

2. extract_es_fields(case_id, publisher_hint) -- runs several targeted
   retrieval queries (one per field group), gathers the relevant chunks,
   and asks the model to return the Expenditure Sanction fields as JSON.
   This is what pre-fills the review screen when Ollama is available; the
   regex-based extractor (extraction/parse_fields.py) remains the fallback
   when it isn't.

Nothing here is trusted blindly -- extracted fields are always shown on the
review screen for the user to confirm/correct before a document is generated.
"""
from ai import ollama_client as ollama
from ai import retrieval
from database import db
import re

SYSTEM_QA = (
    "You are a careful assistant reading scanned Indian government procurement "
    "documents (Minutes of Meeting, Purchase Orders, Invoices) for the NKRC "
    "consortium. Answer ONLY using the provided excerpts. If the excerpts don't "
    "contain the answer, say so plainly -- never guess or invent figures, dates, "
    "or names. Keep answers concise. When you state a fact, mention which page "
    "it came from, e.g. '(page 11)'."
)

SYSTEM_EXTRACT = (
    "You extract structured data from Indian government procurement documents "
    "for an Expenditure Sanction letter. You will be given excerpts from a "
    "Minutes of Meeting, a Purchase Order, and an Invoice, each labelled with "
    "its source in square brackets, e.g. '[po - page 1]'. Return ONLY a single "
    "JSON object matching the requested schema -- no prose, no markdown fences. "
    "If a field isn't present in the excerpts, use null rather than guessing. "
    "Never invent numbers, dates, or names that don't appear in the text. "
    "Pay very close attention to any table-like rows in the Invoice excerpts -- "
    "OCR often mangles table columns into a single messy line, e.g. "
    "'CSIR 42+1 44,100.00 P-07108' -- read these carefully left to right: "
    "institute code, number of institutions, the money amount, then budget head. "
    "IMPORTANT: 'subscription_period' must be taken specifically from excerpts "
    "labelled '[po - ...]' (the Purchase Order) -- that document is the "
    "authoritative source for the subscription period, not the Minutes or "
    "Invoice. If no '[po - ...]' excerpt states a period, return null for this "
    "field even if a date range appears elsewhere. "
    "ANOTHER IMPORTANT PATTERN: some Minutes excerpts contain a 3-column price "
    "table titled something like 'Paid Price <year>', 'Quoted Price <year>', "
    "'Negotiated and Agreed upon price and terms & conditions for the year "
    "<year>'. If you see this, use ONLY the numbers under the LAST (rightmost) "
    "'Negotiated and Agreed' column -- ignore the Paid Price (historical) and "
    "Quoted Price (the vendor's pre-negotiation ask) columns entirely, even "
    "though they list the same institutes and look similar. This table usually "
    "states institute counts (e.g. 'CSIR: 41'), a number of users per "
    "institute, and a price per user, rather than a literal dollar amount per "
    "institute -- in that case, compute each institute's amount yourself as "
    "(institute count) x (users per institute) x (price per user)."
)

EXTRACTION_SCHEMA_HINT = """{
  "vendor_name": string or null,
  "publisher_name": string or null,
  "invoice_no": string or null,
  "invoice_date": "DD.MM.YYYY" or null,
  "subscription_period": "DD.MM.YYYY to DD.MM.YYYY" or null,
  "currency": "USD"|"INR"|"EUR"|"GBP" or null,
  "gst_percent": number or null,
  "exchange_rate": number or null,
  "lab_breakdown": [ {"institute": "CSIR"|"DST"|"MoES", "no_of_instt": string, "amount": number, "budget_head": string or null} ]
}"""


def _format_chunks_for_prompt(chunks):
    lines = []
    for c in chunks:
        lines.append(f"[{c['source']} - page {c['page_no']}]\n{c['text']}")
    return "\n\n---\n\n".join(lines)


def answer_question(case_id, question, top_k=6):
    if not ollama.is_available():
        return {
            "answer": "Local AI (Ollama) isn't running, so I can't answer free-form questions right now. "
                      "Start Ollama and reload this page -- the extracted fields on the review form still work "
                      "via pattern-matching in the meantime.",
            "sources": [],
        }

    query_vec = ollama.embed(question)
    if query_vec is None:
        return {"answer": "Couldn't reach the local embedding model. Is Ollama running with nomic-embed-text pulled?", "sources": []}

    chunks = retrieval.search(case_id, query_vec, top_k=top_k)
    if not chunks:
        return {"answer": "No indexed document content found for this case yet -- try re-uploading the PDFs.", "sources": []}

    context = _format_chunks_for_prompt(chunks)
    messages = [
        {"role": "system", "content": SYSTEM_QA},
        {"role": "user", "content": f"Excerpts:\n\n{context}\n\nQuestion: {question}"},
    ]
    answer = ollama.chat(messages)
    if answer is None:
        return {"answer": "The local AI model didn't respond -- check that Ollama is running.", "sources": []}

    sources = [{"source": c["source"], "page_no": c["page_no"], "snippet": c["text"][:160]} for c in chunks]
    return {"answer": answer.strip(), "sources": sources}


def _best_minutes_chunk(case_id, publisher_hint, vendor_hint):
    """Finds the single most relevant Minutes chunk for the given publisher/vendor,
    so we can report exactly which page/agenda-item it came from -- derived from
    the actual retrieval match, not from the LLM's self-reported guess (which is
    unreliable for something as precise as a page number)."""
    query = publisher_hint or vendor_hint
    if not query:
        return None
    vec = ollama.embed(f"{query} subscription decision")
    if vec is None:
        return None
    matches = retrieval.search(case_id, vec, top_k=1, source_filter="minutes")
    return matches[0] if matches else None


def _extract_sr_no(text):
    """Pulls a 'Sr. No. XIV' style marker out of a chunk's own text, if present."""
    m = re.search(r"Sr\.?\s*No\.?\s*[:\-]?\s*([IVXLCDM\d]+)", text, re.IGNORECASE)
    return m.group(1) if m else None


def _amount_appears_in_context(amount, context):
    """Anti-hallucination check: does this amount actually appear in the source
    text handed to the model, in some plausible formatting? LLMs occasionally
    invent a plausible-looking number instead of admitting they couldn't find
    one -- this catches that rather than silently trusting it."""
    if amount is None or amount == "":
        return True  # nothing to verify
    try:
        num = float(str(amount).replace(",", ""))
    except (ValueError, TypeError):
        return True  # not a number we can check -- don't block on it
    candidates = {
        f"{num:,.2f}", f"{num:.2f}", f"{num:,.0f}", str(int(num)) if num == int(num) else "",
        f"{num:,.2f}".rstrip("0").rstrip("."),
    }
    return any(c and c in context for c in candidates)


def _count_appears_in_context(count, context):
    """Same idea as _amount_appears_in_context, for institute counts like '41'
    or '41+1'. Uses word-boundary matching so a short count like '7' doesn't
    falsely match as a substring inside an unrelated larger number like
    '74,900'."""
    if not count:
        return True
    s = str(count).strip()
    leading = re.match(r"\d+", s)
    number = leading.group(0) if leading else s
    return bool(re.search(r"(?<!\d)" + re.escape(number) + r"(?!\d)", context))


def _drop_unverified_lab_rows(result, context):
    """Removes any lab_breakdown row whose institute COUNT can't be found
    anywhere in the source text -- a fabricated count is worse than a blank
    field the user is prompted to fill in themselves. Institute counts are
    reliably stated literally in every document format we've seen (e.g.
    "CSIR: 41", "Paid Institutes: CSIR : 08"), so this check is strict.

    Amount is deliberately NOT held to the same strict standard: for
    consortium-style documents (e.g. Grammarly's "users per institute" x
    "price per user" pricing), the per-institute dollar amount is legitimately
    computed rather than stated verbatim anywhere -- requiring literal
    presence would wrongly reject correct answers. If the amount also can't
    be verified, the row is kept but flagged for manual double-checking
    instead of being dropped outright.
    """
    rows = result.get("lab_breakdown") or []
    verified, dropped, unverified_amount = [], [], []
    for row in rows:
        if not _count_appears_in_context(row.get("no_of_instt"), context):
            dropped.append(row)
            continue
        verified.append(row)
        if not _amount_appears_in_context(row.get("amount"), context):
            unverified_amount.append(row)
    result["lab_breakdown"] = verified
    if dropped:
        result.setdefault("confidence_notes", []).append(
            f"The AI proposed {len(dropped)} institute row(s) whose institute count couldn't be verified "
            f"against the source text and were removed as likely fabricated -- please fill these in "
            f"manually: " + ", ".join(f"{r.get('institute', '?')}" for r in dropped)
        )
    if unverified_amount:
        result.setdefault("confidence_notes", []).append(
            f"The amount for " + ", ".join(f"{r.get('institute', '?')}" for r in unverified_amount)
            + " doesn't appear verbatim in the source text (may be a computed figure, e.g. "
              "count \u00d7 users \u00d7 price-per-user) -- please double-check it against the document."
        )
    return result


def extract_es_fields(case_id, publisher_hint=None, vendor_hint=None):
    """Returns a dict matching EXTRACTION_SCHEMA_HINT plus minutes_page/minutes_sr_no,
    or None if AI extraction isn't available/failed (caller falls back to regex).

    Two things are handled deliberately differently from a naive "just retrieve and
    ask the model" approach, because they were causing real extraction failures:

    1. Invoice and PO documents are short (often 1-2 pages). Relying on similarity
       search to find "the chunk with the amount table" can miss it if the table's
       OCR text doesn't score as semantically similar enough to the query. Since
       these documents are small, we just include ALL of their indexed chunks
       directly -- no similarity filtering needed, and this is what fixes amounts
       going missing.
    2. The exact page a publisher's decision appears on in the Minutes is looked up
       directly from the retrieval match's own metadata (page_no), not asked of the
       LLM as a free-form field -- LLMs are unreliable at faithfully echoing back a
       specific page number from a large context.
    """
    if not ollama.is_available():
        return None

    # Invoice + PO: short documents, so just take everything indexed for them.
    invoice_chunks = db.get_chunks(case_id, source="invoice")
    po_chunks = db.get_chunks(case_id, source="po")

    # Minutes: long document, so keep this targeted via similarity search on the
    # user-supplied publisher/vendor hint (this is what finds the right agenda
    # item out of potentially dozens in a 40-page document).
    minutes_chunks = {}
    minutes_queries = [
        "which institutes labs CSIR DST MoES number of institutions budget head",
        "Paid Price Quoted Price Negotiated and Agreed upon price institutes users per institute",
    ]
    if publisher_hint:
        minutes_queries.append(f"{publisher_hint} subscription decision minutes page serial number")
    if vendor_hint:
        minutes_queries.append(f"{vendor_hint} invoice payment")
    for q in minutes_queries:
        vec = ollama.embed(q)
        if vec is None:
            continue
        for c in retrieval.search(case_id, vec, top_k=5, source_filter="minutes"):
            minutes_chunks[(c["page_no"], c["chunk_index"])] = c

    all_chunks = list(invoice_chunks) + list(po_chunks) + list(minutes_chunks.values())
    if not all_chunks:
        return None

    context = _format_chunks_for_prompt(all_chunks)

    focus_line = ""
    if publisher_hint or vendor_hint:
        focus_line = (
            f"\n\nIMPORTANT: This Expenditure Sanction is specifically for "
            f"Publisher = {publisher_hint or '(not specified)'}, "
            f"Vendor = {vendor_hint or '(not specified)'}. "
            f"The excerpts below may include OTHER publishers/vendors mentioned nearby in the "
            f"same document (e.g. other agenda items on the same page) -- ignore those and "
            f"extract fields ONLY for the specified publisher/vendor above. If the excerpts don't "
            f"clearly contain that item, return null for the fields you can't confirm rather than "
            f"using numbers that belong to a different publisher.\n\n"
            f"The Invoice excerpts ARE the correct invoice for this ES regardless of publisher "
            f"wording differences -- extract every lab_breakdown row (institute, no_of_instt, "
            f"amount, budget_head) you can find there; don't skip rows just because the amount "
            f"looks unusual after OCR."
        )

    messages = [
        {"role": "system", "content": SYSTEM_EXTRACT},
        {"role": "user", "content": f"Excerpts:\n\n{context}{focus_line}\n\nReturn JSON matching this schema:\n{EXTRACTION_SCHEMA_HINT}"},
    ]
    result = ollama.chat_json(messages)
    if result is None:
        return None

    # Anti-hallucination safeguard -- see _drop_unverified_lab_rows() docstring.
    result = _drop_unverified_lab_rows(result, context)

    # Page/Sr.No. is derived from the actual best-matching Minutes chunk's own
    # metadata, not the LLM's free-form answer -- far more reliable.
    best = _best_minutes_chunk(case_id, publisher_hint, vendor_hint)
    if best:
        result["minutes_page"] = best["page_no"]
        result["minutes_sr_no"] = _extract_sr_no(best["text"])
    else:
        result.setdefault("minutes_page", None)
        result.setdefault("minutes_sr_no", None)

    return result
