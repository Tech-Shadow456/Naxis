"""Setup assessment: puts everything NAXIS knows about one coin into a checklist, a 0-100 score and a Go / Caution / Avoid light,
plus a plan (entry, stop, two targets) with the fees counted. It is a checklist of conditions, not a prediction, and every result is only as good as
the data behind it. Rules of thumb that you can judge for yourself in the Backtest page."""
import time

from . import config, context, indicators as ind, risk, tradebook, walls, zones

CHECKS_MAX = 100


def _ema(vals, n):
    return ind.ema_series(vals, n) if hasattr(ind, "ema_series") else vals


def hourly(rows):
    out = {}
    for ts, o, h, l, c, v in rows:
        b = ts // 3600 * 3600
        out[b] = c
    return [out[k] for k in sorted(out)]


def assess(conn, symbol, det=None, now=None, mood=None, guard=None):
    now = int(now or time.time())
    m = conn.execute("SELECT * FROM market_latest WHERE symbol=?", (symbol,)).fetchone()
    if not m or not m["price"]:
        return {"ok": False, "symbol": symbol, "note": "No live price for this coin yet."}
    price = m["price"]
    rows = [tuple(r) for r in conn.execute("SELECT ts,open,high,low,close,volume FROM candles WHERE symbol=? AND interval='5m' ORDER BY ts DESC LIMIT 400", (symbol,)).fetchall()[::-1]]
    sc = conn.execute("SELECT * FROM scores WHERE symbol=?", (symbol,)).fetchone()
    mood = mood or context.mood(conn, now)
    guard = guard or risk.status(conn, now)
    checks, pts = [], 0.0

    def add(key, label, got, mx, state, text):
        nonlocal pts
        pts += got
        checks.append({"key": key, "label": label, "points": round(got, 1), "max": mx, "state": state, "text": text})
    bid, ask = m["bid"] or 0, m["ask"] or 0
    spread = (ask - bid) / ask * 100 if bid > 0 and ask > 0 else None
    a = zones.analyze(rows, now) if len(rows) >= 40 else {"zones": [], "sweeps": [], "atr": 0.0}
    atr_abs = a["atr"] or price * 0.004
    # 1 trend
    tr = sc["trend"] if sc else None
    add("trend", "Trend (5 min)", 12 if tr == "UP" else 6 if tr in (None, "FLAT", "SIDEWAYS") else 0, 12, "ok" if tr == "UP" else "bad" if tr == "DOWN" else "warn", f"5-minute trend is {tr or 'unknown'}.")
    # 2 higher time frame
    hc = hourly(rows) if rows else []
    if len(hc) >= 10:
        e9 = _ema(hc, 9)[-1]
        e21 = _ema(hc, 21)[-1] if len(hc) >= 21 else None
        up = hc[-1] > e9 and (e21 is None or e9 >= e21 * 0.998)
        add("htf", "1-hour trend", 10 if up else 0, 10, "ok" if up else "bad", "Price is above its 1-hour average." if up else "Price is below its 1-hour average: the bigger trend is against a long.")
    else:
        add("htf", "1-hour trend", 5, 10, "warn", "Not enough history for the 1-hour view yet.")
    # 3 momentum
    g = det.gains(symbol, now) if det else None
    g5, g15 = (g or {}).get("g5"), (g or {}).get("g15")
    if g15 is not None and g15 >= 8:
        add("momentum", "Momentum", 2, 8, "warn", f"Already up {g15:.1f}% in 15 minutes: chasing a spike is risky.")
    elif g5 is not None and 0.3 <= g5 <= 4:
        add("momentum", "Momentum", 8, 8, "ok", f"Rising {g5:+.1f}% in 5 minutes at a healthy pace.")
    elif g5 is not None and g5 < 0:
        add("momentum", "Momentum", 0, 8, "bad", f"Falling {g5:.1f}% in 5 minutes.")
    else:
        add("momentum", "Momentum", 4, 8, "warn", "No clear short-term push yet.")
    # 4 order book
    ob = sc["ob_ratio"] if sc and sc["ob_ratio"] is not None else None
    fake = walls.fake_wall_count(conn, symbol, 3, now)
    if ob is None:
        add("book", "Order book", 5, 10, "warn", "No order book reading yet.")
    else:
        got = 10 if ob > 0.55 else 0 if ob < 0.45 else 5
        got = max(0, got - (4 if fake >= 2 else 0))
        add("book", "Order book", got, 10, "ok" if got >= 8 else "bad" if got <= 2 else "warn", f"Buyers are {ob * 100:.0f}% of the waiting orders." + (f" {fake} fake-looking walls were pulled in 3 hours: trust the book less." if fake >= 2 else ""))
    # 5 trade flow
    d = tradebook.delta(conn, symbol, 5, now)
    if d["trades"] < 5:
        add("flow", "Real buying vs selling", 6, 12, "warn", "No trade data for this coin yet. NAXIS starts watching it when you open it.")
    else:
        r = d["ratio"]
        add("flow", "Real buying vs selling", 12 if r > 0.15 else 0 if r < -0.15 else 6, 12, "ok" if r > 0.15 else "bad" if r < -0.15 else "warn",
            f"Last 5 minutes: buyers started {d['buy']:,.0f} and sellers {d['sell']:,.0f} ({r * 100:+.0f}% net).")
    # 6 volume
    vr = sc["vol_ratio"] if sc and sc["vol_ratio"] is not None else None
    add("volume", "Volume", 8 if (vr or 0) >= 1.5 else 2 if vr is not None and vr < 0.7 else 5, 8, "ok" if (vr or 0) >= 1.5 else "warn", f"Volume is {vr:.1f}x its recent average." if vr is not None else "No volume reading yet.")
    # 7 liquidity zones
    sw = [s for s in a["sweeps"] if s["side"] == "bull" and now - s["ts"] <= 6 * 300]
    res = [z for z in a["zones"] if z["side"] == "resistance" and z["dist_pct"] <= 1.0]
    sup = [z for z in a["zones"] if z["side"] == "support"]
    if sw:
        s0 = sw[0]
        add("zones", "Liquidity zones", 12, 12, "ok", f"Lows at {s0['level']:.6g} ({s0['label']}) were swept and reclaimed{' on a volume spike' if s0['volume_spike'] else ''}.")
    elif res:
        add("zones", "Liquidity zones", 2, 12, "warn", f"A {res[0]['label']} sits only {res[0]['dist_pct']:.1f}% above the price and may stop the move.")
    else:
        add("zones", "Liquidity zones", 8, 12, "ok", "No resistance right above the price.")
    # 8 spread
    if spread is None:
        add("spread", "Spread", 4, 8, "warn", "No buy/sell quotes.")
    else:
        add("spread", "Spread", 8 if spread <= 0.3 else 5 if spread <= 1.0 else 0, 8, "ok" if spread <= 0.3 else "warn" if spread <= 1.0 else "bad", f"Buy/sell gap is {spread:.2f}%.")
    # 9 market mood
    rg = mood["regime"]
    add("mood", "Market mood", {"risk-on": 6, "risk-off": 0}.get(rg, 4), 6, "ok" if rg == "risk-on" else "bad" if rg == "risk-off" else "warn", mood["text"])
    # 10 RSI
    rsi = sc["rsi"] if sc and sc["rsi"] is not None else None
    add("rsi", "RSI", 6 if rsi is not None and 40 <= rsi <= 65 else 4 if rsi is not None and rsi < 30 else 1 if rsi is not None and rsi > 75 else 3, 6, "warn" if rsi is None or rsi > 75 else "ok", f"RSI is {rsi:.0f}." if rsi is not None else "No RSI yet.")
    # plan
    entry = ask or price
    stop_candidates = []
    if sw:
        stop_candidates.append(sw[0]["extreme"] - 0.2 * atr_abs)
    below = [z["price"] for z in sup if -3.0 <= z["dist_pct"] <= -0.4]
    if below:
        stop_candidates.append(max(below) - 0.2 * atr_abs)
    stop = max(stop_candidates) if stop_candidates else entry - 1.5 * atr_abs
    stop = min(stop, entry - max(atr_abs, entry * 0.008))             # never inside the normal noise, never closer than 0.8%
    stop = max(stop, entry * 0.94)
    risk_abs = entry - stop
    buy, sell = config.BUY_COST, config.SELL_COST
    net = lambda p: p * (1 - sell) / (entry * (1 + buy)) - 1
    loss_net = net(stop)
    price_for = lambda k: entry * (1 + buy) * (1 + k * abs(loss_net)) / (1 - sell)      # a target that pays k times the loss AFTER fees
    t1, t2 = price_for(1.5), price_for(3.0)
    g1_net, g2_net = net(t1), net(t2)
    rr = g1_net / abs(loss_net) if loss_net else 0
    reach = (t1 - entry) / atr_abs if atr_abs else 99
    add("plan", "Plan after fees", 8 if reach <= 5 else 4 if reach <= 8 else 0, 8, "ok" if reach <= 5 else "warn" if reach <= 8 else "bad",
        f"Stop {risk_abs / entry * 100:.2f}% away. First target {g1_net * 100:+.2f}% after fees against {loss_net * 100:.2f}% at the stop (reward:risk {rr:.1f}). "
        + (f"The target is about {reach:.1f} normal 5-minute candles away." if reach <= 5 else f"The target is {reach:.1f} normal 5-minute candles away: hard to reach within an hour."))
    score = round(pts / CHECKS_MAX * 100)
    bad_keys = [c["key"] for c in checks if c["state"] == "bad"]
    block = list(guard["reasons"]) if guard["blocked"] else []
    if spread is not None and spread > 1.5:
        block.append("The buy/sell gap is wider than 1.5%: fees and slippage eat the trade.")
    light = "go" if score >= 72 and not bad_keys else "caution" if score >= 50 else "avoid"
    if rg == "risk-off" and light == "go":
        light = "caution"
    if block:
        light = "avoid"
    text = {"go": "Conditions line up. Still your decision.", "caution": "Mixed: some checks are against you. Smaller size or wait.", "avoid": "Too many things against this trade right now."}[light]
    return {"ok": True, "symbol": symbol, "price": price, "score": score, "light": light, "light_text": text, "block": block, "checks": checks, "mood": mood,
            "plan": {"entry": entry, "stop": stop, "t1": t1, "t2": t2, "risk_pct": risk_abs / entry * 100, "net_stop": loss_net * 100, "net_t1": g1_net * 100, "net_t2": g2_net * 100, "rr": rr},
            "zones": a["zones"][:8], "sweeps": a["sweeps"][:3], "atr_pct": atr_abs / price * 100, "spread": spread}


def board(conn, det=None, n=30, now=None, full=False):
    now = int(now or time.time())
    mood, guard = context.mood(conn, now), risk.status(conn, now)
    out, fulls = [], []
    for r in conn.execute("SELECT symbol FROM market_latest WHERE symbol LIKE '%USDT' AND price>0 ORDER BY volume_quote DESC LIMIT ?", (n,)).fetchall():
        a = assess(conn, r[0], det, now, mood, guard)
        if a.get("ok"):
            fulls.append(a)
            out.append({"symbol": a["symbol"], "price": a["price"], "score": a["score"], "light": a["light"], "why": next((c["text"] for c in sorted(a["checks"], key=lambda c: -c["points"]) if c["state"] == "ok"), ""),
                        "risk": next((c["text"] for c in a["checks"] if c["state"] == "bad"), ""), "plan": a["plan"]})
    return fulls if full else sorted(out, key=lambda x: -x["score"])
