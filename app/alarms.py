"""Price alarms: you pick a price for a coin; NAXIS alerts you when the price reaches or crosses it, rising or falling.
'above' = alert when the price rises to it. 'below' = alert when the price falls to it. 'auto' picks by where the price is now.
Checked on every price update (about every 15 seconds) while NAXIS runs. Prices are stored in the coin's own quote (USDT or INR)."""
import time

from . import currency, db

MAX_PER_COIN, MAX_TOTAL = 20, 200


def add(conn, symbol, price, direction="auto", note="", kind="level", param=None):
    symbol = symbol.upper().strip()
    price = float(price or 0)
    if price <= 0 and kind in ("level", "hold"):
        raise ValueError("The alarm price must be above zero.")
    row = conn.execute("SELECT price FROM market_latest WHERE symbol=?", (symbol,)).fetchone()
    if not row or not row["price"]:
        raise ValueError("No live price for this coin yet, so an alarm cannot be set.")
    cur = row["price"]
    if kind not in ("level", "hold", "move", "trail"):
        raise ValueError("Unknown alarm type")
    if kind in ("move", "trail"):                                  # needs only a percentage, measured from the price now
        pc = float(param or 0)
        if not 0.1 <= pc <= 90:
            raise ValueError("The percentage must be between 0.1 and 90")
        ref_price = cur * (1 + pc / 100) if kind == "move" else cur * (1 - pc / 100)
        cid = conn.execute("INSERT INTO price_alarms(symbol,price,direction,base_price,created_ts,note,kind,param,peak) VALUES(?,?,?,?,?,?,?,?,?)",
                           (symbol, ref_price, "either" if kind == "move" else "below", cur, int(time.time()), (note or "")[:80], kind, pc, cur)).lastrowid
        conn.commit()
        return {"id": cid, "direction": "either" if kind == "move" else "below", "price": ref_price, "current": cur, "kind": kind}
    if kind == "hold" and not 1 <= float(param or 0) <= 1440:
        raise ValueError("Hold time must be between 1 and 1440 minutes")
    if direction == "auto":
        if price == cur:
            raise ValueError("That is the current price. Pick a higher or lower price.")
        direction = "above" if price > cur else "below"
    elif direction == "above" and price <= cur:
        raise ValueError("For 'rises to', the price must be above the current price.")
    elif direction == "below" and price >= cur:
        raise ValueError("For 'falls to', the price must be below the current price.")
    elif direction not in ("above", "below"):
        raise ValueError("direction must be auto, above or below")
    if conn.execute("SELECT COUNT(*) FROM price_alarms WHERE status='active' AND symbol=?", (symbol,)).fetchone()[0] >= MAX_PER_COIN:
        raise ValueError(f"You already have {MAX_PER_COIN} active alarms on {symbol}.")
    if conn.execute("SELECT COUNT(*) FROM price_alarms WHERE status='active'").fetchone()[0] >= MAX_TOTAL:
        raise ValueError(f"You already have {MAX_TOTAL} active alarms.")
    cid = conn.execute("INSERT INTO price_alarms(symbol,price,direction,base_price,created_ts,note,kind,param) VALUES(?,?,?,?,?,?,?,?)",
                       (symbol, price, direction, cur, int(time.time()), (note or "")[:80], kind, float(param) if param else None)).lastrowid
    conn.commit()
    return {"id": cid, "direction": direction, "price": price, "current": cur, "kind": kind}


def remove(conn, alarm_id):
    """An active alarm is cancelled (and kept in the history); an alarm already in the history is deleted for good."""
    a = conn.execute("SELECT status FROM price_alarms WHERE id=?", (int(alarm_id),)).fetchone()
    if a and a["status"] == "active":
        conn.execute("UPDATE price_alarms SET status='cancelled', triggered_ts=? WHERE id=?", (int(time.time()), int(alarm_id)))
    else:
        conn.execute("DELETE FROM price_alarms WHERE id=?", (int(alarm_id),))
    conn.commit()


def clear_history(conn):
    conn.execute("DELETE FROM price_alarms WHERE status!='active'")
    conn.commit()


def _fire(conn, a, p, now, title, detail):
    conn.execute("UPDATE price_alarms SET status='triggered', triggered_ts=?, triggered_price=? WHERE id=?", (now, p, a["id"]))
    db.add_alert(conn, "high", "alarm", a["symbol"], title, detail + (f" Note: {a['note']}." if a["note"] else ""), ref=f"alarm:{a['id']}")


def check(conn, prices, now=None):
    """prices: {symbol: latest price}. Returns the alarms that fired. Types: level (reach a price), hold (stay beyond a price for N minutes),
    move (moves X% either way from the price when set), trail (falls X% from its highest price since the alarm was set)."""
    now = int(now or time.time())
    fired = []
    pt = lambda a, v: currency.price_text(conn, a["symbol"], v)
    for a in conn.execute("SELECT * FROM price_alarms WHERE status='active'").fetchall():
        p = prices.get(a["symbol"])
        if not p:
            continue
        kind = a["kind"] or "level"
        if kind == "level":
            hit = p >= a["price"] if a["direction"] == "above" else p <= a["price"]
            if hit:
                word = "rose to" if a["direction"] == "above" else "fell to"
                _fire(conn, a, p, now, f"🔔 {a['symbol']} {word} {pt(a, a['price'])}", f"Your price alarm was hit. Price now {pt(a, p)} (alarm {pt(a, a['price'])}, set when the price was {pt(a, a['base_price'])}).")
                fired.append(a["id"])
        elif kind == "hold":
            beyond = p >= a["price"] if a["direction"] == "above" else p <= a["price"]
            if not beyond:
                if a["since_ts"]:
                    conn.execute("UPDATE price_alarms SET since_ts=NULL WHERE id=?", (a["id"],))
            elif not a["since_ts"]:
                conn.execute("UPDATE price_alarms SET since_ts=? WHERE id=?", (now, a["id"]))
            elif now - a["since_ts"] >= a["param"] * 60:
                word = "stayed above" if a["direction"] == "above" else "stayed below"
                _fire(conn, a, p, now, f"🔔 {a['symbol']} {word} {pt(a, a['price'])} for {a['param']:g} min", f"Price now {pt(a, p)}. A close beyond the level that holds is stronger than a quick spike.")
                fired.append(a["id"])
        elif kind == "move":
            ch = (p / a["base_price"] - 1) * 100
            if abs(ch) >= a["param"]:
                _fire(conn, a, p, now, f"🔔 {a['symbol']} moved {ch:+.1f}% since you set the alarm", f"Price now {pt(a, p)} (was {pt(a, a['base_price'])}).")
                fired.append(a["id"])
        elif kind == "trail":
            peak = max(a["peak"] or a["base_price"], p)
            if peak != a["peak"]:
                conn.execute("UPDATE price_alarms SET peak=?, price=? WHERE id=?", (peak, peak * (1 - a["param"] / 100), a["id"]))
            if p <= peak * (1 - a["param"] / 100):
                _fire(conn, a, p, now, f"🔔 {a['symbol']} fell {a['param']:g}% from its high {pt(a, peak)}", f"Price now {pt(a, p)}. Your trailing alarm is hit: a common point to protect profit.")
                fired.append(a["id"])
    conn.commit()
    return fired


def listing(conn, symbol=None):
    q, args = "SELECT * FROM price_alarms", ()
    if symbol:
        q, args = q + " WHERE symbol=?", (symbol.upper(),)
    rows = [dict(r) for r in conn.execute(q + " ORDER BY id DESC LIMIT 500", args)]
    past = sorted((r for r in rows if r["status"] != "active"), key=lambda r: r["triggered_ts"] or r["created_ts"], reverse=True)
    return {"active": [r for r in rows if r["status"] == "active"], "triggered": past[:30], "history": past[:200]}
