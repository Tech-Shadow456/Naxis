"""Auto paper account: a virtual wallet that follows chosen signals by itself, with proper position sizing and fees, so you can watch for weeks whether a rule makes money
before you trust it with real money. Nothing here touches an exchange."""
import time

from . import config, db, market

DEFAULTS = {"on": 0, "start": 100000.0, "risk_pct": 1.0, "source": "momentum", "stop_pct": 2.0, "target_pct": 4.0}


def settings(conn):
    out = {}
    for k, d in DEFAULTS.items():
        v = db.get_setting(conn, "auto_" + k, d)
        try:
            out[k] = v if isinstance(d, str) else float(v)
        except (TypeError, ValueError):
            out[k] = d
    out["on"] = int(out["on"])
    return out


def save_settings(conn, body):
    lim = {"on": (0, 1), "start": (1000, 1e9), "risk_pct": (0.1, 10), "stop_pct": (0.5, 20), "target_pct": (0.5, 100)}
    for k, (lo, hi) in lim.items():
        if k in body:
            v = float(body[k])
            if not lo <= v <= hi:
                raise ValueError(f"{k} must be between {lo:g} and {hi:g}")
            db.set_setting(conn, "auto_" + k, v)
    if "source" in body:
        if body["source"] not in ("momentum", "setups", "both"):
            raise ValueError("source must be momentum, setups or both")
        db.set_setting(conn, "auto_source", body["source"])
    return settings(conn)


def _rate(conn, symbol):
    return 1.0 if symbol.endswith("INR") else market.inr_rate(conn)


def equity(conn):
    st = settings(conn)
    return st["start"] + (conn.execute("SELECT COALESCE(SUM(pnl),0) FROM auto_trades WHERE status='closed'").fetchone()[0] or 0.0)


def on_signal(conn, symbol, price, source, now=None, risky=False):
    """Open a virtual trade for a signal (if the account is on, the source is wanted, the coin is not risky and not already held)."""
    st = settings(conn)
    now = int(now or time.time())
    if not st["on"] or risky or price <= 0:
        return None
    if st["source"] not in (source, "both"):
        return None
    if conn.execute("SELECT 1 FROM auto_trades WHERE symbol=? AND status='open'", (symbol,)).fetchone():
        return None
    if conn.execute("SELECT COUNT(*) FROM auto_trades WHERE status='open'").fetchone()[0] >= 8:
        return None
    rate = _rate(conn, symbol)
    eq = equity(conn)
    stop, target = price * (1 - st["stop_pct"] / 100), price * (1 + st["target_pct"] / 100)
    loss_per = (price - stop) + price * config.BUY_COST + stop * config.SELL_COST                 # native quote per coin if the stop is hit
    qty = (eq * st["risk_pct"] / 100 / rate) / loss_per
    qty = min(qty, eq * 0.25 / rate / (price * (1 + config.BUY_COST)))                              # never more than 25% of the account in one trade
    if qty <= 0:
        return None
    cur = conn.execute("INSERT INTO auto_trades(ts,symbol,source,entry,stop,target,qty,expires) VALUES(?,?,?,?,?,?,?,?)", (now, symbol, source, price, stop, target, qty, now + config.HORIZON_SEC))
    conn.commit()
    return cur.lastrowid


def check(conn, prices, now=None):
    now = int(now or time.time())
    closed = 0
    for t in conn.execute("SELECT * FROM auto_trades WHERE status='open'").fetchall():
        p = prices.get(t["symbol"])
        if not p:
            continue
        exit_p = None
        if p <= t["stop"]:
            exit_p = t["stop"]
        elif p >= t["target"]:
            exit_p = t["target"]
        elif now >= t["expires"]:
            exit_p = p
        if exit_p is None:
            continue
        pnl = t["qty"] * (exit_p * (1 - config.SELL_COST) - t["entry"] * (1 + config.BUY_COST)) * _rate(conn, t["symbol"])
        conn.execute("UPDATE auto_trades SET status='closed', exit_price=?, exit_ts=?, pnl=? WHERE id=?", (exit_p, now, pnl, t["id"]))
        conn.execute("UPDATE auto_trades SET equity_after=? WHERE id=?", (equity(conn), t["id"]))
        closed += 1
    if closed:
        conn.commit()
    return closed


def summary(conn):
    st = settings(conn)
    rows = [dict(r) for r in conn.execute("SELECT * FROM auto_trades ORDER BY id DESC LIMIT 200")]
    closed = [r for r in rows if r["status"] == "closed"]
    wins = sum(r["pnl"] > 0 for r in closed)
    eq = equity(conn)
    curve, c = [[0, st["start"]]], st["start"]
    for r in sorted(closed, key=lambda r: r["exit_ts"]):
        c += r["pnl"]
        curve.append([r["exit_ts"], c])
    return {"settings": st, "equity": eq, "start": st["start"], "return_pct": (eq / st["start"] - 1) * 100, "trades": len(closed), "win_rate": wins / len(closed) if closed else None,
            "avg_pnl": sum(r["pnl"] for r in closed) / len(closed) if closed else None, "open": [r for r in rows if r["status"] == "open"], "recent": closed[:30], "curve": curve[-300:]}
