"""Price alarms: you pick a price for a coin; NAXIS alerts you when the price reaches or crosses it, rising or falling.
'above' = alert when the price rises to it. 'below' = alert when the price falls to it. 'auto' picks by where the price is now.
Checked on every price update (about every 15 seconds) while NAXIS runs. Prices are stored in the coin's own quote (USDT or INR)."""
import time

from . import currency, db

MAX_PER_COIN, MAX_TOTAL = 20, 200


def add(conn, symbol, price, direction="auto", note=""):
    symbol = symbol.upper().strip()
    price = float(price)
    if price <= 0:
        raise ValueError("The alarm price must be above zero.")
    row = conn.execute("SELECT price FROM market_latest WHERE symbol=?", (symbol,)).fetchone()
    if not row or not row["price"]:
        raise ValueError("No live price for this coin yet, so an alarm cannot be set.")
    cur = row["price"]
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
    cid = conn.execute("INSERT INTO price_alarms(symbol,price,direction,base_price,created_ts,note) VALUES(?,?,?,?,?,?)",
                       (symbol, price, direction, cur, int(time.time()), (note or "")[:80])).lastrowid
    conn.commit()
    return {"id": cid, "direction": direction, "price": price, "current": cur}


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


def check(conn, prices, now=None):
    """prices: {symbol: latest price}. Returns the alarms that fired."""
    now = int(now or time.time())
    fired = []
    for a in conn.execute("SELECT * FROM price_alarms WHERE status='active'").fetchall():
        p = prices.get(a["symbol"])
        if not p:
            continue
        hit = p >= a["price"] if a["direction"] == "above" else p <= a["price"]
        if not hit:
            continue
        conn.execute("UPDATE price_alarms SET status='triggered', triggered_ts=?, triggered_price=? WHERE id=?", (now, p, a["id"]))
        word = "rose to" if a["direction"] == "above" else "fell to"
        db.add_alert(conn, "high", "alarm", a["symbol"], f"🔔 {a['symbol']} {word} {currency.price_text(conn, a['symbol'], a['price'])}",
                     f"Your price alarm was hit. Price now {currency.price_text(conn, a['symbol'], p)} "
                     f"(alarm {currency.price_text(conn, a['symbol'], a['price'])}, set when the price was {currency.price_text(conn, a['symbol'], a['base_price'])})."
                     + (f" Note: {a['note']}." if a["note"] else ""), ref=f"alarm:{a['id']}")
        fired.append(a["id"])
    if fired:
        conn.commit()
    return fired


def listing(conn, symbol=None):
    q, args = "SELECT * FROM price_alarms", ()
    if symbol:
        q, args = q + " WHERE symbol=?", (symbol.upper(),)
    rows = [dict(r) for r in conn.execute(q + " ORDER BY id DESC LIMIT 500", args)]
    past = sorted((r for r in rows if r["status"] != "active"), key=lambda r: r["triggered_ts"] or r["created_ts"], reverse=True)
    return {"active": [r for r in rows if r["status"] == "active"], "triggered": past[:30], "history": past[:200]}
