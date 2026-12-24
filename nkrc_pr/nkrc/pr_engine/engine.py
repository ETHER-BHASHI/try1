"""PR PDF engine (ReportLab).

build_pr(DATA, TEXT, out, pages=None, attachments=None) renders the PR bundle:

  INR payment  : note, om, voucher, bill, bill_cert
  foreign wire : note, om, exemption_letter, annexure_1, declaration, voucher, bill, form1, bill_cert, form_a2

All wording comes from TEXT (editable per generated script); all numbers come from DATA via
nkrc.compute.derive_core, so a PR script recomputes everything if you change the rate or amounts.
"""
from __future__ import annotations

import re
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, Image, KeepInFrame, PageBreak, PageTemplate,
                                Paragraph, Spacer, Table, TableStyle)

from .. import config
from ..compute import derive_core
from ..money import fmt_indian, amount_in_words
from . import a2_form

PAGES_INR = ["note", "om", "voucher", "bill", "bill_cert"]
PAGES_FOREIGN = ["note", "om", "exemption_letter", "annexure_1", "declaration", "voucher", "bill",
                 "form1", "bill_cert", "form_a2"]

PAGE_W, PAGE_H = A4
MARGIN_X, MARGIN_TOP, MARGIN_BOTTOM = 1.9 * cm, 1.0 * cm, 1.1 * cm
FRAME_W = PAGE_W - 2 * MARGIN_X
FRAME_H = PAGE_H - MARGIN_TOP - MARGIN_BOTTOM - 0.2 * cm

# --------------------------------------------------------------------------- fonts / styles
_fonts_ready = False


def _register_fonts():
    global _fonts_ready
    if _fonts_ready:
        return
    fd = config.FONT_DIR
    for name, fn in [("Serif", "LiberationSerif-Regular.ttf"), ("Serif-Bold", "LiberationSerif-Bold.ttf"),
                     ("Serif-Italic", "LiberationSerif-Italic.ttf"), ("Serif-BoldItalic", "LiberationSerif-BoldItalic.ttf"),
                     ("Rupee", "DejaVuSerif.ttf"), ("RupeeB", "DejaVuSerif-Bold.ttf"), ("Tick", "DejaVuSans.ttf")]:
        pdfmetrics.registerFont(TTFont(name, str(fd / fn)))
    pdfmetrics.registerFontFamily("Serif", normal="Serif", bold="Serif-Bold", italic="Serif-Italic",
                                  boldItalic="Serif-BoldItalic")
    _fonts_ready = True


def _styles() -> dict[str, ParagraphStyle]:
    base = dict(fontName="Serif", fontSize=10.5, leading=14, textColor=colors.black)
    S = {}

    def add(name, **kw):
        S[name] = ParagraphStyle(name, **{**base, **kw})

    add("body", spaceAfter=7)
    add("just", alignment=TA_JUSTIFY, spaceAfter=7)
    add("left", alignment=TA_LEFT)
    add("center", alignment=TA_CENTER)
    add("right", alignment=TA_RIGHT)
    add("h_center", alignment=TA_CENTER, fontName="Serif-Bold", fontSize=11.5, leading=15)
    add("dird", alignment=TA_CENTER, fontName="Serif-Bold", fontSize=10.5, leading=13)
    add("nkrc", alignment=TA_CENTER, fontName="Serif-Bold", fontSize=11, leading=14)
    add("small", fontSize=8.5, leading=10.5)
    add("tiny", fontSize=7.4, leading=8.6)
    add("cell", fontSize=8.4, leading=10.2)
    add("cellc", fontSize=8.4, leading=10.2, alignment=TA_CENTER)
    add("cellr", fontSize=8.4, leading=10.2, alignment=TA_RIGHT)
    add("cellb", fontSize=8.4, leading=10.2, fontName="Serif-Bold", alignment=TA_CENTER)
    add("cellbl", fontSize=8.4, leading=10.2, fontName="Serif-Bold")
    add("code", fontSize=7.4, leading=8.6)
    add("codeb", fontSize=7.4, leading=8.6, fontName="Serif-Bold")
    add("urgent", alignment=TA_RIGHT, fontName="Serif-Bold", fontSize=13, leading=16,
        textColor=colors.HexColor("#1f4fbf"))
    return S


# --------------------------------------------------------------------------- text helpers
class _Safe(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def _rupee(markup: str, bold: bool = False) -> str:
    """Swap the rupee sign to a font that has the glyph (Liberation Serif has none)."""
    if "₹" not in markup:
        return markup
    out, b = [], bold
    for tok in re.split(r"(<[^>]+>)", markup):
        if tok.startswith("<"):
            low = tok.lower()
            if low in ("<b>", "<strong>"):
                b = True
            elif low in ("</b>", "</strong>"):
                b = bold
            out.append(tok)
        else:
            font = "RupeeB" if b else "Rupee"
            out.append(tok.replace("₹", f'<font name="{font}">₹</font>'))
    return "".join(out)


def _dmy(iso_or_text: str | None) -> str:
    """2026-08-27 -> 27-08-2026 (anything else is returned untouched)."""
    s = (iso_or_text or "").strip()
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s)
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else s


# --------------------------------------------------------------------------- context
def build_context(DATA: dict) -> dict:
    """Everything a template may reference, as plain (un-escaped) strings."""
    part = DATA.get("part", "CSIR")
    org, sign = DATA.get("org", {}), DATA.get("sign", {})
    pcfg = DATA.get("part_cfg", {})
    parts_all = DATA.get("parts_all", {})
    d = derive_core(DATA.get("part_amount"), DATA.get("currency"), DATA.get("exchange_rate"), DATA.get("gst_rate"),
                    DATA.get("gst_treatment"), DATA.get("payment_mode"), DATA.get("overrides"), part)
    ccy = d["ccy"]
    wire = d["payment_mode"] == "WIRE"
    year = str(DATA.get("year", ""))
    fy = DATA.get("financial_year") or ""
    fy_long = fy
    m = re.fullmatch(r"(\d{4})-(\d{2})", fy)
    if m:
        fy_long = f"{m.group(1)}-{m.group(1)[:2]}{m.group(2)}"
    pub_id = DATA.get("pub_id", "")
    series = DATA.get("series") or pcfg.get("series", part)
    prefix = org.get("file_prefix", "NKRC/08")
    head, _, tail = prefix.partition("/")
    file_no = DATA.get("file_no") or f"{prefix}({pub_id})/{series}/{year}/PR"
    om_no = DATA.get("om_no") or f"{head}/OM/{tail}({pub_id})/{series}/{year}/PR"
    exempt_no = DATA.get("exempt_no") or f"{prefix}({pub_id})/{series}/{year}/{fy}"

    c = {
        "part": part, "part_label": pcfg.get("label", f"{part} Part"), "inst_desc": pcfg.get("inst_desc", ""),
        "budget_head": pcfg.get("budget_head", ""), "head_desc": pcfg.get("head_desc", ""),
        "project_code": org.get("project_code", ""), "project_title": org.get("project_title", ""),
        "file_no": file_no, "om_no": om_no, "exempt_no": exempt_no,
        "pr_date": _dmy(DATA.get("pr_date")), "year": year, "fy": fy, "fy_long": fy_long,
        "publisher_name": DATA.get("publisher_name", ""), "beneficiary": DATA.get("beneficiary", ""),
        "publisher_address": DATA.get("publisher_address", ""),
        "seller_address": DATA.get("publisher_address") or DATA.get("beneficiary", ""),
        "invoice_number": DATA.get("invoice_number", ""), "invoice_date": _dmy(DATA.get("invoice_date")),
        "subscription_period": DATA.get("subscription_period", ""),
        "agreement_period": DATA.get("agreement_period") or DATA.get("subscription_period", ""),
        "lab_no": DATA.get("lab_no", ""),
        "ccy": ccy, "fx": d["fx_text"], "forex_date": _dmy(DATA.get("forex_date")), "gst_rate": d["gst_rate_text"],
        "pay_ccy": ccy if wire else "INR", "pay_through": "Wire Transfer" if wire else "NEFT/RTGS",
        "main_fc": d["main_fc_s"], "gst_fc": d["gst_fc_s"], "total_fc": d["total_fc_s"],
        "main_inr": d["main_inr_s"], "gst_inr": d["gst_inr_s"], "total_inr": d["total_inr_s"],
        "total_inr_rounded": d["total_inr_rounded_s"],
        "main_fc_label": f"{ccy} {d['main_fc_s']}", "gst_fc_label": f"{ccy} {d['gst_fc_s']}",
        "total_fc_label": f"{ccy} {d['total_fc_s']}",
        "total_inr_rounded_label": f"INR {d['total_inr_rounded_s']}",
        "main_fc_words": d["main_fc_words"], "gst_fc_words": d["gst_fc_words"], "total_fc_words": d["total_fc_words"],
        "total_inr_words": d["total_inr_words"], "total_inr_rounded_words": d["total_inr_rounded_words"],
        "bh_csir": parts_all.get("CSIR", {}).get("budget_head", ""),
        "bh_dst": parts_all.get("DST", {}).get("budget_head", ""),
        "bh_moes": parts_all.get("MoES", {}).get("budget_head", ""),
        "scientist_name": sign.get("scientist_name", ""), "scientist_desig": sign.get("scientist_desig", ""),
        "coordinator_name": sign.get("coordinator_name", ""), "coordinator_desig": sign.get("coordinator_desig", ""),
        "coordinator_title": sign.get("coordinator_title", ""),
    }
    for k in ("applicant_name", "applicant_address", "ie_code", "bank_account_no", "pan", "imported_goods", "place",
              "fx_bank_name", "fx_bank_manager", "fx_bank_branch", "fx_bank_city",
              "a2_applicant_name", "a2_nationality", "a2_address"):
        c[k] = org.get(k, "")
    c["fx_bank_name_upper"] = c["fx_bank_name"].upper()
    c["fx_bank_branch_upper"] = c["fx_bank_branch"].upper()

    # payment-mode dependent labels
    if wire:
        c["pay_label"] = c["main_fc_label"]
        c["bill_label"], c["bill_words"] = c["total_fc_label"], d["total_fc_words"]
        c["voucher_label"], c["voucher_words"] = c["total_fc_label"], d["total_fc_words"]
        c["bill_admit_label"] = c["main_fc_label"]
    else:
        c["pay_label"] = f"INR {d['total_inr_s']}"
        c["bill_label"] = f"INR {d['total_inr_s']}"
        c["bill_words"] = amount_in_words(d["total_inr"], "INR")
        c["voucher_label"] = f"INR {d['total_inr_rounded_s']}"
        c["voucher_words"] = d["total_inr_rounded_words"]
        c["bill_admit_label"] = f"INR {d['total_inr_rounded_s']}"
    c["pay_words"] = c["bill_words"]

    # struck-out clause in the Bill: the other two parts
    others = [p for p in ("CSIR", "DST", "MoES") if p != part]
    bits = [f"{parts_all.get(p, {}).get('budget_head', '')} for {parts_all.get(p, {}).get('inst_desc', p)}" for p in others]
    c["strike_other"] = "<strike>" + escape(" and ".join(bits)) + "</strike>"
    return c, d


# --------------------------------------------------------------------------- renderer
def _upgrade_old_wording(TEXT: dict) -> dict:
    """Scripts written before the wording change still carry the old sentences in their own TEXT block.  Bring the two
    that were changed up to date, so an old script also prints the new wording when it is run again."""
    import re
    T = dict(TEXT)
    na = T.get("note_agreement", "")
    if re.match(r"(?i)\s*agreement\b", na) and "{agreement_period}" in na:
        T["note_agreement"] = "Subscription period: {agreement_period}"
    if "<u>" in T.get("dec_nature", ""):
        T["dec_nature"] = T["dec_nature"].replace("<u>", "").replace("</u>", "")
    return T


class Renderer:
    def __init__(self, DATA: dict, TEXT: dict):
        _register_fonts()
        TEXT = _upgrade_old_wording(TEXT)
        self.DATA, self.TEXT = DATA, TEXT
        self.ctx, self.d = build_context(DATA)
        self.S = _styles()
        self.esc = _Safe({k: (str(v) if k == "strike_other" else escape(str(v))) for k, v in self.ctx.items()})
        self.raw = _Safe({k: str(v) for k, v in self.ctx.items()})
        self.wire = self.d["payment_mode"] == "WIRE"
        self.ccy = self.d["ccy"]
        self.foreign = self.d["foreign"]
        self.treat = self.d["treatment"]

    # -- text -------------------------------------------------------------
    def t(self, key: str) -> str:
        tpl = self.TEXT.get(key)
        if tpl is None:
            tpl = "{" + key + "}"
        if isinstance(tpl, (list, tuple)):
            return "<br/>".join(self.t_str(x) for x in tpl)
        return self.t_str(tpl)

    def t_str(self, tpl: str) -> str:
        return tpl.format_map(self.esc)

    def p(self, key_or_markup: str, style="body", *, literal=False, bold=False, **style_over) -> Paragraph:
        """key_or_markup: a TEXT key, or an inline template using {placeholders}.
        literal=True means 'already finished markup, do not format'."""
        if literal:
            markup = key_or_markup
        elif key_or_markup in self.TEXT:
            markup = self.t(key_or_markup)
        else:
            markup = self.t_str(key_or_markup)
        st = self.S[style] if isinstance(style, str) else style
        if style_over:
            st = ParagraphStyle("x", parent=st, **style_over)
        return Paragraph(_rupee(markup, bold or st.fontName.endswith("Bold")), st)

    def ptxt(self, markup: str, style="cell", **kw) -> Paragraph:
        return self.p(markup, style, literal=True, **kw)

    # -- building blocks --------------------------------------------------
    def letterhead(self, dird=True) -> list:
        img = Image(str(config.ASSET_DIR / "letterhead.png"), width=13.4 * cm, height=2.53 * cm)
        out = [img, Spacer(1, 3)]
        if dird:
            out.append(self.p("dird_line", "dird"))
        out.append(self.p("<u>%s</u>" % escape(self.TEXT["nkrc_line"]), "nkrc", literal=True))
        return out

    def no_date(self, no_key, date_key, no_size=9.2) -> Table:
        tb = Table([[self.p(no_key, "left", fontSize=no_size), self.p(date_key, "right", fontSize=10)]],
                   colWidths=[FRAME_W * 0.62, FRAME_W * 0.38])
        tb.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
        return tb

    def sig_coordinator(self, space=1.5, align="right") -> Table:
        lines = [Spacer(1, space * cm),
                 self.p("{coordinator_name}", "left", leading=12.5),
                 self.p("{coordinator_desig}", "left", leading=12.5),
                 self.p("{coordinator_title}", "left", leading=12.5)]
        tb = Table([[lines]], colWidths=[5.6 * cm], hAlign="RIGHT" if align == "right" else "LEFT")
        tb.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
        return tb

    def sig_pair(self, left_space=1.2, right_space=1.2, ddo=False) -> Table:
        left = [Spacer(1, left_space * cm), self.p("{scientist_name}", "left", leading=12.5),
                self.p("{scientist_desig}", "left", leading=12.5)]
        right = [Spacer(1, right_space * cm), self.p("{coordinator_name}", "left", leading=12.5),
                 self.p("{coordinator_desig}", "left", leading=12.5), self.p("{coordinator_title}", "left", leading=12.5)]
        tb = Table([[left, right]], colWidths=[FRAME_W * 0.73, FRAME_W * 0.27])
        tb.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
        return tb

    def grid(self, rows, widths, extra=None, repeat=0, font=None) -> Table:
        tb = Table(rows, colWidths=widths, repeatRows=repeat)
        st = [("GRID", (0, 0), (-1, -1), 0.6, colors.black), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
              ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
              ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]
        if extra:
            st += extra
        tb.setStyle(TableStyle(st))
        return tb

    # -- shared tables ----------------------------------------------------
    def amount_table(self, in_inr: bool | None = None) -> Table:
        """Bill-style table: S.NO | Invoice No. & Date | Amount (label+value) | Payment to | Head | Instts."""
        d, c = self.d, self.ctx
        use_inr = (not self.wire) if in_inr is None else in_inr
        ccy = "INR" if use_inr else self.ccy
        main = d["main_inr_s"] if use_inr else d["main_fc_s"]
        gst = d["gst_inr_s"] if use_inr else d["gst_fc_s"]
        tot = d["total_inr_s"] if use_inr else d["total_fc_s"]
        gst_payee = "Indian Tax Authority" if self.treat == "RCM" else c["beneficiary"]
        T = self.ptxt
        head = [T("S.NO", "cellb"), T("Invoice No. &amp; Date", "cellb"), T(f"Amount {ccy}", "cellb"), "",
                T("Payment to", "cellb"), T("Head", "cellb"), T("Instts", "cellb")]
        inv = T(f"{escape(c['invoice_number'])}<br/>{escape(c['invoice_date'])}", "cellc")
        hd = T(f"{escape(c['project_code'])}<br/><br/>{escape(c['budget_head'])}", "cellc")
        rows = [head, ["1", inv, T("Main", "cell"), T(main, "cellr"), T(escape(c["beneficiary"]), "cellc"), hd,
                       T(escape(c["part"]), "cellc")]]
        styles = [("SPAN", (2, 0), (3, 0)), ("ALIGN", (0, 1), (0, -1), "CENTER")]
        if d["has_gst"]:
            rows.append(["", "", T(f"*GST@{c['gst_rate']}%", "cell"), T(gst, "cellr"), T(escape(gst_payee), "cellc"), "", ""])
            styles += [("SPAN", (0, 1), (0, 2)), ("SPAN", (1, 1), (1, 2)), ("SPAN", (5, 1), (5, 2)), ("SPAN", (6, 1), (6, 2))]
            if gst_payee == c["beneficiary"]:          # same payee on both lines (GST reimbursed): print the name once
                rows[2][4] = ""
                styles.append(("SPAN", (4, 1), (4, 2)))
        rows.append([T("Total", "cellb"), "", "", T(f"<b>{tot}</b>", "cellr"), "", "", ""])
        n = len(rows) - 1
        styles += [("SPAN", (0, n), (2, n)), ("SPAN", (4, n), (6, n))]
        w = FRAME_W
        return self.grid(rows, [w * .06, w * .15, w * .11, w * .14, w * .27, w * .17, w * .10], styles)

    def bank_table(self) -> Table:
        b = self.DATA.get("bank", {})
        rows = [[self.ptxt("Account Name", "cellbl"), self.ptxt(f"<b>{escape(b.get('account_name', ''))}</b>", "cellc"), ""],
                [self.ptxt(f"<b>Bank Name:</b><br/><br/>{escape(b.get('bank_address', ''))}", "cell"),
                 self.ptxt("Bank Account No.", "cell"), self.ptxt(escape(str(b.get("account_no", ""))), "cell")],
                ["", self.ptxt("ABA Routing/Transit No./Sort code", "cell"), self.ptxt(escape(str(b.get("aba", ""))), "cell")],
                ["", self.ptxt("Swift Code/BIC", "cell"), self.ptxt(escape(str(b.get("swift", ""))), "cell")],
                ["", self.ptxt("Federal Tax No/IBAN", "cell"), self.ptxt(escape(str(b.get("fax_tax", ""))), "cell")]]
        w = FRAME_W
        return self.grid(rows, [w * .36, w * .38, w * .26],
                         [("SPAN", (1, 0), (2, 0)), ("SPAN", (0, 1), (0, 4)), ("VALIGN", (0, 1), (0, 4), "MIDDLE")])

    # ======================================================================= pages
    def page_note(self) -> list:
        S = self.S
        out = []
        if self.DATA.get("most_urgent"):
            out.append(Paragraph("<u>%s</u>" % escape(self.TEXT["most_urgent"]), S["urgent"]))
        out += self.letterhead(dird=True)
        out += [Spacer(1, 0.7 * cm), self.no_date("note_no", "note_date"), Spacer(1, 0.45 * cm)]
        out.append(self.p("<u>%s</u>" % self.t("note_subject"), "h_center", literal=True, spaceAfter=7))
        out.append(self.p("<u>%s</u>" % self.t("note_part"), "h_center", literal=True, spaceAfter=18))
        out.append(self.p("note_body", "left", spaceAfter=16))
        out.append(self.p("note_publisher", "left", leftIndent=1.0 * cm, spaceAfter=16))
        out.append(self.p("note_payment", "left", spaceAfter=9, fontSize=9.3))
        out.append(self.p("note_agreement", "left", spaceAfter=14))
        out.append(self.sig_pair(left_space=1.0, right_space=2.6))
        out.append(Spacer(1, 2.3 * cm))
        for k in ("note_head_pme", "note_ddo", "note_cofa"):
            out.append(self.p("<u>%s</u>" % self.t(k), "left", literal=True, spaceAfter=18))
        return out

    # -- tables copied from the ES -----------------------------------------
    @staticmethod
    def nl(text: str) -> str:
        return escape(text or "").replace("\n", "<br/>")

    def es_picture(self, rel):
        """The cropped picture of an ES table (see nkrc/es_picture.py), scaled to the page width; None if missing."""
        if not rel:
            return None
        from ..es_tables import abs_path
        p = abs_path(rel)
        if not p.exists():
            return None
        from PIL import Image as PILImage
        with PILImage.open(p) as im:
            w, h = im.size
        width = FRAME_W
        if width * h / w > 9.6 * cm:
            width = 9.6 * cm * w / h
        return Image(str(p), width=width, height=width * h / w, hAlign="LEFT")

    def es_table(self, rows) -> Table:
        """Prints an ES table (see nkrc/es_tables.py) the way the ES shows it: same cells, same merged cells, same text."""
        from ..es_tables import layout, is_numeric_text
        nrows, ncols, placed = layout(rows)
        wts = [5.0] * ncols
        for r, c, rs, cs, cell in placed:
            if cs != 1:
                continue
            lines = cell["t"].split("\n") or [""]
            longest_word = max((len(w) for ln in lines for w in ln.split()), default=0) + 3     # a word is never broken (TOTAL, CRA002601)
            wts[c] = max(wts[c], longest_word, min(max(len(x) for x in lines), 24) if r else 0)
        tot = sum(wts)
        widths = [FRAME_W * x / tot for x in wts]
        first_text = {}
        for r, c, rs, cs, cell in placed:
            if cell["t"].strip() and (r not in first_text or c < first_text[r][0]):
                first_text[r] = (c, cell["t"].strip())
        total_rows = {r for r, (_, t) in first_text.items() if re.match(r"(?i)total\b", t)}
        grid = [["" for _ in range(ncols)] for _ in range(nrows)]
        styles = []
        for r, c, rs, cs, cell in placed:
            t = cell["t"]
            bold = bool(cell.get("b")) or r == 0 or r in total_rows
            align = cell.get("a") or ("R" if (r > 0 and is_numeric_text(t)) else "C")
            st = {"L": "cell", "C": "cellc", "R": "cellr"}[align]
            if bold and align == "C":
                st = "cellb"
            body = self.nl(t)
            if bold and st != "cellb":
                body = "<b>%s</b>" % body
            grid[r][c] = self.ptxt(body, st) if t.strip() else ""
            if rs > 1 or cs > 1:
                styles.append(("SPAN", (c, r), (c + cs - 1, r + rs - 1)))
        return self.grid(grid, widths, styles, repeat=1)

    def _om_main_computed(self) -> list:
        c, d, S = self.ctx, self.d, self.S
        out: list = []
        lines = self.DATA.get("es_lines") or [{
            "part": c["part"], "inst_label": c["lab_no"], "period": c["subscription_period"],
            "amount": str(d["main_fc"])}]
        ccy = self.ccy
        hdr = [self.ptxt(x, "cellb") for x in ["S.NO", "Name of the Publisher(s)", "Invoice No. &amp;<br/>Date",
                                                "Subscription Period", "No of<br/>Instt.", f"Amount {ccy}<br/>(without GST)",
                                                "Budget<br/>Head"]]
        rows, styles = [hdr], [("ALIGN", (0, 1), (0, -1), "CENTER")]
        from decimal import Decimal
        from ..money import D
        total = Decimal(0)
        first = 1
        pcfg_all = self.DATA.get("parts_all", {})
        group_start = {}
        for i, ln in enumerate(lines):
            r = len(rows)
            total += D(ln.get("amount"))
            part = ln.get("part") or c["part"]
            group_start.setdefault(part, r)
            rows.append(["1" if i == 0 else "",
                         self.ptxt(escape(c["publisher_name"]), "cell") if i == 0 else "",
                         self.ptxt(f"{escape(c['invoice_number'])}<br/>{escape(c['invoice_date'])}", "cellc") if i == 0 else "",
                         self.ptxt(escape(ln.get("period") or c["subscription_period"] or ""), "cellc"),
                         self.ptxt(escape(ln.get("inst_label") or ""), "cellc"),
                         self.ptxt(fmt_indian(D(ln.get("amount"))), "cellr"),
                         ""])
        last = len(rows) - 1
        if last > first:
            for col in (0, 1, 2):
                styles.append(("SPAN", (col, first), (col, last)))
        # budget-head cells: one merged cell per part group
        order, bounds = [], {}
        for i, ln in enumerate(lines):
            part = ln.get("part") or c["part"]
            r = first + i
            if part not in bounds:
                bounds[part] = [r, r]
                order.append(part)
            bounds[part][1] = r
        for part in order:
            a, b = bounds[part]
            bh = pcfg_all.get(part, {}).get("budget_head", "")
            if part == "CSIR":
                txt = f"{escape(c['project_code'])}<br/><br/>{escape(bh)}"
            else:
                txt = f"{escape(bh)}<br/>({part})"
            rows[a][6] = self.ptxt(txt, "cellc")
            if b > a:
                styles.append(("SPAN", (6, a), (6, b)))
        rows.append([self.ptxt("Total", "cellb"), "", "", "", "", self.ptxt(f"<b>{fmt_indian(total)}</b>", "cellr"), ""])
        styles.append(("SPAN", (0, len(rows) - 1), (4, len(rows) - 1)))
        w = FRAME_W
        out.append(self.grid(rows, [w * .06, w * .21, w * .15, w * .19, w * .1, w * .17, w * .12], styles, repeat=1))
        out.append(Spacer(1, 0.18 * cm))
        # note about other parts
        for op in self.DATA.get("other_parts_note", []):
            out.append(self.p(self.TEXT["om_other_parts_note"].format_map(_Safe({
                "other_label": escape(op["part"]), "other_bh": escape(op["budget_head"]), "year": escape(c["year"])})),
                "left", literal=True, fontSize=9.2, leading=11.5, spaceAfter=4))

        return out

    def _om_plan_computed(self) -> list:
        c, d, S = self.ctx, self.d, self.S
        w = FRAME_W
        out: list = []
        ccy = self.ccy
        out.append(self.p("<b><u>%s</u></b>" % self.t("om_plan_title"), "left", literal=True, spaceBefore=6, spaceAfter=3))
        cols_inr = self.foreign
        plan_hdr = [self.ptxt("S.NO", "cellb"), self.ptxt("No.of Instt.", "cellb"), "", self.ptxt(f"Amount {ccy}", "cellb")]
        if cols_inr:
            plan_hdr.append(self.ptxt(f"Amount (₹) @ Rs.{c['fx']}/{ccy}", "cellb"))
        plan_hdr += [self.ptxt("Payment to", "cellb"), self.ptxt("Budget Head", "cellb")]
        gst_payee = "Indian Tax Authority" if self.treat == "RCM" else c["beneficiary"]

        def line(label, fc, inr, payee):
            r = ["", "", self.ptxt(label, "cellc"), self.ptxt(fc, "cellr")]
            if cols_inr:
                r.append(self.ptxt(inr, "cellr"))
            r += [self.ptxt(escape(payee), "cellc"), ""]
            return r

        rows = [plan_hdr]
        main_row = line("Main", d["main_fc_s"], d["main_inr_s"], c["beneficiary"])
        main_row[0] = "1"
        main_row[1] = self.ptxt(f"<b>{escape(c['lab_no'])}</b>", "cellc")
        main_row[-1] = self.ptxt(f"{escape(c['project_code'])}<br/><br/>{escape(c['budget_head'])}", "cellc")
        rows.append(main_row)
        styles = [("ALIGN", (0, 1), (0, -1), "CENTER")]
        nrow = 2
        if d["has_gst"]:
            rows.append(line(f"*GST@{c['gst_rate']}%", d["gst_fc_s"], d["gst_inr_s"], gst_payee))
            styles += [("SPAN", (0, 1), (0, 2)), ("SPAN", (1, 1), (1, 2)), ("SPAN", (-1, 1), (-1, 2))]
            if gst_payee == c["beneficiary"]:          # same payee on both lines (GST reimbursed): print the name once
                rows[2][-2] = ""
                styles.append(("SPAN", (-2, 1), (-2, 2)))
            nrow = 3
        tr = ["", "", self.ptxt("Total", "cellb"), self.ptxt(f"<b>{d['total_fc_s']}</b>", "cellr")]
        if cols_inr:
            tr.append(self.ptxt(f"<b>{d['total_inr_s']}</b>", "cellr"))
        tr += ["", ""]
        rows.append(tr)
        ncols = len(plan_hdr)
        # merge the blank header cell between 'No.of Instt.' and 'Amount'
        styles += [("SPAN", (1, 0), (2, 0))] if False else []
        widths = ([w * .06, w * .11, w * .13, w * .15, w * .18, w * .20, w * .17] if cols_inr
                  else [w * .07, w * .14, w * .12, w * .2, w * .27, w * .20])
        out.append(self.grid(rows, widths, styles))
        return out

    def page_om(self) -> list:
        c, d, S = self.ctx, self.d, self.S
        out = self.letterhead(dird=True)
        out += [Spacer(1, 0.45 * cm), self.no_date("om_no", "om_date"), Spacer(1, 0.3 * cm),
                self.p("<u>%s</u>" % self.t("om_title"), "h_center", literal=True, spaceAfter=8)]
        out.append(self.p("om_para_foreign" if self.foreign else "om_para_inr", "just", fontSize=10.3, leading=13.6))

        # --- main table: copied from the ES unchanged (picture of the scan, or the typed copy), else computed
        es = self.DATA.get("es_tables") or {}
        pic_mode = es.get("mode") == "picture"
        main = es.get("main") or {}
        main_img = self.es_picture(main.get("image")) if pic_mode else None
        if main_img is not None:                 # the picture already contains the note printed under the table
            out += [main_img, Spacer(1, 0.25 * cm)]
        elif main.get("rows"):
            out.append(self.es_table(main["rows"]))
            out.append(Spacer(1, 0.18 * cm))
            if es.get("main_note"):
                out.append(self.ptxt(self.nl(es["main_note"]), "left", fontSize=9.2, leading=11.5, spaceAfter=4))
        else:
            out += self._om_main_computed()

        # --- payment plan: the ES's 'Payment Plan for <part> Part' table, otherwise computed
        plan = es.get("plan") or {}
        plan_img = self.es_picture(plan.get("image")) if pic_mode else None
        if plan_img is not None:                 # heading above, table and the notes under it are all in the picture
            out.append(plan_img)
        elif plan.get("rows"):
            if plan.get("title"):
                out.append(self.ptxt("<b><u>%s</u></b>" % escape(plan["title"]), "left", spaceBefore=6, spaceAfter=3))
            out.append(self.es_table(plan["rows"]))
        else:
            out += self._om_plan_computed()
        out.append(Spacer(1, 0.15 * cm))
        if plan_img is not None:
            pass
        elif plan.get("rows") and plan.get("note"):
            out.append(self.ptxt(self.nl(plan["note"]), "left", fontSize=9.6, leading=12, spaceAfter=4, fontName="Serif-Bold"))
            if self.treat == "REIMBURSE" and self.foreign and c["forex_date"]:
                out.append(self.p("om_foot_reimburse_2", "left", fontSize=9.6, leading=12, spaceAfter=4, fontName="Serif-Bold"))
        elif self.treat == "RCM":
            out.append(self.p("om_foot_rcm", "left", fontSize=9.6, leading=12, spaceAfter=4, fontName="Serif-Bold"))
        elif self.treat == "REIMBURSE":
            out.append(self.p("om_foot_reimburse_1", "left", fontSize=9.6, leading=12, spaceAfter=4, fontName="Serif-Bold"))
            if self.foreign and c["forex_date"]:
                out.append(self.p("om_foot_reimburse_2", "left", fontSize=9.6, leading=12, spaceAfter=4, fontName="Serif-Bold"))
        out.append(self.p("om_pay_1", "left", fontSize=9.8, leading=12.5, spaceAfter=4))
        out.append(self.bank_table())
        if self.treat == "RCM" and d["has_gst"]:
            out.append(Spacer(1, 0.15 * cm))
            out.append(self.p("om_pay_2_rcm", "left", fontSize=9.8, leading=12.5))
        out += [Spacer(1, 0.2 * cm), self.sig_coordinator(space=1.3)]
        return out

    def page_exemption_letter(self) -> list:
        c, d = self.ctx, self.d
        out = self.letterhead(dird=False)
        out += [Spacer(1, 0.6 * cm), self.no_date("ex_no", "ex_date", no_size=10), Spacer(1, 0.6 * cm),
                self.p("ex_to", "left", spaceAfter=10), self.p("ex_salutation", "left", spaceAfter=10),
                self.p("ex_reg", "left", spaceAfter=7),
                self.p("ex_body_1", "just", spaceAfter=5), self.p("ex_body_2", "just", spaceAfter=5)]
        gst_two = self.treat == "RCM" and d["has_gst"]
        lab = lambda k: self.p(self.TEXT[k], "cell", literal=True)  # noqa: E731
        txt = lambda m, st="cell": self.ptxt(m, st)  # noqa: E731
        if gst_two:
            rows = [["", txt("<b>Beneficiary-1 (Payment)</b>"), txt("<b>Beneficiary-2 (Payment)</b>")],
                    ["", txt(f"<b>{escape(c['beneficiary'])}</b>"), txt(f"<b>{self.t('ex_ben2')}</b>")],
                    [lab("ex_lbl_amount"), txt(f"<b>{c['main_fc_label']}</b>"), txt(f"<b>{c['gst_fc_label']}</b>")],
                    [lab("ex_lbl_words"), txt(f"<b>{escape(c['main_fc_words'])}</b>"), txt(f"<b>{escape(c['gst_fc_words'])}</b>")],
                    [lab("ex_lbl_mode"), txt(self.t("ex_mode_value")), txt(self.t("ex_mode_value"))],
                    [lab("ex_lbl_source"), txt(self.t("ex_source_value")), txt(self.t("ex_source_value"))],
                    [lab("ex_lbl_remarks"), txt(f"<b>{self.t('ex_remarks_1')}</b>"), txt(f"<b>{self.t('ex_remarks_2')}</b>")]]
            widths = [FRAME_W * .22, FRAME_W * .39, FRAME_W * .39]
            styles = [("SPAN", (0, 0), (0, 1))]
        else:
            rows = [["", txt("<b>Beneficiary (Payment)</b>")], ["", txt(f"<b>{escape(c['beneficiary'])}</b>")],
                    [lab("ex_lbl_amount"), txt(f"<b>{c['main_fc_label']}</b>")],
                    [lab("ex_lbl_words"), txt(f"<b>{escape(c['main_fc_words'])}</b>")],
                    [lab("ex_lbl_mode"), txt(self.t("ex_mode_value"))],
                    [lab("ex_lbl_source"), txt(self.t("ex_source_value"))],
                    [lab("ex_lbl_remarks"), txt(f"<b>{self.t('ex_remarks_1')}</b>")]]
            widths = [FRAME_W * .22, FRAME_W * .78]
            styles = [("SPAN", (0, 0), (0, 1))]
        out.append(self.grid(rows, widths, styles))
        out += [Spacer(1, 0.4 * cm), self.sig_coordinator(space=1.2, align="left"), Spacer(1, 1.0 * cm)]
        tb = Table([[self.p("ex_sign_1", "left", fontName="Serif-Bold"), self.p("ex_sign_2", "right", fontName="Serif-Bold")]],
                   colWidths=[FRAME_W * .6, FRAME_W * .4])
        tb.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
        out += [tb, Spacer(1, 1.6 * cm), self.p("ex_place", "left", spaceAfter=2), self.p("ex_date_line", "left")]
        return out

    def page_annexure_1(self) -> list:
        c = self.ctx
        S = self.S
        out = [self.p("<b>%s</b>" % self.t("an1_title"), "center", literal=True, spaceAfter=0, fontSize=9.5, leading=11),
               self.p("<b>%s</b>" % self.t("an1_sub"), "center", literal=True, spaceAfter=6, fontSize=8.5, leading=10)]
        rows = []
        for lbl, val in self.TEXT["an1_rows"]:
            rows.append([self.ptxt(escape(lbl), "cell"), self.ptxt(val.format_map(self.esc), "cell")])
        out.append(self.grid(rows, [FRAME_W * .34, FRAME_W * .66], [("TOPPADDING", (0, 0), (-1, -1), 1.5)]))
        out.append(Spacer(1, 0.5 * cm))
        out.append(self.p("<u><b>%s</b></u>" % self.t("an1_payment_title"), "left", literal=True, fontSize=9, spaceAfter=3))
        b = self.DATA.get("bank", {})
        rows = [[self.ptxt("BENEFICIARY ACCOUNT NO.", "cell"), self.ptxt(escape(str(b.get("account_no", ""))), "cell"), "", ""],
                [self.ptxt("BANK NAME", "cell"), self.ptxt(escape(b.get("bank_address", "")), "cell"), "", ""],
                [self.ptxt("SWIFT CODE/ BIC", "cell"), self.ptxt(escape(str(b.get("swift", ""))), "cell"),
                 self.ptxt("ABA/Sort code/BLZ", "cell"), self.ptxt(escape(str(b.get("aba", ""))), "cell")],
                [self.ptxt("Federal Tax ID Number / MICR CODE / IBAN/ Wire Routing/ABA-ACH", "cell"),
                 self.ptxt(escape(str(b.get("fax_tax", ""))), "cell"), "", ""]]
        out.append(self.grid(rows, [FRAME_W * .34, FRAME_W * .28, FRAME_W * .2, FRAME_W * .18],
                             [("SPAN", (1, 0), (3, 0)), ("SPAN", (1, 1), (3, 1)), ("SPAN", (1, 3), (3, 3))]))
        out.append(Spacer(1, 0.4 * cm))
        out.append(self.p("an1_request", "left", fontSize=9, spaceAfter=4))
        tb = Table([[self.p("an1_place", "left", fontSize=9), self.p("an1_date", "left", fontSize=9)]],
                   colWidths=[FRAME_W * .5, FRAME_W * .5])
        tb.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        out += [tb, Spacer(1, 1.3 * cm)]
        tb = Table([[self.p("an1_sign_1", "left", fontSize=8.6), self.p("an1_sign_2", "center", fontSize=8.6),
                     self.p("an1_sign_3", "right", fontSize=8.6)]], colWidths=[FRAME_W * .33, FRAME_W * .33, FRAME_W * .34])
        tb.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        out += [tb, Spacer(1, 1.2 * cm)]
        out.append(self.p("<u><b>%s</b></u>" % self.t("an1_branch_title"), "center", literal=True, fontSize=9, spaceAfter=3))
        rows = [[self.ptxt(escape(r), "cell"), ""] for r in self.TEXT["an1_branch_rows"]]
        out.append(self.grid(rows, [FRAME_W * .24, FRAME_W * .76]))
        out.append(Spacer(1, 0.4 * cm))
        out.append(self.p("an1_forwarded", "left", fontSize=8.6, spaceAfter=10))
        tb = Table([[self.p("Place :<br/>Date :", "left", literal=True, fontSize=8.6),
                     self.p("an1_authorized", "right", fontSize=8.6)]], colWidths=[FRAME_W * .5, FRAME_W * .5])
        tb.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                ("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
        out.append(tb)
        return out

    def page_declaration(self) -> list:
        out = [self.p("<b><u>%s</u></b>" % self.t("dec_title"), "center", literal=True, spaceAfter=0, fontSize=11.5),
               self.p("<b>%s</b>" % self.t("dec_sub"), "center", literal=True, spaceAfter=14, fontSize=11.5),
               self.p("dec_from", "left", spaceAfter=12), self.p("dec_to", "left", spaceAfter=12),
               self.p("dec_subject", "left", fontSize=9.4, spaceAfter=10)]
        for para in self.TEXT["dec_paras"]:
            out.append(self.p(para.format_map(self.esc), "just", literal=True, spaceAfter=10))
        out.append(self.p("dec_nature", "left", spaceAfter=10, spaceBefore=4))
        out.append(self.p("dec_fc", "left", spaceAfter=16))
        tb = Table([[self.p("dec_sign_1", "left", fontSize=9.4), self.p("dec_sign_2", "center", fontSize=9.4),
                     self.p("dec_sign_3", "right", fontSize=9.4)]], colWidths=[FRAME_W * .33, FRAME_W * .33, FRAME_W * .34])
        tb.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        out += [Spacer(1, 1.2 * cm), tb, Spacer(1, 0.3 * cm), self.p("dec_place", "left", spaceAfter=0),
                self.p("dec_date", "left")]
        return out

    def page_voucher(self) -> list:
        c = self.ctx
        left = [self.p("v_cash_code", "left", fontSize=10.3, leading=13.5)]
        right = [self.p("v_class_code", "left", fontSize=10.3, leading=13.5),
                 self.p("v_class_ref", "center", fontSize=10, spaceBefore=1)]
        tb = Table([[left, right]], colWidths=[FRAME_W * .46, FRAME_W * .54])
        tb.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        out = [Spacer(1, 0.6 * cm), tb, Spacer(1, 0.7 * cm),
               self.p("v_decision_unit", "left", spaceAfter=12), self.p("v_project", "left", spaceAfter=12),
               self.p("v_id_no", "left", spaceAfter=0), self.p("v_id_sub", "center", spaceAfter=12, leftIndent=2 * cm),
               self.p("v_nature", "left", spaceAfter=12), self.p("v_nature_code", "left", spaceAfter=12),
               self.p("v_particulars", "left", spaceAfter=12), self.p("v_amount", "left", spaceAfter=4)]
        tb = Table([[[Spacer(1, 1.1 * cm), self.p("{coordinator_name}", "left", leading=12.5),
                      self.p("{coordinator_desig}", "left", leading=12.5),
                      self.p("<b>{coordinator_title}</b>", "left", leading=12.5)],
                     [Spacer(1, 2.1 * cm), self.p("<b>%s</b>" % self.t("v_ddo"), "left", literal=True)]]],
                   colWidths=[FRAME_W * .6, FRAME_W * .4])
        tb.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        out += [tb, Spacer(1, 0.5 * cm), self.p("v_accounts_title", "left", spaceAfter=10)]
        dots = "...................................................."
        rows = [("BR NO.....................................................", "DATE ............................................"),
                ("VOUCHER NO.............................................", "DATE ......................................."),
                ("PLAN/NON-PLAN(P/N) ............................", "TRANSACTION TYPE...................................."),
                ("CHEQUE NO............................................", "DATE ......................................")]
        for l, r in rows:
            t2 = Table([[self.p(l, "left", literal=True), self.p(r, "left", literal=True)]], colWidths=[FRAME_W * .58, FRAME_W * .42])
            t2.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 4)]))
            out.append(t2)
        out.append(self.p("AMOUNT " + "." * 118, "left", literal=True, spaceBefore=6, spaceAfter=2, fontSize=9.5))
        t2 = Table([[self.p("OB NO.............................................", "left", literal=True),
                     self.p("OV NO .....................................", "left", literal=True)]],
                   colWidths=[FRAME_W * .58, FRAME_W * .42])
        t2.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 6)]))
        out += [t2, Spacer(1, 1.6 * cm)]
        f = self.TEXT["v_footer"]
        t3 = Table([[self.p(f"<b>{f[0]}</b>", "left", literal=True, fontSize=9.5),
                     self.p(f"<b>{f[1]}</b>", "center", literal=True, fontSize=9.5),
                     self.p(f"<b>{f[2]}</b>", "right", literal=True, fontSize=9.5)]],
                   colWidths=[FRAME_W * .4, FRAME_W * .3, FRAME_W * .3])
        t3.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
        out.append(t3)
        return out

    def page_bill(self) -> list:
        out = self.letterhead(dird=False)
        out += [Spacer(1, 0.4 * cm), self.no_date("bill_no", "bill_date", no_size=10), Spacer(1, 0.5 * cm),
                self.p("bill_title", "center", spaceAfter=9, fontName="Serif-Bold"),
                self.p("bill_towards", "left", spaceAfter=8, fontSize=10), self.amount_table(), Spacer(1, 0.2 * cm)]
        foot = "bill_foot_rcm" if self.treat == "RCM" else ("bill_foot_reimburse" if self.treat == "REIMBURSE" else None)
        if foot:
            out.append(self.p(foot, "left", fontSize=9.4, leading=12, spaceAfter=7))
        out += [self.p("bill_procured", "left", fontSize=9.8, leading=12.6, spaceAfter=14),
                self.p("bill_certified", "left", spaceAfter=2), self.p("bill_certified_words", "left", spaceAfter=14),
                self.p("bill_debit", "left", fontSize=10, spaceAfter=9), self.p("bill_encl", "left", fontSize=9.4, spaceAfter=4),
                self.sig_coordinator(space=1.0), Spacer(1, 0.8 * cm),
                self.p("<u>%s</u>" % self.t("bill_cofa"), "left", literal=True)]
        return out

    def page_form1(self) -> list:
        out = [self.p("<b>%s</b>" % self.t("f1_title"), "right", literal=True, fontSize=8, spaceAfter=6),
               self.p("<b>%s</b>" % self.t("f1_heading"), "center", literal=True, fontSize=11.5, spaceAfter=10),
               self.p(self.t("f1_sub"), "center", literal=True, fontSize=9.4, spaceAfter=12)]
        for para in self.TEXT["f1_paras"]:
            out.append(self.p(para.format_map(self.esc), "just", literal=True, fontSize=9.4, leading=12.4, spaceAfter=11,
                              firstLineIndent=0.8 * cm))
        out.append(Spacer(1, 0.6 * cm))
        left = [self.p("f1_place", "left", fontSize=9.4)]
        right = [self.p("f1_sign_title", "center", fontSize=9.2), Spacer(1, 1.1 * cm),
                 self.p("f1_sign_name", "center", fontSize=9.2)]
        tb = Table([[left, right]], colWidths=[FRAME_W * .45, FRAME_W * .55])
        tb.setStyle(TableStyle([("VALIGN", (0, 0), (0, 0), "MIDDLE"), ("VALIGN", (1, 0), (1, 0), "TOP"),
                                ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        out += [tb, Spacer(1, 0.3 * cm), self.p("f1_date", "left", fontSize=9.4, spaceAfter=10),
                self.p("f1_applicable", "left", fontSize=9, spaceAfter=22),
                self.p("<b>%s</b>" % self.t("f1_schedule"), "left", literal=True, fontSize=9.4, spaceAfter=10),
                self.p("f1_schedule_text", "left", fontSize=9.4, spaceAfter=10),
                self.p("f1_office", "left", fontSize=9, spaceAfter=0), self.p("f1_note", "left", fontSize=9)]
        return out

    def page_bill_cert(self) -> list:
        c = self.ctx
        out = [self.p("bc_certified", "left", fontSize=9.8, spaceAfter=10),
               self.p("bc_admit_foreign" if self.wire else "bc_admit_inr", "left", fontSize=9.8, spaceAfter=5),
               self.amount_table(), Spacer(1, 0.2 * cm)]
        foot = "bill_foot_rcm" if self.treat == "RCM" else ("bill_foot_reimburse" if self.treat == "REIMBURSE" else None)
        if foot:
            out.append(self.p(foot, "left", fontSize=9.4, leading=12, spaceAfter=9))
        out.append(self.p("bc_debit", "left", fontSize=9.8, leading=12.6, spaceAfter=4))
        out.append(self.sig_pair(left_space=1.0, right_space=1.6))
        out += [Spacer(1, 0.8 * cm), self.p("<u>%s</u>" % self.t("bc_ddo"), "left", literal=True)]
        return out

    # ---- Form A2 (two pages)
    def page_form_a2(self) -> list:
        c = self.ctx
        S = self.S
        out = []
        out.append(Paragraph("<u>%s</u>" % self.t("a2_no"), ParagraphStyle("a2no", parent=S["right"], fontSize=8.6)))
        left = [self.p("<u><b>%s</b></u>" % self.t("a2_title"), "left", literal=True, fontSize=9.6, spaceAfter=10),
                self.p("a2_sub", "left", fontSize=8.8, leading=11, spaceAfter=22),
                self.p("<b>%s</b>" % self.t("a2_app"), "left", literal=True, fontSize=9.6)]
        right = [self.p(x, "left", literal=True, fontSize=8.4, leading=12.4) for x in self.TEXT["a2_right"]]
        tb = Table([[left, right]], colWidths=[FRAME_W * .5, FRAME_W * .5])
        tb.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        out += [tb, Spacer(1, 0.4 * cm), self.p("a2_wish", "left", fontSize=9, leading=12, spaceAfter=0),
                self.p("a2_wish_sub", "right", fontSize=6.8, spaceAfter=7),
                self.p("a2_through", "left", fontSize=9, spaceAfter=0), self.p("a2_through_sub", "left", fontSize=9, spaceAfter=7),
                self.p("a2_payto", "left", fontSize=9, spaceAfter=0), self.p("a2_payto_sub", "left", fontSize=9, spaceAfter=7),
                self.p("a2_credit", "left", fontSize=9, spaceAfter=0), self.p("a2_credit_sub", "left", fontSize=8.6, spaceAfter=7),
                self.p("a2_purpose", "left", fontSize=9, spaceAfter=0), self.p("a2_tick", "left", fontSize=8.4, spaceAfter=3)]
        sel = (self.DATA.get("org", {}).get("a2_purpose_code") or "S605").strip()
        rows = [[self.ptxt("<b>Code</b>", "cellc"), self.ptxt("<b>Purpose</b>", "cellc"),
                 self.ptxt("<b>Code</b>", "cellc"), self.ptxt("<b>Purpose</b>", "cellc")]]
        styles = []
        for i, (l, r) in enumerate(zip(a2_form.LEFT, a2_form.RIGHT), start=1):
            row = []
            for side, (code, purpose) in enumerate((l, r)):
                if code == "H":
                    row += [self.ptxt(f"<b>{escape(purpose)}</b>", "codeb"), ""]
                    styles.append(("SPAN", (side * 2, i), (side * 2 + 1, i)))
                else:
                    cell = escape(code)
                    if code.rstrip("*") == sel and purpose:
                        cell += '<br/><font name="Tick" size="9">✓</font>'
                    row += [self.ptxt(cell, "code"), self.ptxt(escape(purpose), "code")]
            rows.append(row)
        w = FRAME_W
        tb = Table(rows, colWidths=[w * .075, w * .4, w * .075, w * .45])
        tb.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.6, colors.black), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                                ("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 2)] + styles))
        out += [tb, Spacer(1, 0.15 * cm), self.p("a2_footnote", "left", fontSize=7.4)]
        return out

    def page_form_a2_p2(self) -> list:
        out = [self.p("a2_decl_1", "just", fontSize=8.6, leading=11, spaceAfter=7),
               self.p("a2_decl_2", "just", fontSize=8.6, leading=11, spaceAfter=7),
               self.p("a2_travel_1", "left", fontSize=8.6, leading=11, spaceAfter=0),
               self.p("a2_travel_sub", "center", fontSize=8.6, spaceAfter=7),
               self.p("a2_travel_2", "left", fontSize=8.6, spaceAfter=4)]
        rows = [[self.ptxt("", "cell"), self.ptxt("<b>Currency</b>", "cellc"), self.ptxt("<b>Amount</b>", "cellc")]]
        for r in self.TEXT["a2_forms_rows"]:
            rows.append([self.ptxt(r, "cellr"), self.ptxt("-------------------", "cellc"), self.ptxt("-------------------", "cellc")])
        tb = Table(rows, colWidths=[4.2 * cm, 3.4 * cm, 3.4 * cm], hAlign="CENTER")
        tb.setStyle(TableStyle([("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
        out += [tb, Spacer(1, 0.4 * cm), self.p("a2_applicant", "left", fontSize=8.8, spaceAfter=5),
                self.p("a2_address", "left", fontSize=8.8, spaceAfter=7), self.p("a2_date", "left", fontSize=8.8, spaceAfter=2),
                self.p("a2_signature", "right", fontSize=8.4, spaceAfter=6)]
        out.append(Table([[""]], colWidths=[FRAME_W], rowHeights=[2],
                         style=TableStyle([("LINEABOVE", (0, 0), (-1, 0), 0.6, colors.black)])))
        out += [self.p("<b>%s</b>" % self.t("a2_ad_title"), "center", literal=True, fontSize=8.6, spaceBefore=4, spaceAfter=5),
                self.p("a2_ad_1", "left", fontSize=8.4, leading=10.5, spaceAfter=4),
                self.p("a2_ad_2", "left", fontSize=8.4, leading=10.5, spaceAfter=22),
                self.p("a2_stamp", "right", fontSize=8, spaceAfter=10)]
        out.append(Table([[self.p("a2_name_desig", "left", fontSize=8.4), ""], [self.p("a2_name_addr", "left", fontSize=8.4), ""]],
                         colWidths=[FRAME_W * .45, FRAME_W * .55], hAlign="RIGHT",
                         style=TableStyle([("LINEBELOW", (1, 0), (1, 1), 0.5, colors.black),
                                           ("TOPPADDING", (0, 0), (-1, -1), 3)])))
        out += [Spacer(1, 0.3 * cm), self.p("a2_date_dots", "left", fontSize=8.4, spaceAfter=8)]
        out.append(Table([[""]], colWidths=[FRAME_W], rowHeights=[2],
                         style=TableStyle([("LINEABOVE", (0, 0), (-1, 0), 0.6, colors.black)])))
        out += [self.p("<b>%s</b>" % self.t("a2_cert_title"), "center", literal=True, fontSize=8.8, spaceBefore=6, spaceAfter=7),
                self.p("a2_cert_hereby", "left", fontSize=8.6, spaceAfter=4),
                self.p("a2_cert_a", "left", fontSize=8.4, leading=11, leftIndent=0.7 * cm, spaceAfter=4),
                self.p("a2_cert_or", "center", fontSize=8.4, spaceAfter=3),
                self.p("a2_cert_b", "left", fontSize=8.4, leftIndent=0.7 * cm, spaceAfter=3),
                self.p("a2_cert_c", "left", fontSize=8.4, leftIndent=0.7 * cm, spaceAfter=3),
                self.p("a2_cert_d", "left", fontSize=8.4, leftIndent=0.7 * cm, spaceAfter=0),
                self.p("a2_cert_d_sub", "center", fontSize=7.6, spaceAfter=12),
                self.p("a2_stamp", "right", fontSize=8, spaceAfter=10)]
        out.append(Table([[self.p("a2_name_desig", "left", fontSize=8.4), ""], [self.p("a2_name_addr", "left", fontSize=8.4), ""]],
                         colWidths=[FRAME_W * .45, FRAME_W * .55], hAlign="RIGHT",
                         style=TableStyle([("LINEBELOW", (1, 0), (1, 1), 0.5, colors.black),
                                           ("TOPPADDING", (0, 0), (-1, -1), 3)])))
        out += [Spacer(1, 0.3 * cm), self.p("a2_date_dots", "left", fontSize=8.4)]
        return out

    # -------------------------------------------------------------------
    def story(self, pages: list[str]) -> list:
        builders = {
            "note": self.page_note, "om": self.page_om, "exemption_letter": self.page_exemption_letter,
            "annexure_1": self.page_annexure_1, "declaration": self.page_declaration, "voucher": self.page_voucher,
            "bill": self.page_bill, "form1": self.page_form1, "bill_cert": self.page_bill_cert,
            "form_a2": lambda: self.page_form_a2() + [PageBreak()] + self.page_form_a2_p2(),
        }
        story = []
        for i, name in enumerate(pages):
            if name not in builders:
                raise KeyError(f"unknown page '{name}' - valid: {', '.join(builders)}")
            flow = builders[name]()
            # form_a2 produces its own page break -> shrink each half separately
            if name == "form_a2":
                k = next(j for j, f in enumerate(flow) if isinstance(f, PageBreak))
                halves = [flow[:k], flow[k + 1:]]
            else:
                halves = [flow]
            for h, half in enumerate(halves):
                story.append(KeepInFrame(FRAME_W, FRAME_H, half, mode="shrink", hAlign="LEFT", vAlign="TOP"))
                if not (i == len(pages) - 1 and h == len(halves) - 1):
                    story.append(PageBreak())
        return story


# --------------------------------------------------------------------------- public API
def build_pr(DATA: dict, TEXT: dict | None = None, out: str | Path = "PR.pdf", pages: list[str] | None = None,
             attachments: list[str | Path] | None = None) -> Path:
    """Render the PR PDF (and append the ES / invoice PDFs if given).  Returns the output path."""
    if TEXT is None:
        from .text_defaults import TEXT as _T
        TEXT = _T
    r = Renderer(DATA, TEXT)
    if pages is None:
        pages = PAGES_FOREIGN if r.wire else PAGES_INR
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out if not attachments else out.with_suffix(".core.pdf")
    doc = BaseDocTemplate(str(tmp), pagesize=A4, leftMargin=MARGIN_X, rightMargin=MARGIN_X, topMargin=MARGIN_TOP,
                          bottomMargin=MARGIN_BOTTOM, title=f"PR {r.ctx['file_no']}", author="NKRC",
                          subject=f"{r.ctx['publisher_name']} - {r.ctx['part_label']}")
    frame = Frame(MARGIN_X, MARGIN_BOTTOM, FRAME_W, PAGE_H - MARGIN_TOP - MARGIN_BOTTOM, id="f", leftPadding=0,
                  rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="p", frames=[frame])])
    doc.build(r.story(pages))
    if attachments:
        append_pdfs(tmp, [a for a in attachments if Path(a).exists()], out)
        for _ in range(5):                 # a virus scanner may hold the file for a moment on Windows
            try:
                tmp.unlink(missing_ok=True)
                break
            except OSError:
                import time as _t
                _t.sleep(0.4)
    return out


def append_pdfs(main: Path, extra: list, out: Path) -> None:
    """Join the core PR and the attachments.  The core is read into memory first, so no file stays open
    (on Windows an open handle made the clean-up fail with WinError 32).  No re-compression: fast and light."""
    data = Path(main).read_bytes()
    try:
        import pymupdf as fitz  # PyMuPDF - tolerant of the slightly damaged scans e-office produces
    except ImportError:
        try:
            import fitz  # type: ignore
        except ImportError:
            fitz = None
    if fitz is not None:
        doc = fitz.open(stream=data, filetype="pdf")
        try:
            for e in extra:
                try:
                    with fitz.open(str(e)) as src:
                        doc.insert_pdf(src)
                except Exception as exc:  # noqa: BLE001
                    print(f"[warn] could not append {e}: {exc}")
            doc.save(str(out), garbage=1, deflate=False)
        finally:
            doc.close()
        return
    from pypdf import PdfReader, PdfWriter
    import io
    w = PdfWriter()
    for f in [io.BytesIO(data), *extra]:
        for pg in PdfReader(f if isinstance(f, io.BytesIO) else str(f), strict=False).pages:
            w.add_page(pg)
    with open(out, "wb") as fh:
        w.write(fh)
