"""
Splits a (possibly 40+ page) OCR'd document into small, page-tagged chunks,
embeds each chunk locally via Ollama, and stores them in SQLite for retrieval.

Why chunk at all: a 40-page Minutes document might discuss 30 different
publisher decisions. Asking an LLM to read all 40 pages at once for every
question is slow and error-prone (it tends to blend items together). Instead
we chunk, embed, and at question-time only pull the 4-6 most relevant chunks
into the model's context -- this is standard local RAG (retrieval-augmented
generation).

Chunking strategy:
  - Primary split: by page (we already have per-page OCR text).
  - Secondary split: Minutes documents list numbered agenda items (e.g.
    "Sr. No. XIV" / "Sr No: 14"); if a page contains multiple such markers
    we split further on them, since a page often covers 2-4 short items.
  - A page/item longer than ~900 characters is further split into ~700-char
    windows with 100-char overlap, so no single chunk overwhelms the model's
    context and nothing gets lost at a chunk boundary.
"""
import re
from database import db

AGENDA_MARKER = re.compile(r"(?=Sr\.?\s*No\.?\s*[:\-]?\s*[IVXLCDM\d]+)", re.IGNORECASE)
MAX_CHUNK_CHARS = 700
OVERLAP_CHARS = 100


def _sliding_window(text, max_chars=MAX_CHUNK_CHARS, overlap=OVERLAP_CHARS):
    text = text.strip()
    if len(text) <= max_chars:
        return [text] if text else []
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        chunks.append(text[start:end])
        if end == len(text):
            break
        start = end - overlap
    return chunks


def chunk_document(page_texts):
    """page_texts: list[str], one entry per PDF page (from extraction/ocr.py).
    Returns list of {"page_no": int, "text": str}."""
    chunks = []
    for page_no, page_text in enumerate(page_texts, start=1):
        page_text = page_text.strip()
        if not page_text:
            continue

        # Try splitting on agenda-item markers first (Minutes documents)
        parts = AGENDA_MARKER.split(page_text)
        parts = [p.strip() for p in parts if p.strip()]

        if len(parts) <= 1:
            # No agenda markers found on this page -- treat whole page as one unit
            for sub in _sliding_window(page_text):
                chunks.append({"page_no": page_no, "text": sub})
        else:
            for part in parts:
                for sub in _sliding_window(part):
                    chunks.append({"page_no": page_no, "text": sub})

    return chunks


def index_document(case_id, source, page_texts, embed_fn):
    """Chunks the document and embeds+stores each chunk.
    embed_fn: a function(text) -> list[float] or None (injected so this module
    doesn't hard-depend on Ollama being importable/available at call time).
    Returns the number of chunks successfully indexed."""
    db.clear_chunks(case_id, source)
    chunks = chunk_document(page_texts)
    print(f"  [AI index] {source}: {len(chunks)} chunks to embed...", flush=True)

    count = 0
    for i, c in enumerate(chunks):
        vector = embed_fn(c["text"])
        if vector is None:
            continue  # skip chunks that failed to embed rather than failing the whole doc
        db.save_chunk(case_id, source, c["page_no"], i, c["text"], vector)
        count += 1
        if (i + 1) % 5 == 0 or (i + 1) == len(chunks):
            print(f"  [AI index] {source}: embedded {i + 1}/{len(chunks)} chunks", flush=True)
    return count
