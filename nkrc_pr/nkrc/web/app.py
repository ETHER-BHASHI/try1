"""Flask web app: upload ES + invoice -> review/edit form -> save to SQLite -> generate PR scripts + PDFs."""
from __future__ import annotations

import json
import re
import secrets
from datetime import datetime
from pathlib import Path

from flask import (Flask, abort, flash, jsonify, redirect, render_template, request, send_file, url_for)
from werkzeug.utils import secure_filename

from .. import config, db, es_tables, extract, generator, ollama_client as oc
from ..compute import PARTS, PART_KEY, active_parts, derive, validate, default_financial_year, GST_TREATMENTS, PAYMENT_MODES
from ..money import fmt_indian, D
from .. import generator as gen

app = Flask(__name__, template_folder="templates", static_folder="static")
app.secret_key = secrets.token_hex(16)
app.config["MAX_CONTENT_LENGTH"] = 80 * 1024 * 1024
app.config["SESSION_COOKIE_NAME"] = "nkrc_pr_session"      # the ES app and the hub run on the same host: keep cookies apart
app.config["HUB_LINK"] = None                                # set by the NKRC hub: fn(record_id) -> {"label","url"} | None


@app.context_processor
def _hub_context():
    fn = app.config.get("HUB_LINK")
    rid = (request.view_args or {}).get("rid")
    try:
        return {"hub_link": fn(rid) if (fn and rid) else None, "hub_on": bool(fn)}
    except Exception:  # noqa: BLE001
        return {"hub_link": None, "hub_on": bool(fn)}

CURRENCIES = ["USD", "GBP", "EUR", "INR", "JPY", "CHF", "AUD", "CAD"]
FORM_TEXT_FIELDS = [f for f in db.RECORD_FIELDS if f not in db.REAL_FIELDS and f != "most_urgent"]


# --------------------------------------------------------------------------- helpers
def rec_from_form(form) -> tuple[dict, list[dict]]:
    rec = {k: (form.get(k) or "").strip() for k in db.RECORD_FIELDS if k != "most_urgent"}
    rec["most_urgent"] = 1 if form.get("most_urgent") else 0
    rec["overrides"] = {k[3:]: form.get(k, "").strip() for k in ("ov_gst_fc", "ov_main_inr", "ov_gst_inr", "ov_total_inr")
                        if form.get(k, "").strip()}
    raw_tabs = form.get("es_tables_json", "").strip()
    if raw_tabs:                                      # an empty / broken field never wipes tables that are already saved
        try:
            tabs = es_tables.normalize(json.loads(raw_tabs))
            if tabs:
                rec["es_tables"] = tabs
        except (ValueError, TypeError):
            pass
    if "use_es_tables_present" in form:
        rec["use_es_tables"] = 1 if form.get("use_es_tables") else 0
    parts, labels, periods, amounts = (form.getlist(n) for n in ("line_part", "line_label", "line_period", "line_amount"))
    lines = [{"part": p or "CSIR", "inst_label": l, "period": pe, "amount": a}
             for p, l, pe, a in zip(parts, labels, periods, amounts) if (l or pe or a)]
    if not rec["financial_year"]:
        rec["financial_year"] = default_financial_year(rec.get("pr_date"), int(rec["year"] or datetime.now().year))
    return rec, lines


def all_publishers_json() -> str:
    return json.dumps(db.list_publishers(), ensure_ascii=False)


def form_context(rec: dict, lines: list[dict], **extra) -> dict:
    parts_cfg = db.get_setting("parts")
    ctx = dict(rec=rec, lines=lines, publishers=db.list_publishers(), publishers_json=all_publishers_json(),
               currencies=CURRENCIES, gst_treatments=GST_TREATMENTS, payment_modes=PAYMENT_MODES,
               parts_cfg=parts_cfg, years=db.years_available(), sources=rec.get("_sources", {}), warnings=[],
               doc_ids=[], docs=[], generated=[], audit=[], record_id=rec.get("id"))
    ctx.update(extra)
    ctx["es_tables"] = rec.get("es_tables")
    ctx["es_tables_json"] = json.dumps(rec.get("es_tables") or "", ensure_ascii=False) if rec.get("es_tables") else ""
    es_docs = [d for d in (ctx.get("docs") or []) if d.get("kind") == "ES"]
    ctx["es_doc_id"] = es_docs[-1]["id"] if es_docs else None
    amounts = {p: D(rec.get(f"{PART_KEY[p]}_amount")) for p in PARTS}
    ctx["warnings"] = (list(ctx["warnings"]) + validate(rec, lines)
                       + es_tables.check(rec.get("es_tables"), lines, {p: a for p, a in amounts.items() if a > 0}))
    return ctx


def preview_payload(rec: dict, lines: list[dict]) -> dict:
    out = {"parts": [], "warnings": validate(rec, lines)}
    for p in PARTS:
        if D(rec.get(f"{PART_KEY[p]}_amount")) <= 0:
            continue
        d = derive(rec, p)
        out["parts"].append({
            "part": p, "ccy": d["ccy"], "main_fc": d["main_fc_s"], "gst_fc": d["gst_fc_s"], "total_fc": d["total_fc_s"],
            "main_inr": d["main_inr_s"], "gst_inr": d["gst_inr_s"], "total_inr": d["total_inr_s"],
            "total_inr_rounded": d["total_inr_rounded_s"], "words": d["total_fc_words"] if d["ccy"] != "INR" else d["total_inr_plain_words"],
            "foreign": d["foreign"]})
    return out


def _safe_under(path: Path, *roots: Path) -> Path:
    path = path.resolve()
    if not any(str(path).startswith(str(r.resolve())) for r in roots):
        abort(403)
    if not path.exists():
        abort(404)
    return path


def _abs(rel: str) -> Path:
    p = Path(rel)
    return p if p.is_absolute() else config.BASE_DIR / p


def save_upload(file, year: int, kind: str) -> tuple[Path, str]:
    folder = config.ES_ROOT / str(year) / "_source"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{datetime.now():%Y%m%d_%H%M%S}_{kind}_{secure_filename(file.filename) or kind + '.pdf'}"
    dest = folder / name
    file.save(dest)
    return dest, gen.sha256_file(dest)


# --------------------------------------------------------------------------- pages
@app.route("/")
def home():
    cfg = db.get_setting("ollama")
    status = {"ok": False, "models": [], "text": None, "vision": None, "error": None}
    try:
        models = oc.list_models(cfg["url"], timeout=3)
        t, v = oc.pick_models(models, cfg.get("text_model", ""), cfg.get("vision_model", ""))
        status.update(ok=True, models=models, text=t, vision=v)
    except oc.OllamaError as e:
        status["error"] = str(e)
    recent = db.list_records()[:6]
    return render_template("upload.html", status=status, cfg=cfg, years=db.years_available(), recent=recent,
                           this_year=datetime.now().year)


import threading
import time as _t

_JOBS: dict = {}


def _run_job(jid: str, year: int, paths: dict):
    job = _JOBS[jid]
    try:
        job["step"] = "Reading the PDFs and asking the AI (max about 70 s)..."
        res = extract.extract_documents(paths.get("ES"), paths.get("INVOICE"))
        if job.get("cancel"):
            return
        job["res"] = res
        job["state"] = "done"
    except Exception as e:  # noqa: BLE001
        job["state"] = "error"
        job["error"] = str(e)


@app.route("/extract", methods=["POST"])
def do_extract():
    year = int(request.form.get("year") or datetime.now().year)
    es_f, inv_f, fx_f = (request.files.get(n) for n in ("es", "invoice", "forex"))
    if not ((es_f and es_f.filename) or (inv_f and inv_f.filename)):
        flash("Please choose at least the ES or the invoice PDF.", "error")
        return redirect(url_for("home"))
    doc_ids, paths = [], {}
    for kind, f in (("ES", es_f), ("INVOICE", inv_f), ("FOREX", fx_f)):
        if f and f.filename:
            p, sha = save_upload(f, year, kind)
            paths[kind] = p
            doc_ids.append((kind, f.filename, p, sha))
    jid = secrets.token_hex(6)
    _JOBS[jid] = {"state": "running", "t0": _t.time(), "year": year, "doc_ids": doc_ids, "step": "Starting..."}
    threading.Thread(target=_run_job, args=(jid, year, paths), daemon=True).start()
    return render_template("extracting.html", jid=jid)


@app.route("/extract/<jid>/status")
def extract_status(jid):
    j = _JOBS.get(jid)
    if not j:
        return jsonify(state="gone")
    return jsonify(state=j["state"], step=j.get("step", ""), seconds=int(_t.time() - j["t0"]), error=j.get("error"))


@app.route("/extract/<jid>/cancel", methods=["POST"])
def extract_cancel(jid):
    j = _JOBS.get(jid)
    if j:
        j["cancel"] = True
    return redirect(url_for("record_new"))


@app.route("/extract/<jid>/result")
def extract_result(jid):
    j = _JOBS.get(jid)
    if not j or j["state"] != "done":
        flash("That extraction is not ready or has expired.", "error")
        return redirect(url_for("home"))
    year, doc_ids, res = j["year"], j["doc_ids"], j["res"]
    pre = extract.finalize_prefill(res, year_hint=year)
    rec = pre["record"]
    if rec.get("es_tables"):
        rec.setdefault("_sources", {})["es_tables"] = res["models"].get("ES tables") or "ES"
    rec["use_es_tables"] = 1
    rec["year"] = year if not res["record"].get("year") else res["record"]["year"]
    ids = []
    for kind, orig, p, sha in doc_ids:
        ids.append(db.add_document(None, kind, orig, gen.rel_to_base(p), sha, p.stat().st_size,
                                   res["texts"].get(kind), res["raw"].get({"ES": "es", "INVOICE": "invoice"}.get(kind, "x")),
                                   res["models"].get(kind)))
    existing = None
    if rec.get("pub_id") and rec.get("invoice_number"):
        existing = db.find_record(int(rec["year"]), int(rec["pub_id"]), rec["invoice_number"])
    warnings = list(res["warnings"])
    if existing:
        warnings.append(f"A record for this publisher/invoice already exists in {rec['year']} (#{existing['id']}). "
                        f"Saving will be refused - open it instead: {url_for('record_edit', rid=existing['id'])}")
    _JOBS.pop(jid, None)
    return render_template("form.html", **form_context(rec, pre["lines"], warnings=warnings, doc_ids=ids,
                                                       docs=[dict(kind=k, original_name=o, id=i) for (k, o, _, _), i in zip(doc_ids, ids)],
                                                       from_ai=True, existing=existing))


@app.route("/record/new")
def record_new():
    rec = {"year": datetime.now().year, "pr_date": datetime.now().strftime("%Y-%m-%d"), "currency_type": "USD",
           "payment_mode": "WIRE", "gst_treatment": "RCM", "series": "CSIR"}
    rec["financial_year"] = default_financial_year(rec["pr_date"], rec["year"])
    rec["budget_head_csir"] = db.get_setting("parts")["CSIR"]["budget_head"]
    return render_template("form.html", **form_context(rec, []))


@app.route("/record/<int:rid>")
def record_edit(rid):
    got = db.get_record(rid)
    if not got:
        abort(404)
    rec, lines = got
    docs = db.list_documents(rid)
    gens = db.generated_for(rid)
    return render_template("form.html", **form_context(rec, lines, record_id=rid, docs=docs, generated=gens,
                                                       audit=db.audit_for("payment_requests", rid, 80)))


@app.route("/record/save", methods=["POST"])
def record_save():
    rec, lines = rec_from_form(request.form)
    rid = int(request.form["record_id"]) if request.form.get("record_id") else None
    doc_ids = [int(x) for x in request.form.getlist("doc_id") if x.isdigit()]
    new_pub = request.form.get("new_publisher", "").strip()
    try:
        # publisher: new one typed, or existing selected
        if new_pub:
            pid = db.save_publisher({
                "pub_id": int(rec["pub_id"]) if rec["pub_id"].isdigit() and not db.get_publisher(int(rec["pub_id"])) else None,
                "name": new_pub, "pay_to": rec["pay_to"], "address": rec["publisher_address"],
                "bank_account_name": rec["bank_account_name"], "bank_account_holder": rec["bank_account_holder"],
                "bank_address": rec["bank_address"], "bank_number": rec["bank_number"], "aba_number": rec["aba_number"],
                "sort_code_bic": rec["sort_code_bic"], "fax_tax_info": rec["fax_tax_info"],
                "default_currency": rec["currency_type"], "default_payment_mode": rec["payment_mode"],
                "default_gst_treatment": rec["gst_treatment"], "default_gst_rate": rec["gst_rate"] or None,
                "default_series": rec["series"] or "CSIR"})
            rec["pub_id"] = str(pid)
            rec["publisher_name"] = new_pub
            flash(f"New publisher '{new_pub}' created with Pub ID {pid}.", "ok")
        elif not rec["pub_id"].isdigit() or not db.get_publisher(int(rec["pub_id"])):
            flash("Choose an existing publisher or type a new publisher name.", "error")
            return render_template("form.html", **form_context(rec, lines, record_id=rid, doc_ids=doc_ids))
        elif request.form.get("update_publisher"):
            pub = db.get_publisher(int(rec["pub_id"]))
            pub.update({"pay_to": rec["pay_to"], "address": rec["publisher_address"],
                        "bank_account_name": rec["bank_account_name"], "bank_account_holder": rec["bank_account_holder"],
                        "bank_address": rec["bank_address"], "bank_number": rec["bank_number"],
                        "aba_number": rec["aba_number"], "sort_code_bic": rec["sort_code_bic"],
                        "fax_tax_info": rec["fax_tax_info"]})
            db.save_publisher(pub)
            flash("Publisher master updated with these bank details (earlier years keep their own snapshot).", "ok")
        if not rec["publisher_name"]:
            rec["publisher_name"] = db.get_publisher(int(rec["pub_id"]))["name"]
        rid = db.save_record(rec, lines, record_id=rid)
    except Exception as e:  # noqa: BLE001
        msg = "A record for this year + publisher + invoice number already exists." if "UNIQUE" in str(e) else str(e)
        flash(f"Not saved: {msg}", "error")
        return render_template("form.html", **form_context(rec, lines, record_id=rid, doc_ids=doc_ids))
    if doc_ids:
        db.attach_documents(doc_ids, rid)
    flash(f"Saved record #{rid} to the database.", "ok")
    if request.form.get("action") == "generate":
        return redirect(url_for("record_generate", rid=rid), code=307)
    return redirect(url_for("record_edit", rid=rid))


def _t_to_lines(v):
    if isinstance(v, str):
        return v
    return "\n".join(" | ".join(x) if isinstance(x, (list, tuple)) else str(x) for x in v)


def _t_from_lines(default, txt: str):
    if isinstance(default, str):
        return txt.replace("\r\n", "\n")
    rows = [ln for ln in txt.replace("\r\n", "\n").split("\n")]
    if default and isinstance(default[0], (list, tuple)):
        n = len(default[0])
        return [([c.strip() for c in ln.split("|")] + [""] * n)[:n] for ln in rows if ln.strip()]
    return [ln for ln in rows if ln.strip() != "" or True][: max(len(rows), 0)]


def _group_of(key: str) -> str:
    names = {"note": "1. Forwarding note", "om": "2. Office memorandum", "an1": "Annexure I", "dec": "Declaration",
             "f1": "Form (declaration)", "a2": "Form A2", "v": "Voucher / bill", "bill": "Bill", "pay": "Payment"}
    pre = re.split(r"[_\d]", key, 1)[0]
    return names.get(pre, "Other / common: " + pre if pre else "Other")


@app.route("/record/<int:rid>/editor", methods=["GET", "POST"])
def record_editor(rid):
    from ..pr_engine.text_defaults import TEXT as DEF
    got = db.get_record(rid)
    if not got:
        abort(404)
    rec, lines = got
    if request.method == "POST":
        ov = {}
        for k, d in DEF.items():
            if f"t__{k}" in request.form:
                new = _t_from_lines(d, request.form[f"t__{k}"])
                if isinstance(d, list) and not isinstance(d[0] if d else "", (list, tuple)):
                    new = [x for x in request.form[f"t__{k}"].replace("\r\n", "\n").split("\n") if x.strip()]
                if new != d:
                    ov[k] = new
        db.set_text_overrides(rid, ov)
        tj = request.form.get("tables_json")
        if tj:
            try:
                tabs = json.loads(tj)
                tabs["mode"] = "text" if request.form.get("print_typed") else ("picture" if (tabs.get("main") or {}).get("image") else "text")
                db.set_es_tables(rid, tabs)
            except ValueError:
                flash("The table data could not be read; tables were not changed.", "error")
        flash(f"Saved {len(ov)} wording change(s).", "ok")
        if request.form.get("action") == "generate":
            record_generate(rid)
        return redirect(url_for("record_editor", rid=rid))
    cur = rec.get("text_overrides") or {}
    groups: dict = {}
    for k, d in DEF.items():
        v = cur.get(k, d)
        groups.setdefault(_group_of(k), []).append({"key": k, "value": _t_to_lines(v), "default": _t_to_lines(d),
                                                    "changed": k in cur, "is_list": not isinstance(d, str)})
    tabs = rec.get("es_tables") or {"mode": "text", "main": {"rows": []}, "main_note": "", "plans": []}
    return render_template("editor.html", rec=rec, rid=rid, groups=groups, tables=tabs, gens=db.generated_for(rid))


@app.route("/record/<int:rid>/generate", methods=["POST", "GET"])
def record_generate(rid):
    attach = request.form.get("attach", "1") != "0"
    try:
        results = gen.generate(rid, attach=attach)
    except Exception as e:  # noqa: BLE001
        flash(f"Generation failed: {e}", "error")
        return redirect(url_for("record_edit", rid=rid))
    if not results:
        flash("No part has an amount, so nothing was generated.", "error")
    for r in results:
        if r["error"]:
            flash(f"{r['part']}: PR script written to {gen.rel_to_base(r['py'])} but running it failed:\n{r['error']}", "error")
        else:
            flash(f"{r['part']}: {gen.rel_to_base(r['py'])} - {r['note']}; PDF ready.", "ok")
    return redirect(url_for("record_edit", rid=rid))


@app.route("/record/<int:rid>/reread-tables", methods=["POST"])
def record_reread_tables(rid):
    docs = [d for d in db.list_documents(rid) if d["kind"] == "ES" and d.get("stored_path")]
    if not docs:
        flash("This record has no stored ES to read the tables from.", "error")
        return redirect(url_for("record_edit", rid=rid))
    cfg = db.get_setting("ollama")
    warnings: list[str] = []
    path = _abs(docs[-1]["stored_path"])
    doc = extract.read_pdf(path, int(cfg.get("max_scan_pages", 3)), int(cfg.get("scan_dpi", 160)))
    tabs, how = extract.extract_es_tables(path, doc, cfg, warnings)
    for w in warnings:
        flash(w, "error")
    if tabs:
        db.set_es_tables(rid, tabs)
        flash(f"ES tables copied from the stored ES ({how}). Check them below, then regenerate the PR.", "ok")
    return redirect(url_for("record_edit", rid=rid))


@app.route("/record/<int:rid>/delete", methods=["POST"])
def record_delete(rid):
    db.set_deleted(rid, True)
    flash(f"Record #{rid} hidden (soft-deleted). It is still in the database and can be restored.", "ok")
    return redirect(url_for("records"))


@app.route("/record/<int:rid>/restore", methods=["POST"])
def record_restore(rid):
    db.set_deleted(rid, False)
    return redirect(url_for("record_edit", rid=rid))


@app.route("/records")
def records():
    year = request.args.get("year", type=int)
    pub = request.args.get("pub", type=int)
    q = request.args.get("q", "").strip() or None
    show_deleted = bool(request.args.get("deleted"))
    rows = db.list_records(year, pub, q, include_deleted=show_deleted)
    for r in rows:
        r["parts"] = [p for p in PARTS if D(r.get(f"{PART_KEY[p]}_amount")) > 0]
    return render_template("records.html", rows=rows, years=db.years_available(), publishers=db.list_publishers(False),
                           sel_year=year, sel_pub=pub, q=q or "", show_deleted=show_deleted)


@app.route("/file/<int:gid>/<kind>")
def file_download(gid, kind):
    with db.session() as conn:
        row = conn.execute("SELECT * FROM generated_files WHERE id=?", (gid,)).fetchone()
    if not row:
        abort(404)
    rel = row["pdf_path"] if kind == "pdf" else row["py_path"]
    if not rel:
        abort(404)
    p = _safe_under(_abs(rel), config.BASE_DIR, config.ES_ROOT)
    return send_file(p, as_attachment=(kind != "pdf"), download_name=p.name)


@app.route("/es-image")
def es_image():
    rel = request.args.get("p", "")
    if not rel.lower().endswith(".png"):
        abort(404)
    return send_file(_safe_under(es_tables.abs_path(rel), config.BASE_DIR, config.ES_ROOT), mimetype="image/png")


@app.route("/doc/<int:did>/page/<int:n>.png")
def doc_page_image(did, n):
    d = db.get_document(did)
    if not d:
        abort(404)
    import pymupdf
    path = _safe_under(_abs(d["stored_path"]), config.BASE_DIR, config.ES_ROOT)
    doc = pymupdf.open(str(path))
    if n >= len(doc):
        abort(404)
    png = doc[n].get_pixmap(dpi=110).tobytes("png")
    from flask import Response
    return Response(png, mimetype="image/png")


@app.route("/doc/<int:did>/crop", methods=["POST"])
def doc_crop(did):
    """The user marked a table on the ES page: cut it out and return the picture's path."""
    d = db.get_document(did)
    if not d:
        abort(404)
    from .. import es_picture
    j = request.get_json(force=True, silent=True) or {}
    kind = "main" if j.get("kind") == "main" else "plan"
    src = _safe_under(_abs(d["stored_path"]), config.BASE_DIR, config.ES_ROOT)
    out = src.parent / f"{src.stem}_tbl_hand_{kind}_{datetime.now():%H%M%S}.png"
    try:
        es_picture.crop_region(src, int(j.get("page", 0)), (j["x0"], j["y0"], j["x1"], j["y1"]), out)
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": str(e)}), 400
    return jsonify({"image": es_tables.rel_path(out), "kind": kind})


@app.route("/doc/<int:did>")
def doc_download(did):
    d = db.get_document(did)
    if not d:
        abort(404)
    p = _safe_under(_abs(d["stored_path"]), config.BASE_DIR, config.ES_ROOT)
    return send_file(p, download_name=d["original_name"])


@app.route("/api/preview", methods=["POST"])
def api_preview():
    rec, lines = rec_from_form(request.form)
    return jsonify(preview_payload(rec, lines))


# --------------------------------------------------------------------------- publishers / settings
@app.route("/publishers", methods=["GET", "POST"])
def publishers():
    if request.method == "POST":
        f = request.form
        data = {k: f.get(k, "").strip() for k in db.PUBLISHER_FIELDS if k not in ("active", "default_gst_rate")}
        data["default_gst_rate"] = f.get("default_gst_rate", "").strip() or None
        data["active"] = 1 if f.get("active") else 0
        data["pub_id"] = int(f["pub_id"]) if f.get("pub_id", "").isdigit() else None
        if not data["name"]:
            flash("Publisher name is required.", "error")
        else:
            try:
                pid = db.save_publisher(data)
                flash(f"Saved publisher {pid}.", "ok")
            except Exception as e:  # noqa: BLE001
                flash(f"Not saved: {e}", "error")
        return redirect(url_for("publishers"))
    sel = request.args.get("edit", type=int)
    return render_template("publishers.html", pubs=db.list_publishers(False), sel=db.get_publisher(sel) if sel else None,
                           next_id=db.next_pub_id(), currencies=CURRENCIES, gst_treatments=GST_TREATMENTS,
                           payment_modes=PAYMENT_MODES)


@app.route("/settings", methods=["GET", "POST"])
def settings():
    keys = ["ollama", "org", "signatories", "parts"]
    if request.method == "POST":
        for k in keys:
            raw = request.form.get(k, "")
            try:
                val = json.loads(raw)
                assert isinstance(val, dict)
            except Exception:  # noqa: BLE001
                flash(f"'{k}' is not valid JSON - not saved.", "error")
                continue
            db.set_setting(k, val)
        flash("Settings saved.", "ok")
        return redirect(url_for("settings"))
    return render_template("settings.html", data={k: json.dumps(db.get_setting(k), indent=2, ensure_ascii=False) for k in keys},
                           db_path=str(config.DB_PATH), es_root=str(config.ES_ROOT))


@app.template_filter("dmy")
def dmy(v):
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", v or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else (v or "")


@app.template_filter("num")
def num_filter(v):
    if v is None or v == "":
        return ""
    if isinstance(v, float):
        return str(int(v)) if v == int(v) else repr(v)
    return v


@app.template_filter("inr")
def inr(v):
    return fmt_indian(v) if v not in (None, "") else ""


def main(host="127.0.0.1", port=5000):
    db.init_db()
    print(f"\n  NKRC PR generator  ->  http://{host}:{port}\n  Database: {config.DB_PATH}\n  PR scripts: {config.ES_ROOT}\n")
    app.run(host=host, port=port, debug=False)
