"""Scanner: pick conditions, see which coins match now, save the filter and get an alert when a new coin starts matching."""
import json
import time

from . import db, events, market

FIELDS = {"change_24h": "24h change %", "volume_usd": "24h volume ($)", "spread": "Spread %", "rsi": "RSI", "vol_ratio": "Volume vs normal (x)",
          "ob_ratio": "Buyers in book (0-1)", "score": "NAXIS score", "gain_5m": "Gain last 5 min %", "trend": "Trend (UP/DOWN)"}
OPS = {">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b, "==": lambda a, b: a == b}
_memory = {}          # filter id -> {symbol: time it last matched}


def rows(conn, det=None):
    rate = market.inr_rate(conn)
    out = []
    for r in conn.execute("SELECT m.*, s.rsi, s.vol_ratio, s.ob_ratio, s.score, s.trend FROM market_latest m LEFT JOIN scores s ON s.symbol=m.symbol WHERE m.price>0 AND m.symbol!='USDTINR'"):
        d = dict(r)
        d["volume_usd"] = (d["volume_quote"] or 0) / (rate if d["symbol"].endswith("INR") else 1)
        d["spread"] = (d["ask"] - d["bid"]) / d["ask"] * 100 if d["bid"] and d["ask"] else None
        g = det.gains(d["symbol"]) if det else None
        d["gain_5m"] = (g or {}).get("g5")
        out.append(d)
    return out


def matches(conn, conds, det=None, limit=80):
    clean = []
    for c in conds:
        if c.get("field") not in FIELDS or c.get("op") not in OPS:
            raise ValueError("Unknown filter field or operator")
        clean.append(c)
    hits = []
    for d in rows(conn, det):
        ok = True
        for c in clean:
            v = d.get(c["field"])
            if v is None:
                ok = False
                break
            want = c["value"] if c["field"] == "trend" else float(c["value"])
            if not OPS[c["op"]](v, want):
                ok = False
                break
        if ok:
            hits.append({k: d.get(k) for k in ("symbol", "price", "change_24h", "volume_usd", "spread", "rsi", "vol_ratio", "ob_ratio", "score", "trend", "gain_5m")})
    return sorted(hits, key=lambda h: -(h["volume_usd"] or 0))[:limit]


def save(conn, name, conds, alert):
    matches(conn, conds)                       # validates
    cur = conn.execute("INSERT INTO scan_filters(name,conds,alert,created_ts) VALUES(?,?,?,?)", ((name or "My filter")[:40], json.dumps(conds), 1 if alert else 0, int(time.time())))
    conn.commit()
    return cur.lastrowid


def listing(conn):
    return [dict(r, conds=json.loads(r["conds"])) for r in conn.execute("SELECT * FROM scan_filters ORDER BY id DESC")]


def delete(conn, fid):
    conn.execute("DELETE FROM scan_filters WHERE id=?", (int(fid),))
    conn.commit()
    _memory.pop(int(fid), None)


def toggle_alert(conn, fid, on):
    conn.execute("UPDATE scan_filters SET alert=? WHERE id=?", (1 if on else 0, int(fid)))
    conn.commit()


def run_alerts(conn, det=None, now=None):
    """For each filter with alerts on: tell the user about coins that just started matching (not seen in the last 30 minutes)."""
    now = int(now or time.time())
    sent = 0
    for f in conn.execute("SELECT * FROM scan_filters WHERE alert=1").fetchall():
        mem = _memory.setdefault(f["id"], {})
        for h in matches(conn, json.loads(f["conds"]), det, 40):
            if now - mem.get(h["symbol"], 0) >= 1800:
                if db.add_alert(conn, "medium", "scanner", h["symbol"], f"🔎 {h['symbol']} matches your filter '{f['name']}'",
                                f"24h {h['change_24h'] or 0:+.1f}%, spread {h['spread'] or 0:.2f}%, score {h['score'] if h['score'] is not None else '-'}.", ref=f"scan:{f['id']}:{h['symbol']}:{now // 1800}"):
                    sent += 1
                events.add(conn, h["symbol"], "scanner", f"Matches filter '{f['name']}'", "info", ref=f"scanev:{f['id']}:{h['symbol']}:{now // 1800}")
            mem[h["symbol"]] = now
    return sent
