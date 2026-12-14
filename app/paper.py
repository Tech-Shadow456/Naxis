"""Practice (paper) positions and the stop-loss guard. NAXIS never places real orders."""
import time

from . import config, db, market


def net_pnl(entry, price, qty):
    """(amount, percent) you would make or lose selling now, after fees, GST and TDS (before 30% tax)."""
    cost = entry * qty * (1 + config.BUY_COST)
    got = price * qty * (1 - config.SELL_COST)
    return got - cost, (got - cost) / cost * 100.0


def when(ts, now):
    """Optional date given by the user (unix seconds). Must be a real past time."""
    if ts in (None, ""):
        return now
    ts = int(ts)
    if ts > now + 60 or ts < 1_400_000_000:
        raise ValueError("The date must be in the past")
    return ts


def open_position(conn, symbol, entry, qty, stop_price=None, target_price=None, note="", opened_ts=None):
    symbol = symbol.upper().strip()
    if not (symbol.endswith("USDT") or symbol.endswith("INR")):
        raise ValueError("Coin must end with USDT or INR, for example SOLUSDT")
    if entry <= 0 or qty <= 0:
        raise ValueError("Price and quantity must be above zero")
    stop = stop_price or entry * (1 - config.DOWN_PCT)
    target = target_price or entry * (1 + config.UP_PCT)
    if not stop < entry < target:
        raise ValueError("Stop must be below the buy price and target above it")
    now = when(opened_ts, int(time.time()))
    rate = 1.0 if symbol.endswith("INR") else market.inr_rate(conn)       # kept for the tax report
    cur = conn.execute("INSERT INTO paper_positions(symbol,entry_price,qty,stop_price,target_price,opened_ts,peak,note,rate_open) "
                       "VALUES(?,?,?,?,?,?,?,?,?)", (symbol, entry, qty, stop, target, now, entry, note, rate))
    conn.execute("INSERT INTO paper_trades(position_id,ts,side,price,qty,fee,pnl) VALUES(?,?,?,?,?,?,?)",
                 (cur.lastrowid, now, "BUY", entry, qty, entry * qty * config.BUY_COST, 0.0))
    conn.commit()
    return cur.lastrowid


def delete_position(conn, pid):
    conn.execute("DELETE FROM paper_trades WHERE position_id=?", (int(pid),))
    conn.execute("DELETE FROM paper_positions WHERE id=?", (int(pid),))
    conn.commit()


def close_position(conn, pid, price, closed_ts=None):
    p = conn.execute("SELECT * FROM paper_positions WHERE id=? AND status='open'", (pid,)).fetchone()
    if not p:
        raise ValueError("No open position with that id")
    pnl, pct = net_pnl(p["entry_price"], price, p["qty"])
    now = when(closed_ts, int(time.time()))
    if now < p["opened_ts"]:
        raise ValueError("The sell date cannot be before the buy date")
    rate = 1.0 if p["symbol"].endswith("INR") else market.inr_rate(conn)
    conn.execute("UPDATE paper_positions SET status='closed', closed_ts=?, exit_price=?, rate_close=? WHERE id=?", (now, price, rate, pid))
    conn.execute("INSERT INTO paper_trades(position_id,ts,side,price,qty,fee,pnl) VALUES(?,?,?,?,?,?,?)",
                 (pid, now, "SELL", price, p["qty"], price * p["qty"] * config.SELL_COST, pnl))
    conn.commit()
    return pnl, pct


def level_for(p, price, peak):
    entry, stop, target = p["entry_price"], p["stop_price"], p["target_price"]
    if price <= stop:
        return "STOP"
    if price <= entry - 0.8 * (entry - stop):
        return "DANGER"
    if price >= target:
        return "TARGET"
    if price <= entry * 0.99:
        return "WARN"
    if peak >= entry * 1.025 and price <= peak * 0.99:
        return "LOCK"
    return None


MESSAGES = {
    "STOP": ("critical", "STOP HIT - exit now"),
    "DANGER": ("high", "Danger: very close to your stop-loss"),
    "WARN": ("medium", "Weakening: down about 1%, consider exiting"),
    "LOCK": ("medium", "In profit but falling from the peak: consider locking the gain"),
    "TARGET": ("info", "Target reached"),
}


def guard_check(conn, prices):
    """Looks at every open position. Creates an alert whenever the warning level changes. Returns number of alerts."""
    made = 0
    for p in conn.execute("SELECT * FROM paper_positions WHERE status='open'").fetchall():
        price = prices.get(p["symbol"])
        if not price:
            continue
        peak = max(p["peak"] or p["entry_price"], price)
        lvl = level_for(p, price, peak)
        conn.execute("UPDATE paper_positions SET peak=?, level=? WHERE id=?", (peak, lvl, p["id"]))
        if lvl and lvl != p["level"]:
            pnl, pct = net_pnl(p["entry_price"], price, p["qty"])
            level, title = MESSAGES[lvl]
            msg = (f"{p['symbol']} is {price:g} (bought at {p['entry_price']:g}). "
                   f"If sold now: {pnl:+.2f} ({pct:+.2f}%) after fees, GST and TDS.")
            if db.add_alert(conn, level, "guard", p["symbol"], f"{p['symbol']}: {title}", msg,
                            ref=f"guard:{p['id']}:{lvl}:{int(time.time())}"):
                made += 1
    conn.commit()
    return made


def positions_view(conn):
    out = []
    for p in conn.execute("SELECT * FROM paper_positions ORDER BY status DESC, id DESC LIMIT 200").fetchall():
        d = dict(p)
        px = conn.execute("SELECT price FROM market_latest WHERE symbol=?", (p["symbol"],)).fetchone()
        now = d["exit_price"] if d["status"] == "closed" else (px["price"] if px else d["entry_price"])
        d["price"] = now
        d["pnl"], d["pnl_pct"] = net_pnl(d["entry_price"], now, d["qty"])
        out.append(d)
    return out
