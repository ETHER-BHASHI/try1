"""Picture copy of the ES tables - for scanned ES notes (no AI, no typing: what you see in the ES is what is printed).

Finds the ruled tables on the scanned page from their border lines (Pillow only), crops each one - together with the
text printed directly under it (and, for the payment plans, the heading above) - cleans the paper tint to white and
saves PNG files next to the uploaded ES.  The first table is the main table, the others are the payment plans.
"""
from __future__ import annotations

from pathlib import Path

DETECT_DPI = 100
CROP_DPI = 300
DARK = 105          # grey level below which a pixel counts as a ruled line
INK = 170           # grey level below which a pixel counts as text (tinted text such as blue notes included)


def _runs(row: bytes, thr: int, min_len: int, max_gap: int = 2):
    """[(start, end)] of dark runs >= min_len (gaps of up to max_gap light pixels are bridged: scan noise)."""
    out, start, last, n = [], None, None, len(row)
    for i in range(n):
        if row[i] < thr:
            if start is None:
                start = i
            last = i
        elif start is not None and i - last > max_gap:
            if last - start + 1 >= min_len:
                out.append((start, last))
            start = None
    if start is not None and last - start + 1 >= min_len:
        out.append((start, last))
    return out


def _merge_lines(segs, tol=3):
    """Segments (pos, a, b) from neighbouring pixel rows that overlap -> one line each."""
    segs.sort()
    lines = []
    for pos, a, b in segs:
        for ln in lines:
            if pos - ln[1] <= tol and a <= ln[3] + tol and b >= ln[2] - tol:
                ln[1] = pos
                ln[2], ln[3] = min(ln[2], a), max(ln[3], b)
                break
        else:
            lines.append([pos, pos, a, b])
    return [((p0 + p1) / 2, a, b) for p0, p1, a, b in lines]


def _join_colinear(lines, max_gap=40, tol=3):
    """(y, a, b) segments on the same row of the page (scan noise / a column border breaks the line) -> one line."""
    lines = sorted(lines)
    out = []
    for y, a, b in lines:
        for ln in out:
            if abs(ln[0] - y) <= tol and a <= ln[2] + max_gap and b >= ln[1] - max_gap:
                ln[1], ln[2] = min(ln[1], a), max(ln[2], b)
                break
        else:
            out.append([y, a, b])
    return [tuple(x) for x in out]


def find_tables(gray, min_w: int, min_h: int, dark: int = DARK):
    """gray: PIL 'L' image.  A table = a stack of long horizontal rules joined by vertical rules.
    Returns [(x0, y0, x1, y1)] top to bottom."""
    w, h = gray.size
    data = gray.tobytes()
    hs = []
    for y in range(h):
        for a, b in _runs(data[y * w:(y + 1) * w], dark, 30):
            hs.append((y, a, b))
    t = gray.transpose(5)          # Image.TRANSPOSE: x and y swapped, so a vertical rule becomes a horizontal run
    tdata = t.tobytes()
    vs = []
    for x in range(w):
        for a, b in _runs(tdata[x * h:(x + 1) * h], dark, 18):
            vs.append((x, a, b))
    H = [ln for ln in _join_colinear(_merge_lines(hs)) if min_w <= ln[2] - ln[1] < 0.97 * w]   # page-wide = scan border
    V = [ln for ln in _merge_lines(vs) if ln[2] - ln[1] < 0.6 * h]                         # page-high = binding margin
    H.sort()
    groups, cur = [], []
    for ln in H:
        if cur:
            prev = cur[-1]
            # joined by at least 3 vertical rules (a real table has a column border per column; one stray stroke is not enough)
            joined = sum(1 for vx, va, vb in V if va <= prev[0] + 6 and vb >= ln[0] - 6
                         and max(prev[1], ln[1]) - 4 <= vx <= min(prev[2], ln[2]) + 4) >= 3
            if joined and ln[0] - prev[0] <= 0.5 * h:
                cur.append(ln)
                continue
            groups.append(cur)
        cur = [ln]
    if cur:
        groups.append(cur)
    boxes = []
    for g in groups:
        if len(g) < 2:
            continue
        x0, x1 = min(l[1] for l in g), max(l[2] for l in g)
        y0, y1 = g[0][0], g[-1][0]
        if y1 - y0 >= min_h:
            boxes.append((int(x0), int(y0), int(x1), int(y1)))
    return boxes


def _bands(gray, x0, x1, y_from, y_to, thr=INK, min_ink=3):
    """Text bands (top, bottom) between two rows, from the ink in the column range x0..x1."""
    w = gray.size[0]
    data = gray.tobytes()
    bands, cur = [], None
    for y in range(max(0, y_from), min(gray.size[1], y_to)):
        row = data[y * w + x0: y * w + x1]
        ink = sum(1 for v in row if v < thr)
        if ink >= min_ink:
            cur = [cur[0], y] if cur else [y, y]
        elif cur:
            bands.append(tuple(cur))
            cur = None
    if cur:
        bands.append(tuple(cur))
    return [b for b in bands if b[1] - b[0] >= 3]


def _note_below(gray, box, limit_y):
    """Bottom edge of the first paragraph printed under the table (wrapped lines stay together)."""
    x0, y0, x1, y1 = box
    bands = _bands(gray, x0, x1, y1 + 4, limit_y)
    bands = [b for b in bands if b[1] < limit_y - 2]      # a line the limit would slice in half is not ours: leave it out
    if not bands:
        return y1
    first = bands[0]
    if first[0] - y1 > 28:                  # nothing close under the table
        return y1
    bottom, prev = first[1], first
    for b in bands[1:]:
        gap, hgt = b[0] - prev[1], max(prev[1] - prev[0], 8)
        if gap > 0.45 * hgt + 2:
            break
        bottom, prev = b[1], b
    return bottom


def _title_above(gray, box, limit_y):
    """Top edge of the heading line printed just above a table (e.g. 'Payment Plan for CSIR Part')."""
    x0, y0, x1, y1 = box
    bands = _bands(gray, x0, x1, max(limit_y, y0 - 60), y0 - 2)
    if bands and y0 - bands[-1][1] <= 22:
        return bands[-1][0]
    return y0


def _clean(img):
    """Grey, paper tint -> white, text stays dark.  Keeps anti-aliasing."""
    from PIL import ImageFilter, ImageOps
    g = ImageOps.autocontrast(img.convert("L"), cutoff=1)
    g = g.filter(ImageFilter.UnsharpMask(radius=1.6, percent=160, threshold=2))        # crisper letter edges on soft scans
    return g.point(lambda v: 255 if v >= 200 else int(v * 255 / 200 * 0.8))


def crop_tables(pdf_path, out_dir, stem: str | None = None, max_pages: int = 1) -> list[dict]:
    """Returns [{"page", "kind": "main"|"plan", "path": Path}] for the ES page (first page by default)."""
    import pymupdf as fitz
    from PIL import Image
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = stem or Path(pdf_path).stem
    doc = fitz.open(str(pdf_path))
    res = []
    for pno in range(min(len(doc), max_pages)):
        page = doc[pno]
        px = page.get_pixmap(dpi=DETECT_DPI)
        small = Image.frombytes("RGB", (px.width, px.height), px.samples).convert("L")
        boxes = []
        for dark in (DARK, 140, 165):          # faint scans need a more generous 'dark'
            boxes = find_tables(small, int(px.width * 0.6), int(px.height * 0.04), dark)
            if boxes:
                break
        if not boxes:
            continue
        big_px = page.get_pixmap(dpi=CROP_DPI)
        big = Image.frombytes("RGB", (big_px.width, big_px.height), big_px.samples)
        k = CROP_DPI / DETECT_DPI
        for i, box in enumerate(boxes):
            x0, y0, x1, y1 = box
            nxt_top = boxes[i + 1][1] - 2 if i + 1 < len(boxes) else px.height
            top = y0 if i == 0 else _title_above(small, box, boxes[i - 1][3] + 2)
            bottom = _note_below(small, box, nxt_top if i + 1 == len(boxes) else _title_above(small, boxes[i + 1], y1 + 2))
            pad = 4
            floor = 0 if i == 0 else boxes[i - 1][3] + 3          # never include the previous table's bottom edge
            rect = (max(0, x0 - pad), max(floor, top - pad), min(px.width, x1 + pad), min(px.height, bottom + pad))
            crop = big.crop(tuple(int(v * k) for v in rect))
            path = out_dir / f"{stem}_p{pno + 1}_{'main' if i == 0 else 'plan%d' % i}.png"
            _clean(crop).save(path, optimize=True)
            res.append({"page": pno, "kind": "main" if i == 0 else "plan", "path": path})
    doc.close()
    return res


def crop_region(pdf_path, page_no: int, box: tuple[float, float, float, float], out_path) -> Path:
    """Cut a rectangle the user marked on the page (box = x0, y0, x1, y1 as fractions 0..1 of the page) -> clean PNG."""
    import pymupdf as fitz
    from PIL import Image
    doc = fitz.open(str(pdf_path))
    page = doc[max(0, min(page_no, len(doc) - 1))]
    px = page.get_pixmap(dpi=CROP_DPI)
    im = Image.frombytes("RGB", (px.width, px.height), px.samples)
    x0, y0, x1, y1 = (max(0.0, min(1.0, float(v))) for v in box)
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    rect = (int(x0 * px.width), int(y0 * px.height), int(x1 * px.width), int(y1 * px.height))
    if rect[2] - rect[0] < 40 or rect[3] - rect[1] < 20:
        raise ValueError("The marked area is too small.")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    _clean(im.crop(rect)).save(out_path, optimize=True)
    doc.close()
    return out_path
