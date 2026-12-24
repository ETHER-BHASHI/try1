"""
Extracts text from PDF files (Minutes / PO / Invoice).

Since the user's documents are scanned/OCR PDFs, we:
 1. Try to pull an existing text layer with PyMuPDF (fast, exact) --
    some "scanned" PDFs already have an invisible OCR text layer baked in
    by the scanner software.
 2. If that yields too little text, rasterize each page and run Tesseract
    OCR ourselves.

Everything here runs fully offline/local -- no network calls.
"""
try:
    import pymupdf as fitz  # PyMuPDF (new name)
except ImportError:  # older PyMuPDF
    import fitz
import pytesseract
from PIL import Image
import io

MIN_CHARS_TO_TRUST_TEXT_LAYER = 40  # per page, below this we assume it's a flat scan


def extract_text_from_pdf(pdf_path, dpi=200, ocr_lang="eng"):
    """Returns (full_text, per_page_texts, method) where method is 'text_layer' or 'ocr' or 'mixed'."""
    doc = fitz.open(pdf_path)
    page_texts = []
    methods = []
    total_pages = len(doc)
    import os as _os
    fname = _os.path.basename(pdf_path)

    # Pages with a text layer are free.  Flat scans are OCR'd a few pages at a time (Tesseract is a separate
    # process, so threads really do run in parallel) - capped so the computer stays usable.
    from concurrent.futures import ThreadPoolExecutor
    import os as _os2
    workers = max(1, min(3, (_os2.cpu_count() or 2) // 2))
    results = [None] * total_pages
    todo = []
    for page_index in range(total_pages):
        native_text = doc[page_index].get_text("text") or ""
        if len(native_text.strip()) >= MIN_CHARS_TO_TRUST_TEXT_LAYER:
            results[page_index] = (native_text, "text_layer")
        else:
            zoom = dpi / 72.0
            pix = doc[page_index].get_pixmap(matrix=fitz.Matrix(zoom, zoom), colorspace=fitz.csGRAY)
            todo.append((page_index, pix.tobytes("png")))

    def _ocr(item):
        idx, png = item
        txt = pytesseract.image_to_string(Image.open(io.BytesIO(png)), lang=ocr_lang, config="--oem 1 --psm 6")
        print(f"  [OCR] {fname}: page {idx + 1}/{total_pages} done (ocr)", flush=True)
        return idx, txt

    if todo:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for idx, txt in ex.map(_ocr, todo):
                results[idx] = (txt, "ocr")
    for txt, m in results:
        page_texts.append(txt)
        methods.append(m)

    doc.close()
    full_text = "\n\n".join(page_texts)
    method = "mixed" if len(set(methods)) > 1 else (methods[0] if methods else "none")
    return full_text, page_texts, method


def extract_text_from_image(image_path, ocr_lang="eng"):
    """For cases where the user has a plain scanned image instead of a PDF."""
    img = Image.open(image_path)
    return pytesseract.image_to_string(img, lang=ocr_lang)
