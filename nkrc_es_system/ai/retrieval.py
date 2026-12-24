"""
Finds the most relevant chunks for a question/query using cosine similarity
over the embeddings stored by ai/indexer.py. Pure Python (no numpy dependency)
since chunk counts per case are small (tens to low hundreds).
"""
import math
from database import db


def _cosine(a, b):
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def search(case_id, query_vector, top_k=6, source_filter=None, min_score=0.0):
    """Returns top_k chunks (as dicts with an added 'score' key), highest similarity first."""
    chunks = db.get_chunks(case_id, source=source_filter)
    scored = []
    for c in chunks:
        if not c.get("embedding"):
            continue
        score = _cosine(query_vector, c["embedding"])
        if score >= min_score:
            scored.append({**c, "score": score})
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:top_k]
