"""The start window + dashboard.  Mounted at  /  ; the ES app is at /es  and the PR app at /pr."""
from __future__ import annotations

import secrets

from flask import Flask, abort, flash, redirect, render_template, request, url_for

from . import links as hublinks
from . import model
from .create import attach_es_scan, create_pr, find_publisher, prefill, set_native_tables

app = Flask(__name__, template_folder="templates", static_folder="static", static_url_path="/hub-static")
app.secret_key = secrets.token_hex(16)
app.config["SESSION_COOKIE_NAME"] = "nkrc_hub_session"
app.config["MAX_CONTENT_LENGTH"] = 80 * 1024 * 1024


def _es(es_id: int) -> dict:
    for e in model.load_es():
        if e["id"] == es_id:
            return e
    abort(404)


@app.template_filter("inr")
def inr(v):
    """Indian digit grouping (₹ 2,24,28,390)."""
    from decimal import Decimal
    from nkrc.money import fmt_indian
    try:
        return "₹ " + fmt_indian(Decimal(str(round(float(v), 0)))).split(".")[0]
    except Exception:  # noqa: BLE001
        return ""


@app.template_filter("money")
def money(v):
    try:
        return f"{float(v):,.2f}"
    except (TypeError, ValueError):
        return ""


@app.route("/")
def home():
    data = model.build()
    waiting = [r for r in data["rows"] if r["stage"] == "es_done"]
    return render_template("home.html", d=data, stages=model.STAGES, waiting=waiting, parts=model.PARTS)


@app.route("/hub/pr-start")
def pr_start():
    data = model.build()
    waiting = [r for r in data["rows"] if r["stage"] == "es_done"]
    return render_template("pr_start.html", waiting=waiting)


@app.route("/hub/es/<int:es_id>/create-pr", methods=["GET", "POST"])
def es_create_pr(es_id):
    es = _es(es_id)
    if not es["done"]:
        flash("This ES is not finished yet - generate it first, then create the Payment Release.", "error")
        return redirect(url_for("home"))
    from nkrc import db as pr_db
    pub = find_publisher(es)
    if request.method == "GET":
        pubs = pr_db.list_publishers()
        preview = prefill(es, pub)[0] if pub else None
        return render_template("create_pr.html", es=es, pub=pub, pubs=pubs, preview=preview)
    chosen = request.form.get("pub_id", "")
    if chosen.isdigit():
        pub = pr_db.get_publisher(int(chosen)) or pub
    if not pub:
        new_name = request.form.get("new_publisher", "").strip() or es["publisher"] or es["vendor"]
        if not new_name:
            flash("Choose the publisher (or type its name) first.", "error")
            return redirect(url_for("es_create_pr", es_id=es_id))
        pid = pr_db.save_publisher({"name": new_name, "default_currency": es["currency"] or "USD"})
        pub = pr_db.get_publisher(pid)
        flash(f"Publisher '{new_name}' added to the PR publishers list - add its bank details on the PR page.", "ok")
    elif chosen.isdigit() and request.form.get("remember") and es["publisher"]:
        aliases = [a for a in (pub.get("aliases") or "").split(";") if a]
        if es["publisher"] not in aliases:
            pub["aliases"] = ";".join(aliases + [es["publisher"]])
            pr_db.save_publisher(pub)
    try:
        rid, created = create_pr(es, pub)
    except Exception as e:  # noqa: BLE001
        flash(f"Could not create the Payment Release: {e}", "error")
        return redirect(url_for("es_create_pr", es_id=es_id))
    f = request.files.get("es_scan")
    if f and f.filename:
        for w in attach_es_scan(rid, f, int(es["year"]) if str(es["year"]).isdigit() else 2026, replace_tables=False):
            flash(w, "ok")
    if created:
        _generate_pr(rid)      # make the real PDF straight away - the user expects the final PR, not a draft
    else:
        flash("A Payment Release for this publisher/invoice already existed - it is now linked to this ES.", "ok")
    return redirect("/pr/record/%d" % rid)


def _generate_pr(rid: int) -> bool:
    from nkrc import generator as gen
    try:
        results = gen.generate(rid, attach=True)
    except Exception as e:  # noqa: BLE001
        flash(f"The PR draft is saved but could not be generated yet: {e}. Open it, fix the highlighted fields and press Generate.", "error")
        return False
    ok = False
    for r in results:
        if r["error"]:
            flash(f"{r['part']}: could not make the PDF - {r['error'][:300]}", "error")
        else:
            ok = True
            flash(f"{r['part']}: final PR PDF ready - open it from 'Generated PR files' below.", "ok")
    if not results:
        flash("No part has an amount, so nothing could be generated - fill the amounts and press Generate.", "error")
    return ok


@app.route("/hub/pr/<int:pr_id>/generate", methods=["POST"])
def pr_generate(pr_id):
    _generate_pr(pr_id)
    return redirect(request.form.get("next") or ("/pr/record/%d#files" % pr_id))


@app.route("/hub/pr/<int:pr_id>/attach-es", methods=["POST"])
def pr_attach_es(pr_id):
    f = request.files.get("es_scan")
    from nkrc import db as pr_db
    got = pr_db.get_record(pr_id)
    if not got or not (f and f.filename):
        flash("Choose the ES scan (PDF) to attach.", "error")
        return redirect(url_for("home"))
    linked = any(l["pr_id"] == pr_id for l in hublinks.all_links())
    for w in attach_es_scan(pr_id, f, int(got[0]["year"] or 2026), replace_tables=not linked):
        flash(w, "ok")
    return redirect("/pr/record/%d" % pr_id)


@app.route("/hub/pr/<int:pr_id>/tables-from-es", methods=["POST"])
def pr_tables_from_es(pr_id):
    """Replace the OM tables of a linked PR by the ES tool's own tables (real tables, not a picture)."""
    l = next((x for x in hublinks.all_links() if x["pr_id"] == pr_id), None)
    es = next((e for e in model.load_es() if l and e["id"] == l["es_case_id"]), None)
    if not es or not es["done"] or not set_native_tables(pr_id, es):
        flash("This PR is not linked to a finished ES made in this system, so there are no ES tables to copy.", "error")
        return redirect(url_for("home"))
    flash("The Office Memorandum will now print the ES's own tables (real tables, sharp at any size). Regenerate the PR to see them.", "ok")
    return redirect("/pr/record/%d" % pr_id)


@app.route("/hub/link", methods=["POST"])
def link():
    try:
        es_id, pr_id = int(request.form["es_id"]), int(request.form["pr_id"])
    except (KeyError, ValueError):
        abort(400)
    hublinks.add(es_id, pr_id, "manual")
    flash("Linked.", "ok")
    return redirect(url_for("home"))


@app.route("/hub/unlink", methods=["POST"])
def unlink():
    try:
        hublinks.remove(int(request.form["pr_id"]))
    except (KeyError, ValueError):
        abort(400)
    flash("Link removed.", "ok")
    return redirect(url_for("home"))


@app.route("/hub/compare/<int:es_id>/<int:pr_id>")
def compare(es_id, pr_id):
    es = _es(es_id)
    pr = next((p for p in model.load_pr() if p["id"] == pr_id), None)
    if not pr:
        abort(404)
    rows = [("Publisher", es["publisher"] or es["vendor"], pr["publisher"]), ("Year", es["year"], pr["year"]),
            ("ES number", es["es_number"], pr["es_number"]), ("ES date", model.dmy(es["es_date"]), model.dmy(pr["es_date"])),
            ("Invoice number", es["invoice_no"], pr["invoice_no"]),
            ("Invoice date", model.dmy(es["invoice_date"]), model.dmy(pr["invoice_date"])),
            ("Currency", es["currency"], pr["currency"])]
    for part in model.PARTS:
        rows.append((f"{part} amount", money(es["amounts"][part]) if es["amounts"][part] else "", money(pr["amounts"][part]) if pr["amounts"][part] else ""))
    norm = {"ES number": lambda v: model.es_key(v) or v, "Invoice number": model.norm_inv,
            "ES date": model.iso_date, "Invoice date": model.iso_date}
    out = []
    for label, a, b in rows:
        f = norm.get(label, lambda v: str(v or "").strip().lower())
        out.append((label, a, b, (not a and not b) or f(a) == f(b)))
    return render_template("compare.html", es=es, pr=pr, rows=out)


# --------------------------------------------------------------------------- hooks used by the two apps' banners
def es_banner(case_id):
    es = next((e for e in model.build()["es_list"] if e["id"] == case_id), None)
    if not es or not es["done"]:
        return None
    data = model.build()
    row = next((r for r in data["rows"] if r["es"] and r["es"]["id"] == case_id), None)
    if row and row["prs"]:
        p = row["prs"][0]
        return {"label": "Payment Release for this ES:", "url": "/pr/record/%d" % p["id"],
                "link_text": f"Open PR #{p['id']} ({'generated' if p['status'] == 'generated' else 'draft'})"}
    return {"label": "This ES is finished.", "url": "/hub/es/%d/create-pr" % case_id, "link_text": "Create the Payment Release from it →"}


def pr_banner(rid):
    from . import links as L
    for l in L.all_links():
        if l["pr_id"] == rid:
            es = next((e for e in model.load_es() if e["id"] == l["es_case_id"]), None)
            if es:
                return {"label": "Linked Expenditure Sanction:", "url": "/es/result/%d" % es["id"],
                        "link_text": es["es_number"] or f"ES case {es['id']}",
                        "compare_url": "/hub/compare/%d/%d" % (es["id"], rid)}
    return {"label": "Not linked to an Expenditure Sanction.", "url": "/#unlinked", "link_text": "Link it on the dashboard"}
