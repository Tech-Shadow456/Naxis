"""Backtester: replays a rule over the 5-minute candles NAXIS has saved and judges every signal the same way as live alerts:
did the price reach +4% before -2% within 60 minutes? Fees, GST and TDS are counted. One trade per coin at a time, entry at the next candle's open.
Past results do not promise future results, and a rule tuned on the same data it is tested on will look better than it is."""
from . import config, indicators as ind, zones

UP, DOWN, HORIZON = config.UP_PCT, config.DOWN_PCT, config.HORIZON_SEC // 300


def _signals(strategy, rows, p):
    n = len(rows)
    closes = [r[4] for r in rows]
    out = []
    if strategy == "momentum":
        w = max(1, int(p.get("window", 5)) // 5)
        gain = float(p.get("gain", 2.0))
        for i in range(w, n - 1):
            if closes[i - w] > 0 and (closes[i] / closes[i - w] - 1) * 100 >= gain:
                out.append(i)
    elif strategy == "oversold":
        r = ind.rsi
        for i in range(30, n - 1):
            a, b = r(closes[:i], 14), r(closes[:i + 1], 14)
            if a is not None and b is not None and a < 30 <= b:
                out.append(i)
    elif strategy == "sweep":
        zs = []
        for i in range(60, n - 1):
            if i % 12 == 0 or not zs:
                zs = zones.build_zones(rows[max(0, i - 300):i + 1])
            sw = zones.detect_sweeps(rows[max(0, i - 40):i + 1], zs, lookback=1, now=rows[i][0] + 400)
            if any(s["side"] == "bull" and s["ts"] == rows[i][0] for s in sw):
                out.append(i)
    else:
        raise ValueError("Unknown strategy")
    return out


def _judge(rows, i):
    entry = rows[i + 1][1]
    if entry <= 0:
        return None
    up, dn = entry * (1 + UP), entry * (1 - DOWN)
    last = min(len(rows) - 1, i + 1 + HORIZON)
    for j in range(i + 1, last + 1):
        hit_dn, hit_up = rows[j][3] <= dn, rows[j][2] >= up
        if hit_dn:                       # if both happen in one candle we assume the stop came first (the safe assumption)
            return "DOWN", config.LOSS_NET, j
        if hit_up:
            return "UP", config.WIN_NET, j
    if last - (i + 1) < HORIZON:         # not enough later candles to judge
        return None
    exit_p = rows[last][4]
    return "EXPIRED", exit_p * (1 - config.SELL_COST) / (entry * (1 + config.BUY_COST)) - 1, last


def run(conn, strategy, params, coins=30, max_candles=1500):
    syms = [r[0] for r in conn.execute("SELECT symbol FROM candles WHERE interval='5m' GROUP BY symbol HAVING COUNT(*)>=200 ORDER BY COUNT(*) DESC LIMIT ?", (int(coins),))]
    trades, per = [], {}
    for s in syms:
        rows = [tuple(r) for r in conn.execute("SELECT ts,open,high,low,close,volume FROM candles WHERE symbol=? AND interval='5m' ORDER BY ts DESC LIMIT ?", (s, max_candles)).fetchall()[::-1]]
        busy = -1
        for i in _signals(strategy, rows, params):
            if i <= busy:
                continue
            r = _judge(rows, i)
            if not r:
                continue
            outcome, net, j = r
            busy = j
            trades.append({"symbol": s, "ts": rows[i + 1][0], "outcome": outcome, "net": net})
            per.setdefault(s, []).append(net)
    trades.sort(key=lambda t: t["ts"])
    n = len(trades)
    wins = sum(t["outcome"] == "UP" for t in trades)
    nets = [t["net"] for t in trades]
    gp, gl = sum(x for x in nets if x > 0), -sum(x for x in nets if x < 0)
    streak = cur = 0
    for x in nets:
        cur = cur + 1 if x < 0 else 0
        streak = max(streak, cur)
    eq, c = [], 0.0
    for t in trades:
        c += t["net"] * 100
        eq.append([t["ts"], c])
    coins_rank = sorted(({"symbol": k, "n": len(v), "avg": sum(v) / len(v) * 100} for k, v in per.items()), key=lambda x: -x["avg"])
    warn = []
    if n < 30:
        warn.append("Fewer than 30 trades: too few to trust. Test more coins or load more history (Learning, Download history).")
    if n and sum(nets) / n < 0:
        warn.append("This rule lost money on average after fees in this history.")
    warn.append("Past results never promise future results. A rule picked because it looked best here will usually do worse live.")
    return {"strategy": strategy, "params": params, "coins": len(syms), "trades": n, "up": wins, "down": sum(t["outcome"] == "DOWN" for t in trades), "expired": sum(t["outcome"] == "EXPIRED" for t in trades),
            "win_rate": wins / n if n else None, "avg_net_pct": sum(nets) / n * 100 if n else None, "profit_factor": gp / gl if gl else None, "max_losing_streak": streak,
            "curve": eq[-300:], "best": coins_rank[:3], "worst": coins_rank[-3:][::-1] if len(coins_rank) > 3 else [], "warnings": warn}
