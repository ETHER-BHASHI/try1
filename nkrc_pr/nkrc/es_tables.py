"""Tables copied verbatim from the Expenditure Sanction (ES).

The Office Memorandum prints the ES's own tables unchanged:
  * the main (top-most) payment table  + the note printed under it   -> "main", "main_note"
  * the "Payment Plan for <part> Part" table + its note              -> "plans": [{part, title, rows, note}]

Storage format (plain JSON, also pasted as plain text into every generated PR script):

    {"main": {"rows": [[cell, ...], ...]}, "main_note": "...",
     "plans": [{"part": "CSIR", "title": "Payment Plan for CSIR Part", "rows": [[cell, ...], ...], "note": "..."}]}

A cell is {"t": "text", "rs": 1, "cs": 1} (+ optional "b": true for bold, "a": "L"|"C"|"R" for alignment).
Rows are written the way an HTML table is: a cell merged over several rows / columns appears ONCE, in the row /
column where it starts, with rs / cs > 1, and the positions it covers are simply left out of the later rows.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

PARTS = ("CSIR", "DST", "MoES")


# --------------------------------------------------------------------------- normalising
def _cell(c) -> dict:
    if isinstance(c, dict):
        t = c.get("t", c.get("text", ""))
        out = {"t": "" if t is None else str(t).replace("\r", "").strip(),
               "rs": max(1, int(c.get("rs", c.get("rowspan", 1)) or 1)),
               "cs": max(1, int(c.get("cs", c.get("colspan", 1)) or 1))}
        if c.get("b", c.get("bold")):
            out["b"] = True
        if str(c.get("a", c.get("align", ""))).upper()[:1] in ("L", "C", "R"):
            out["a"] = str(c.get("a", c.get("align"))).upper()[:1]
        return out
    return {"t": "" if c is None else str(c).strip(), "rs": 1, "cs": 1}


def _rows(rows) -> list[list[dict]]:
    out = []
    for r in rows or []:
        if isinstance(r, dict):
            r = r.get("cells", [])
        out.append([_cell(c) for c in r])
    return [r for r in out if r]


def part_from_text(s: str) -> str:
    u = (s or "").upper()
    for p in PARTS:
        if p.upper() in u:
            return p
    return ""


def normalize(obj) -> dict | None:
    """Accepts what the AI / the text-layer reader / the picture cropper / the form returns; gives the storage format
    (or None if empty).  Optional keys: "mode" ("picture" prints the ES picture, "text" the typed table), and "image"
    (relative path of the picture) on "main" and on each plan."""
    if not isinstance(obj, dict):
        return None
    main = obj.get("main") or obj.get("main_table") or {}
    main_rows = _rows(main.get("rows") if isinstance(main, dict) else main)
    main_img = str(main.get("image") or "").strip() if isinstance(main, dict) else ""
    plans = []
    for p in obj.get("plans") or []:
        if not isinstance(p, dict):
            continue
        rows = _rows(p.get("rows") or p.get("table"))
        img = str(p.get("image") or "").strip()
        if not rows and not img:
            continue
        title = (p.get("title") or "").strip()
        item = {"part": p.get("part") if p.get("part") in PARTS else part_from_text(title),
                "title": title, "rows": rows, "note": (p.get("note") or "").strip()}
        if img:
            item["image"] = img
        plans.append(item)
    if not main_rows and not main_img and not plans:
        return None
    m = {"rows": main_rows}
    if main_img:
        m["image"] = main_img
    out = {"main": m, "main_note": (obj.get("main_note") or "").strip(), "plans": plans}
    mode = obj.get("mode")
    out["mode"] = mode if mode in ("picture", "text") else ("picture" if main_img and not main_rows else "text")
    return out


def plan_for_part(tables: dict | None, part: str) -> dict | None:
    """The 'Payment Plan for <part> Part' table.  A single unlabelled plan belongs to whichever part is being made."""
    plans = (tables or {}).get("plans") or []
    for p in plans:
        if p.get("part") == part:
            return p
    unlabelled = [p for p in plans if not p.get("part")]
    if len(plans) == 1 and unlabelled:
        return unlabelled[0]
    return None


def has_main(tables: dict | None) -> bool:
    m = (tables or {}).get("main") or {}
    return bool(m.get("rows") or m.get("image"))


def abs_path(rel: str):
    """Stored picture path -> file on disk (paths are kept relative to the project folder)."""
    from pathlib import Path
    from . import config
    p = Path(rel)
    return p if p.is_absolute() else config.BASE_DIR / p


def rel_path(path) -> str:
    from pathlib import Path
    from . import config
    try:
        return str(Path(path).resolve().relative_to(config.BASE_DIR.resolve())).replace("\\", "/")
    except ValueError:
        return str(path)


# --------------------------------------------------------------------------- grid layout
def layout(rows: list[list[dict]]) -> tuple[int, int, list[tuple[int, int, int, int, dict]]]:
    """HTML-style rows -> (nrows, ncols, [(r, c, rowspan, colspan, cell)]).  Tolerates ragged / overflowing input."""
    occupied: set[tuple[int, int]] = set()
    placed = []
    ncols = 0
    for r, row in enumerate(rows):
        c = 0
        for cell in row:
            while (r, c) in occupied:
                c += 1
            rs, cs = cell.get("rs", 1), cell.get("cs", 1)
            rs = min(rs, len(rows) - r)
            for dr in range(rs):
                for dc in range(cs):
                    occupied.add((r + dr, c + dc))
            placed.append((r, c, rs, cs, cell))
            c += cs
            ncols = max(ncols, c)
    return len(rows), ncols, placed


# --------------------------------------------------------------------------- numbers / checks
_NUM = re.compile(r"-?\d[\d,]*\.?\d*")


def to_decimal(s: str):
    m = _NUM.search((s or "").replace("₹", ""))
    if not m:
        return None
    try:
        return Decimal(m.group(0).replace(",", ""))
    except InvalidOperation:
        return None


def is_numeric_text(s: str) -> bool:
    """An amount (has a decimal point or digit grouping) - plain serial numbers such as '1' are not amounts."""
    t = (s or "").strip().replace("₹", "").replace("Rs.", "").strip()
    return bool(re.fullmatch(r"[A-Za-z$£€]{0,3}\s*-?\d[\d,]*(\.\d+)?", t)) and ("." in t or "," in t)


def _row_texts(rows):
    n, m, placed = layout(rows)
    grid: dict[int, list[tuple[int, str]]] = {}
    for r, c, rs, cs, cell in placed:
        grid.setdefault(r, []).append((c, cell["t"]))
    return [[t for _, t in sorted(v)] for _, v in sorted(grid.items())]


def total_of(rows) -> Decimal | None:
    """The last number on the row whose first text is 'Total' - used only for consistency warnings."""
    for texts in _row_texts(rows):
        if texts and re.fullmatch(r"(?i)total\W*", texts[0].strip()):
            for t in reversed(texts):
                v = to_decimal(t) if is_numeric_text(t) else None
                if v is not None:
                    return v
    return None


def check(tables: dict | None, lines: list[dict], ccy_amount_by_part: dict | None = None) -> list[str]:
    """Plain-language warnings if the copied tables disagree with the figures in the form."""
    w: list[str] = []
    if not tables:
        return w
    if not has_main(tables):
        w.append("ES tables: the main (top) table was not captured - the Office Memorandum will print the computed table instead.")
    elif tables["main"]["rows"]:
        tot = total_of(tables["main"]["rows"])
        s = sum((Decimal(str(l.get("amount") or 0).replace(",", "")) for l in lines), Decimal(0)) if lines else None
        if tot is not None and s and abs(tot - s) > Decimal("0.01"):
            w.append(f"ES tables: the copied main table's TOTAL ({tot:,.2f}) differs from the sum of the ES budget rows ({s:,.2f}) - "
                     f"check the copied table against the ES.")
    for p in tables.get("plans", []):
        if not p.get("part") and len(tables.get("plans", [])) > 1:
            w.append(f"ES tables: could not tell which part '{p.get('title', '')}' belongs to - set it in the table editor.")
    for part, amt in (ccy_amount_by_part or {}).items():
        if amt and not plan_for_part(tables, part):
            w.append(f"ES tables: no 'Payment Plan for {part} Part' table was found in the ES - the {part} OM will print the computed plan table.")
    return w


# --------------------------------------------------------------------------- reading a text-layer ES (no AI needed)
def _edges(vals, tol=2.0):
    out: list[float] = []
    for v in sorted(vals):
        if not out or v - out[-1] > tol:
            out.append(v)
    return out


def _idx(edges, v, tol=2.0):
    best = min(range(len(edges)), key=lambda i: abs(edges[i] - v))
    return best


def from_text_layer(pdf_path) -> dict | None:
    """Use PyMuPDF's table finder.  Works for ES notes that have a real text layer; returns None for scans / no tables."""
    import pymupdf as fitz
    doc = fitz.open(str(pdf_path))
    found = []          # (page_no, bbox, rows)
    blocks_by_page = {}
    try:
        for pno in range(min(len(doc), 3)):
            page = doc[pno]
            lines = []
            for blk in page.get_text("dict")["blocks"]:
                for ln in blk.get("lines", []):
                    txt = "".join(sp["text"] for sp in ln["spans"]).strip()
                    if txt:
                        lines.append((ln["bbox"][1], ln["bbox"][3], txt))
            blocks_by_page[pno] = sorted(lines)
            for tb in page.find_tables().tables:
                cells = [c for c in tb.cells if c]
                if tb.row_count < 2 or tb.col_count < 2 or not cells:
                    continue
                xs = _edges([c[0] for c in cells] + [c[2] for c in cells])
                ys = _edges([c[1] for c in cells] + [c[3] for c in cells])
                placed = []
                for c in cells:
                    r0, r1 = _idx(ys, c[1]), _idx(ys, c[3])
                    c0, c1 = _idx(xs, c[0]), _idx(xs, c[2])
                    txt = page.get_textbox(fitz.Rect(c)).strip().replace("\r", "")
                    txt = re.sub(r"[ \t]+", " ", txt)
                    placed.append((r0, c0, max(1, r1 - r0), max(1, c1 - c0), txt))
                placed.sort()
                rows: list[list[dict]] = []
                for r in sorted({p[0] for p in placed}):
                    rows.append([{"t": t, "rs": rs, "cs": cs} for (rr, cc, rs, cs, t) in placed if rr == r])
                found.append((pno, tuple(tb.bbox), rows))
    finally:
        pass
    if not found:
        doc.close()
        return None
    found.sort(key=lambda f: (f[0], f[1][1]))
    main_page, main_bbox, main_rows = found[0]
    out = {"main": {"rows": main_rows}, "main_note": "", "plans": []}

    def lines_between(pno, y0, y1):
        """[(top, bottom, text)] of the text lines whose middle lies between y0 and y1 (page coordinates)."""
        return [(a, b, t) for (a, b, t) in blocks_by_page.get(pno, []) if y0 <= (a + b) / 2 <= y1]

    def paragraphs(lines):
        """Consecutive lines (gap smaller than a line) are one wrapped paragraph."""
        out, prev = [], None
        for a, b, t in lines:
            if prev is not None and a - prev < 4:
                out[-1] += " " + t
            else:
                out.append(t)
            prev = b
        return out

    nxt_top = found[1][1][1] if len(found) > 1 and found[1][0] == main_page else 10 ** 6
    between = lines_between(main_page, main_bbox[3], nxt_top)
    title_idx = next((i for i, (_, _, t) in enumerate(between) if re.search(r"(?i)payment\s+plan", t)), None)
    out["main_note"] = "\n".join(paragraphs(between[:title_idx] if title_idx is not None else between)).strip()
    for i, (pno, bbox, rows) in enumerate(found[1:], start=1):
        prev_bottom = found[i - 1][1][3] if found[i - 1][0] == pno else 0
        head = lines_between(pno, prev_bottom, bbox[1])
        title = next((t for (_, _, t) in reversed(head) if re.search(r"(?i)payment\s+plan", t)), "")
        nxt = found[i + 1][1][1] if i + 1 < len(found) and found[i + 1][0] == pno else 10 ** 6
        after = lines_between(pno, bbox[3], nxt)
        note = ""
        if after and after[0][2][:1] in ("*", "#"):
            note = paragraphs(after)[0]
        out["plans"].append({"part": part_from_text(title), "title": title, "rows": rows, "note": note})
    doc.close()
    return normalize(out)
