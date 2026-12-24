"""
NKRC Expenditure Sanction (ES)
-----------------------------------------
A fully local, standalone web app (Flask). Run it and open
http://127.0.0.1:5000 in any browser on THIS computer -- no internet
connection is used or required at any point.

Workflow:
  1. Upload Minutes / PO / Invoice (scanned PDFs) + pick the institute part
  2. App OCRs the PDFs and extracts what it can (vendor, invoice no/date,
     subscription period, per-institute lab counts & amounts, etc.)
  3. Review screen: user checks/corrects every field (nothing is silently
     assumed) and picks/edits the institute-specific standard clauses
  4. App generates the Expenditure Sanction as .docx and .pdf, ready to print
     on legal-size note-sheet paper
  5. Everything is saved to a local SQLite database for future reference
"""
import os
import json
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, send_file, flash

from database import db
from extraction.ocr import extract_text_from_pdf
from extraction.parse_fields import parse_invoice, parse_po, parse_minutes, parse_negotiated_pricing_table, parse_po_lab_level_table
from generator.xlsx_generator import generate_es_workbook, load_config
from ai import ollama_client as ollama
from ai import indexer as ai_indexer
from ai import qa as ai_qa

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
OUTPUT_DIR = os.path.join(BASE_DIR, "outputs")
KNOWN_LISTS_PATH = os.path.join(BASE_DIR, "config", "known_lists.json")
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)


def _dropdown_lists():
    """Merges the editable seed list (config/known_lists.json) with every
    vendor/publisher actually used in past cases, deduped and sorted."""
    seeded = {"publishers": [], "vendors": []}
    if os.path.exists(KNOWN_LISTS_PATH):
        try:
            with open(KNOWN_LISTS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            seeded["publishers"] = data.get("publishers", [])
            seeded["vendors"] = data.get("vendors", [])
        except (json.JSONDecodeError, OSError):
            pass  # if the file has a typo, just fall back to history-only silently

    publishers = sorted(set(seeded["publishers"]) | set(db.get_known_publishers()))
    vendors = sorted(set(seeded["vendors"]) | set(db.get_known_vendors()))
    return publishers, vendors

app = Flask(__name__)
app.secret_key = "nkrc-es-local-app-secret"
app.config["SESSION_COOKIE_NAME"] = "nkrc_es_session"   # keep cookies apart from the PR app / hub
app.config["HUB_LINK"] = None                            # set by the NKRC hub: fn(case_id) -> {"label","url","link_text"} | None


@app.context_processor
def _hub_context():
    fn = app.config.get("HUB_LINK")
    cid = (request.view_args or {}).get("case_id")
    try:
        return {"hub_link": fn(cid) if (fn and cid) else None, "hub_on": bool(fn)}
    except Exception:  # noqa: BLE001
        return {"hub_link": None, "hub_on": bool(fn)}  # local single-user app; not internet-facing
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 50MB per upload

db.init_db()


@app.route("/")
def index():
    cases = db.list_cases()
    return render_template("history.html", cases=cases,
                            ollama_ok=ollama.is_available())


@app.route("/new", methods=["GET"])
def new_case():
    publishers, vendors = _dropdown_lists()
    return render_template(
        "upload.html",
        known_publishers=publishers,
        known_vendors=vendors,
    )


@app.route("/upload", methods=["POST"])
def upload():
    publisher_hint = request.form.get("publisher_name", "").strip() or None
    vendor_hint = request.form.get("vendor_name", "").strip() or None

    case_id = db.create_case()  # institute is no longer chosen up front
    if publisher_hint or vendor_hint:
        db.update_case(case_id, publisher_name=publisher_hint, vendor_name=vendor_hint)
    case_dir = os.path.join(UPLOAD_DIR, str(case_id))
    os.makedirs(case_dir, exist_ok=True)

    saved = {}
    for field in ("minutes_file", "po_file", "invoice_file"):
        f = request.files.get(field)
        if f and f.filename:
            path = os.path.join(case_dir, f"{field}_{f.filename}")
            f.save(path)
            saved[field] = path

    minutes_text = po_text = invoice_text = ""
    minutes_pages = po_pages = invoice_pages = []
    if saved.get("minutes_file"):
        print("[upload] OCR'ing Minutes...", flush=True)
        minutes_text, minutes_pages, _ = extract_text_from_pdf(saved["minutes_file"])
    if saved.get("po_file"):
        print("[upload] OCR'ing PO...", flush=True)
        po_text, po_pages, _ = extract_text_from_pdf(saved["po_file"])
    if saved.get("invoice_file"):
        print("[upload] OCR'ing Invoice...", flush=True)
        invoice_text, invoice_pages, _ = extract_text_from_pdf(saved["invoice_file"])

    # Always run the regex-based extraction -- it's instant and works even
    # without Ollama installed/running. The user-supplied publisher name (if
    # given) is a much better search anchor than guessing it from the invoice.
    invoice_fields = parse_invoice(invoice_text) if invoice_text else {}
    po_fields = parse_po(po_text) if po_text else {}
    minutes_search_hint = publisher_hint or invoice_fields.get("vendor_name")
    minutes_fields = parse_minutes(minutes_pages, publisher_hint=minutes_search_hint) if minutes_pages else {}

    # Some Minutes documents record a "Paid Price / Quoted Price / Negotiated
    # and Agreed" table per publisher instead of a simple invoice-style line.
    # When present, its rightmost "Negotiated and Agreed" column is the
    # authoritative, final figure -- more reliable than anything the invoice
    # regex or AI reading would otherwise find, and it works with zero
    # dependency on Ollama being installed/running.
    negotiated_pricing = parse_negotiated_pricing_table(minutes_text, publisher_hint=minutes_search_hint) if minutes_text else None
    if negotiated_pricing:
        print(f"[upload] Found a 'Negotiated and Agreed' pricing table in the Minutes -- "
              f"using its institute counts/amounts as the primary source.", flush=True)

    # Some subscriptions are for a SINGLE lab rather than the whole CSIR/DST/MoES
    # consortium -- these come with a Purchase Order that already has a clean
    # Lab Name / Product Title / Subscription Period / Agreed Price table, which
    # is far more reliable than hunting for a single-lab mention in the Minutes.
    po_lab_level = parse_po_lab_level_table(po_text) if po_text else None
    if po_lab_level and po_lab_level.get("rows"):
        print(f"[upload] Found a lab-level PO table -- using it for the institute breakdown.", flush=True)
        po_lab_level["computed_lab_breakdown"] = [
            {"institute": r["institute"], "no_of_instt": "1", "amount": r["amount"]}
            for r in po_lab_level["rows"] if r.get("amount")
        ]

    # AI indexing + reading is SLOW on a laptop (one embedding call per chunk), and the instant parsers above
    # already fill the fields.  So it only runs if asked for (tick the box on the upload page / NKRC_ES_AI=1);
    # the Ask-a-question box indexes lazily the first time it is used.
    want_ai = bool(request.form.get("use_ai")) or os.environ.get("NKRC_ES_AI") == "1"
    ai_available = want_ai and ollama.is_available()
    ai_fields = None
    if ai_available:
        print("[upload] Ollama detected -- indexing documents for AI search...", flush=True)
        # Index every page of every uploaded document for later Q&A + retrieval,
        # then ask the local model to extract the same fields with real reading
        # comprehension rather than pattern-matching.
        if minutes_pages:
            ai_indexer.index_document(case_id, "minutes", minutes_pages, embed_fn=ollama.embed)
        if po_pages:
            ai_indexer.index_document(case_id, "po", po_pages, embed_fn=ollama.embed)
        if invoice_pages:
            ai_indexer.index_document(case_id, "invoice", invoice_pages, embed_fn=ollama.embed)

        print("[upload] Asking local AI to extract ES fields...", flush=True)
        ai_fields = ai_qa.extract_es_fields(case_id, publisher_hint=publisher_hint, vendor_hint=vendor_hint)
        print("[upload] AI extraction done.", flush=True)
    else:
        print("[upload] Ollama not detected -- using pattern-matching extraction only.", flush=True)

    db.update_case(
        case_id,
        minutes_file=saved.get("minutes_file"),
        po_file=saved.get("po_file"),
        invoice_file=saved.get("invoice_file"),
        minutes_raw_text=minutes_text,
        po_raw_text=po_text,
        invoice_raw_text=invoice_text,
        minutes_fields=minutes_fields,
        po_fields=po_fields,
        invoice_fields=invoice_fields,
        negotiated_pricing=negotiated_pricing,
        po_lab_level=po_lab_level,
        ai_fields=ai_fields,
        ai_used=ai_available,
        # User-supplied values always win; only fall back to auto-detected ones if left blank.
        vendor_name=vendor_hint or (ai_fields or {}).get("vendor_name") or invoice_fields.get("vendor_name"),
        publisher_name=publisher_hint or (ai_fields or {}).get("publisher_name"),
        status="extracted",
    )

    return redirect(url_for("review", case_id=case_id))


@app.route("/review/<int:case_id>", methods=["GET"])
def review(case_id):
    case = db.get_case(case_id)
    if not case:
        flash("Case not found.")
        return redirect(url_for("index"))

    cfg = load_config()
    all_notes = []
    for key in ("minutes_fields", "po_fields", "invoice_fields", "ai_fields"):
        f = case.get(key) or {}
        all_notes.extend(f.get("confidence_notes", []))

    ai_live = ollama.is_available()
    if case.get("ai_used") and not ai_live:
        all_notes.insert(0, "Ollama was used when this case was first uploaded but isn't running right now -- "
                             "the Ask-a-question box below is unavailable until you start it again.")

    publishers, vendors = _dropdown_lists()
    return render_template(
        "review.html",
        case=case,
        cfg=cfg,
        institutes=["CSIR", "DST", "MoES"],
        confidence_notes=all_notes,
        today=datetime.now().strftime("%d.%m.%Y"),
        ai_live=ai_live,
        ai_fields=case.get("ai_fields") or {},
        chat_history=db.get_chat_history(case_id),
        known_publishers=publishers,
        known_vendors=vendors,
    )


@app.route("/ask/<int:case_id>", methods=["POST"])
def ask(case_id):
    case = db.get_case(case_id)
    if not case:
        return {"error": "Case not found"}, 404

    question = (request.json or {}).get("question", "").strip()
    if not question:
        return {"error": "Empty question"}, 400

    if not db.has_chunks(case_id):
        if not ollama.is_available():
            return {"answer": "Ollama is not running, so the AI box can't answer. Start it and ask again.", "sources": []}
        for src, key in (("minutes", "minutes_raw_text"), ("po", "po_raw_text"), ("invoice", "invoice_raw_text")):
            if case.get(key):
                ai_indexer.index_document(case_id, src, [case[key]], embed_fn=ollama.embed)
    db.add_chat_message(case_id, "user", question)
    result = ai_qa.answer_question(case_id, question)
    db.add_chat_message(case_id, "assistant", result["answer"], sources=result["sources"])

    return {"answer": result["answer"], "sources": result["sources"]}


def _to_float(v, default=0.0):
    try:
        return float(str(v).replace(",", "").strip())
    except (ValueError, TypeError):
        return default


@app.route("/generate/<int:case_id>", methods=["POST"])
def generate(case_id):
    case = db.get_case(case_id)
    if not case:
        flash("Case not found.")
        return redirect(url_for("index"))

    form = request.form
    currency = form.get("currency", "USD")
    gst_percent = _to_float(form.get("gst_percent", 18), 18)
    exchange_rate = _to_float(form.get("exchange_rate", 0), None) or None

    # Build lab_rows from the 3 fixed institute rows the review form always shows.
    # Frozen institutes' <input> fields are made readonly (not disabled) client-side
    # in review.html specifically so their values still get submitted here -- disabled
    # fields are excluded from form submission by browsers, which would make frozen
    # institutes silently vanish from Table 1/2 in the generated document (they're
    # supposed to still be listed there informationally, with a "funds pending" note).
    # The fund_available_X checkbox (never readonly/disabled) tells us which to freeze.
    lab_rows = []
    funded_institutes = []
    frozen_institutes = []
    for inst in ["CSIR", "DST", "MoES"]:
        amt = form.get(f"amount_{inst}")
        no_of_instt = form.get(f"no_of_instt_{inst}")
        budget_head = form.get(f"budget_head_{inst}")
        funded = form.get(f"fund_available_{inst}") == "on"
        if amt and _to_float(amt) > 0:
            lab_rows.append({
                "institute": inst,
                "no_of_instt": no_of_instt or "",
                "amount": _to_float(amt),
                "budget_head": budget_head or "",
            })
            if funded:
                funded_institutes.append(inst)
            else:
                frozen_institutes.append(inst)

    if not funded_institutes:
        flash("No institute was marked as 'funds available' -- nothing was generated. "
              "Go back and mark at least one institute's funds as available.")
        return redirect(url_for("review", case_id=case_id))

    # User-edited clauses per funded institute (one per line in that institute's textarea)
    custom_clauses = {}
    for inst in funded_institutes:
        raw = form.get(f"clauses_{inst}", "")
        lines = [c.strip() for c in raw.splitlines() if c.strip()]
        if lines:
            custom_clauses[inst] = lines

    cfg = load_config()
    serial = db.next_es_serial("COMBINED")
    es_number = f"NKRC/08({serial})/{'-'.join(funded_institutes)}/{form.get('year','')}/ES"

    case_data = {
        "year": form.get("year", ""),
        "financial_year": form.get("financial_year", ""),
        "vendor_name": form.get("vendor_name", ""),
        "publisher_name": form.get("publisher_name", ""),
        "es_number": es_number,
        "es_date": form.get("es_date") or datetime.now().strftime("%d.%m.%Y"),
        "eoffice_comp_no": form.get("eoffice_comp_no", ""),
        "minutes_ref": {
            "doc": form.get("minutes_doc", "NKRC NC Minutes (Main)"),
            "page": form.get("minutes_page", ""),
            "sr_no": form.get("minutes_sr_no", ""),
        },
        "invoice_no": form.get("invoice_no", ""),
        "invoice_date": form.get("invoice_date", ""),
        "subscription_period": form.get("subscription_period", ""),
        "currency": currency,
        "gst_percent": gst_percent,
        "exchange_rate": exchange_rate,
        "lab_rows": lab_rows,
        "funded_institutes": funded_institutes,
        "frozen_institutes": frozen_institutes,
        "custom_clauses": custom_clauses,
        "gst_mode": form.get("gst_mode", "reimbursement"),
        "prepared_by_name": form.get("prepared_by_name", ""),
        "prepared_by_title": form.get("prepared_by_title", ""),
        "database_heading_override": form.get("database_heading_override") or None,
        "extra_notes": form.get("extra_notes", ""),
    }

    xlsx_filename = f"ES_{'-'.join(funded_institutes)}_{form.get('year','')}_{case_id}.xlsx"
    xlsx_path = os.path.join(OUTPUT_DIR, xlsx_filename)
    try:
        generate_es_workbook(case_data, xlsx_path)
    except Exception as e:
        import traceback
        print("=" * 70, flush=True)
        print("[generate] DOCUMENT GENERATION FAILED -- full details below.", flush=True)
        print("If you're reporting this, copy everything between the ='s lines.", flush=True)
        traceback.print_exc()
        print("=" * 70, flush=True)
        flash(f"Could not generate the document: {e}. "
              f"Check the terminal window running 'python app.py' for the full technical details, "
              f"and double-check the amount/GST/exchange-rate fields for anything unusual "
              f"(e.g. letters mixed into a number, or a field left in a format the form didn't expect).")
        return redirect(url_for("review", case_id=case_id))

    if os.path.exists(xlsx_path + ".orig"):
        os.remove(xlsx_path + ".orig")      # a fresh generate starts a fresh 'original'
    db.update_case(
        case_id,
        institute=",".join(funded_institutes),
        year=case_data["year"],
        vendor_name=case_data["vendor_name"],
        publisher_name=case_data["publisher_name"],
        final_fields=case_data,
        fund_availability={inst: (inst in funded_institutes) for inst in ["CSIR", "DST", "MoES"] if inst in [r["institute"] for r in lab_rows]},
        es_number=es_number,
        xlsx_path=xlsx_path,
        status="finalized",
    )

    if frozen_institutes:
        flash(f"{', '.join(frozen_institutes)} marked as funds not available -- excluded from this document's "
              f"payment plan (still listed informationally). Come back and regenerate once funds are available.")

    return redirect(url_for("result", case_id=case_id))


@app.route("/result/<int:case_id>")
def result(case_id):
    case = db.get_case(case_id)
    if not case:
        flash("Case not found.")
        return redirect(url_for("index"))
    return render_template("result.html", case=case)


@app.route("/edit/<int:case_id>")
def edit_doc(case_id):
    case = db.get_case(case_id)
    path = (case or {}).get("xlsx_path")
    if not path or not os.path.exists(path):
        flash("Generate the ES first - then it can be edited here.")
        return redirect(url_for("review", case_id=case_id))
    import xlsx_editor
    sheets = xlsx_editor.grid(path)
    return render_template("edit_doc.html", case=case, sheets=sheets, has_orig=os.path.exists(path + ".orig"))


@app.route("/edit/<int:case_id>/apply", methods=["POST"])
def edit_doc_apply(case_id):
    import xlsx_editor
    case = db.get_case(case_id)
    path = (case or {}).get("xlsx_path")
    if not path or not os.path.exists(path):
        return {"error": "no document"}, 404
    j = request.get_json(silent=True) or {}
    try:
        if j.get("restore"):
            xlsx_editor.restore(path)
        else:
            xlsx_editor.apply(path, j["sheet"], j.get("values"), j.get("op"), int(j["index"]) if j.get("index") else None)
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}, 400
    return {"ok": True}


@app.route("/download/<int:case_id>/<filetype>")
def download(case_id, filetype):
    case = db.get_case(case_id)
    if not case:
        flash("Case not found.")
        return redirect(url_for("index"))
    path = case.get("xlsx_path")
    if not path or not os.path.exists(path):
        flash("Excel file not available for this case.")
        return redirect(url_for("result", case_id=case_id))
    return send_file(path, as_attachment=True)


@app.route("/delete/<int:case_id>", methods=["POST"])
def delete(case_id):
    db.delete_case(case_id)
    flash("Case deleted.")
    return redirect(url_for("index"))


if __name__ == "__main__":
    print("=" * 70)
    print(" NKRC Expenditure Sanction -- running locally")
    print(" Open this in your browser:  http://127.0.0.1:5000")
    print(" (No internet connection is used. Press Ctrl+C to stop.)")
    print("=" * 70)
    app.run(host="127.0.0.1", port=5000, debug=False)
