"""An optional second opinion from Google's Gemini API (free tier). This NEVER places a trade and never
changes what the statistical model or the Trader do -- it only writes its own guess to the predictions
table under source="gemini", so it gets judged against the "do nothing" baseline exactly like everything
else in NAXIS. If it isn't actually any good, the scoreboard will show that plainly instead of hiding it.

Needs the person's own free Gemini API key (Settings -> Gemini). NAXIS never ships or pays for a key itself.
"""
import json
import time
import urllib.error
import urllib.request

from . import config, db, secrets_store

API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


def has_key(conn):
    return bool(db.get_setting(conn, "gemini_api_key", ""))


def api_key(conn):
    return secrets_store.decrypt(db.get_setting(conn, "gemini_api_key", ""))


def set_api_key(conn, key):
    db.set_setting(conn, "gemini_api_key", secrets_store.encrypt((key or "").strip()))


def model_name(conn):
    return db.get_setting(conn, "gemini_model", config.GEMINI_MODEL)


def _call(conn, prompt, timeout=20):
    key = api_key(conn)
    if not key:
        raise ValueError("No Gemini API key saved yet (Settings \u2192 Gemini). It has a free tier \u2014 get one at aistudio.google.com.")
    url = f"{API_BASE}/{model_name(conn)}:generateContent?key={key}"
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 220},
    }).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        detail = e.read().decode()[:200]
        if e.code in (400, 403):
            raise ValueError(f"Gemini rejected the request ({e.code}) \u2014 check the API key in Settings. {detail}")
        if e.code == 429:
            raise ValueError("Gemini's free tier is rate-limited and you hit that limit. Wait a bit and try again.")
        raise ValueError(f"Gemini error {e.code}: {detail}")
    try:
        return data["candidates"][0]["content"]["parts"][0]["text"].strip()
    except (KeyError, IndexError):
        raise ValueError("Gemini returned something NAXIS could not read: " + json.dumps(data)[:200])


def _prompt(symbol, snap):
    return (
        f"You are looking at real, already-computed market data for {symbol}, a crypto pair. You are NOT being asked "
        f"to predict the future from imagination -- just to weigh the numbers given.\n"
        f"Trend: {snap.get('trend', 'unknown')}. RSI(14): {snap.get('rsi')}. Volume vs average: {snap.get('vol_ratio')}x. "
        f"Last 1h change: {snap.get('ret_1h')}%. Order book: {snap.get('ob_ratio')} fraction buy-side. "
        f"Real buy/sell trade flow over the last 15 min: {snap.get('flow')}. Recent relevant news: {snap.get('news') or 'none'}.\n"
        f"In the next 60 minutes, is this coin more likely to rise about 4% first (UP), fall about 2% first (DOWN), "
        f"or do neither within that time (EXPIRED)? These thresholds already account for typical fees and taxes.\n"
        f"Answer with exactly one word first \u2014 UP, DOWN, or EXPIRED \u2014 then a dash, then one short plain-English "
        f"sentence on why, referencing the actual numbers above. Do not hedge with 'it could go either way'; pick one."
    )


def opinion(conn, symbol, snap):
    """Calls Gemini once, parses its verdict, and returns (label, probs, raw_text) without saving anything --
    the caller (the server endpoint) decides whether and how to record it, same as the Brain integration."""
    text = _call(conn, _prompt(symbol, snap))
    upper = text.upper()
    first_word = upper.split("-")[0].split()[0] if upper.split() else ""
    label = first_word if first_word in ("UP", "DOWN", "EXPIRED") else next(
        (w for w in upper.replace(",", " ").replace(".", " ").split() if w in ("UP", "DOWN", "EXPIRED")), "EXPIRED")
    probs = {"UP": (0.62, 0.19, 0.19), "DOWN": (0.19, 0.62, 0.19), "EXPIRED": (0.2, 0.2, 0.6)}[label]
    return label, probs, text
