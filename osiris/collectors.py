"""Collectors: turn raw sources into normalized request records + capacity samples.

Request record (dict): ts, model, prompt (or prompt_hash), prompt_tokens,
completion_tokens, latency_ms. Extra fields pass through.

Adding a collector
------------------
Implement a class with a ``collect()`` method that returns a list of request
dicts. Pass instances into ``daemon.main()`` or wire them into the config.
See CONTRIBUTING.md for the field contract.
"""

import hashlib
import json
import time
import urllib.request

PREFIX_CHARS = 512  # how much leading prompt we fingerprint for prefix analysis


def _prefix_hash(prompt, chars=PREFIX_CHARS):
    return hashlib.sha256(prompt[:chars].encode("utf-8", "replace")).hexdigest()[:16]


def normalize(rec, hash_prompts=False):
    """Normalize one raw record; optionally strip raw prompt text (privacy)."""
    prompt = rec.get("prompt", "")
    out = {
        "ts": float(rec.get("ts", time.time())),
        "model": rec.get("model", "unknown"),
        "prompt_tokens": int(rec.get("prompt_tokens") or max(1, len(prompt) // 4)),
        "completion_tokens": int(rec.get("completion_tokens") or 0),
        "latency_ms": int(rec.get("latency_ms") or 0),
        "prefix_hash": rec.get("prefix_hash") or _prefix_hash(prompt),
    }
    if hash_prompts:
        out["prompt"] = ""
        out["prompt_sketch"] = hashlib.sha256(
            " ".join(prompt.lower().split()).encode("utf-8", "replace")).hexdigest()
    else:
        out["prompt"] = prompt
    return out


class JsonlRequestLog:
    """Tails a JSONL request log; remembers file offset between scrapes.

    Expected record shape (extra fields ignored)::

        {"ts": 1700000000.0, "model": "llama3:8b", "prompt": "...",
         "prompt_tokens": 128, "completion_tokens": 64, "latency_ms": 1200}
    """

    def __init__(self, path, hash_prompts=False):
        self.path = path
        self.offset = 0
        self.hash_prompts = hash_prompts

    def collect(self):
        records = []
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                f.seek(self.offset)
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        records.append(normalize(json.loads(line), self.hash_prompts))
                    except (json.JSONDecodeError, ValueError, TypeError):
                        continue
                self.offset = f.tell()
        except FileNotFoundError:
            pass
        return records


class OllamaPoller:
    """Samples Ollama /api/ps for capacity/idle signal. One sample per scrape."""

    def __init__(self, base_url="http://127.0.0.1:11434", timeout=3):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def sample(self):
        try:
            with urllib.request.urlopen(
                    self.base_url + "/api/ps", timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            models = data.get("models") or []
            return {"ts": time.time(), "ok": True,
                    "loaded_models": len(models),
                    "vram_bytes": sum(m.get("size_vram", 0) for m in models)}
        except Exception as e:  # network errors, JSON errors -> mark unreachable
            return {"ts": time.time(), "ok": False, "error": str(e)}
