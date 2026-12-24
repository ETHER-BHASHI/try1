"""
Thin client for a locally-running Ollama server (https://ollama.com).

Ollama runs as a background service on THIS computer at http://localhost:11434
once installed -- no internet is used by any function in this file. If Ollama
isn't installed/running, is_available() returns False and the rest of the app
falls back to the plain regex-based extraction (extraction/parse_fields.py).

Recommended models (pulled once, offline forever after):
    ollama pull nomic-embed-text     (274MB  -- for search/retrieval)
    ollama pull llama3.1:8b          (4.7GB  -- for reading & extraction)
If the target PC is slower, llama3.2:3b (2GB) is a lighter drop-in replacement.
"""
import json
import time
import requests

OLLAMA_URL = "http://localhost:11434"
CHAT_MODEL = "llama3.1:8b"
EMBED_MODEL = "nomic-embed-text"

_cache_value = None
_cache_time = 0
_CACHE_TTL_SECONDS = 5  # re-check at most this often, so starting Ollama is picked up quickly


def is_available(force_recheck=False):
    """Checks if the local Ollama server is reachable. Cached for a few
    seconds only (not indefinitely) so that starting Ollama after the app is
    already running gets picked up on the next page load, not just on app
    restart."""
    global _cache_value, _cache_time
    now = time.time()
    if not force_recheck and _cache_value is not None and (now - _cache_time) < _CACHE_TTL_SECONDS:
        return _cache_value
    try:
        r = requests.get(f"{OLLAMA_URL}/api/tags", timeout=2)
        _cache_value = r.status_code == 200
    except requests.exceptions.RequestException:
        _cache_value = False
    _cache_time = now
    return _cache_value


def list_installed_models():
    try:
        r = requests.get(f"{OLLAMA_URL}/api/tags", timeout=3)
        r.raise_for_status()
        return [m["name"] for m in r.json().get("models", [])]
    except requests.exceptions.RequestException:
        return []


def embed(text, model=EMBED_MODEL):
    """Returns a list[float] embedding vector, or None on failure."""
    try:
        r = requests.post(
            f"{OLLAMA_URL}/api/embeddings",
            json={"model": model, "prompt": text},
            timeout=30,
        )
        r.raise_for_status()
        return r.json().get("embedding")
    except requests.exceptions.RequestException:
        return None


def embed_batch(texts, model=EMBED_MODEL):
    """Convenience wrapper -- embeds a list of chunks, skipping any that fail."""
    results = []
    for t in texts:
        vec = embed(t, model=model)
        results.append(vec)
    return results


def chat(messages, model=CHAT_MODEL, temperature=0.1, timeout=120):
    """messages: [{"role": "system"|"user"|"assistant", "content": "..."}]
    Returns the assistant's reply text, or None on failure."""
    try:
        r = requests.post(
            f"{OLLAMA_URL}/api/chat",
            json={
                "model": model,
                "messages": messages,
                "stream": False,
                "options": {"temperature": temperature},
            },
            timeout=timeout,
        )
        r.raise_for_status()
        return r.json().get("message", {}).get("content", "")
    except requests.exceptions.RequestException:
        return None


def chat_json(messages, model=CHAT_MODEL, timeout=120):
    """Same as chat(), but strips markdown code fences and parses the reply as JSON.
    Returns a dict, or None if the model didn't return valid JSON."""
    raw = chat(messages, model=model, timeout=timeout)
    if raw is None:
        return None
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("```")[1]
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
    cleaned = cleaned.strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        # last-resort: grab the first {...} block
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(cleaned[start:end + 1])
            except json.JSONDecodeError:
                return None
        return None
