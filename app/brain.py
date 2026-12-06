"""Optional local language model (the Brain) through Ollama. Fully on this PC. Never downloads anything by itself."""
import json
import time
import urllib.request

from . import config, db


def _call(path, payload=None, timeout=5):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(config.BRAIN_URL + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def status():
    try:
        tags = _call("/api/tags", timeout=2)
        return {"running": True, "models": [m["name"] for m in tags.get("models", [])]}
    except Exception:
        return {"running": False, "models": []}


def model_name(conn=None):
    return (db.get_setting(conn, "brain_model", config.BRAIN_MODEL) if conn else config.BRAIN_MODEL)


def chat(messages, model=None, timeout=240):
    r = _call("/api/chat", {"model": model or config.BRAIN_MODEL, "messages": messages, "stream": False,
                            "options": {"num_predict": 300, "temperature": 0.3}}, timeout=timeout)
    return r["message"]["content"].strip()


def benchmark(model=None):
    """Measures real speed in words (tokens) per second."""
    t = time.time()
    r = _call("/api/chat", {"model": model or config.BRAIN_MODEL, "stream": False,
                            "messages": [{"role": "user", "content": "Count from one to twenty in words."}],
                            "options": {"num_predict": 60}}, timeout=600)
    n = r.get("eval_count", 0)
    dur = r.get("eval_duration", 0) / 1e9 or (time.time() - t)
    return {"tokens": n, "seconds": round(dur, 1), "tokens_per_sec": round(n / dur, 2) if dur else 0}
