"""Tiny Ollama HTTP client (standard library only)."""
from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.request

VISION_HINTS = ("vl", "vision", "llava", "minicpm-v", "gemma3", "granite3.2-vision", "moondream", "bakllava")
TEXT_PREFERENCE = ("qwen2.5", "qwen3", "llama3.1", "llama3.2", "llama3", "mistral", "gemma2", "phi4", "gemma3")


class OllamaError(RuntimeError):
    pass


def _req(url: str, payload: dict | None, timeout: int):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.URLError as e:
        raise OllamaError(f"Cannot reach Ollama at {url.split('/api')[0]} ({e.reason}). Is `ollama serve` running?") from e
    except TimeoutError as e:
        raise OllamaError("Ollama timed out - try a smaller model or raise the timeout in Settings.") from e
    except json.JSONDecodeError as e:
        raise OllamaError("Ollama returned something that is not JSON.") from e


def list_models(base_url: str, timeout: int = 5) -> list[str]:
    out = _req(base_url.rstrip("/") + "/api/tags", None, timeout)
    return sorted(m["name"] for m in out.get("models", []))


def is_vision(name: str) -> bool:
    n = name.lower()
    return any(h in n for h in VISION_HINTS)


def pick_models(installed: list[str], text_model: str = "", vision_model: str = "") -> tuple[str | None, str | None]:
    """Use the configured model if it is installed, otherwise choose sensibly from what is installed."""
    def have(m):
        return m and (m in installed or any(i.split(":")[0] == m.split(":")[0] and ":" not in m for i in installed))

    vis = vision_model if have(vision_model) else next((m for m in installed if is_vision(m)), None)
    txt = text_model if have(text_model) else None
    if not txt:
        non_vis = [m for m in installed if not is_vision(m)]
        for pref in TEXT_PREFERENCE:
            txt = next((m for m in non_vis if m.lower().startswith(pref)), None)
            if txt:
                break
        txt = txt or (non_vis[0] if non_vis else vis)
    return txt, vis


def chat_json(base_url: str, model: str, prompt: str, schema: dict | None = None, images: list[bytes] | None = None,
              timeout: int = 75, system: str | None = None) -> dict:
    """Ask for JSON; returns the parsed object.  `schema` is passed as Ollama structured output."""
    msg = {"role": "user", "content": prompt}
    if images:
        msg["images"] = [base64.b64encode(i).decode() for i in images]
    messages = ([{"role": "system", "content": system}] if system else []) + [msg]
    payload = {"model": model, "messages": messages, "stream": False, "keep_alive": "10m", "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 900},
               "format": schema or "json"}
    out = _req(base_url.rstrip("/") + "/api/chat", payload, timeout)
    content = (out.get("message") or {}).get("content", "")
    return parse_json_loose(content)


def parse_json_loose(text: str) -> dict:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, flags=re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
    raise OllamaError("The model did not return valid JSON.")
