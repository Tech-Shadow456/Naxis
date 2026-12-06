"""Checks past predictions against what the market really did, and measures accuracy honestly."""
import time

from . import config


def resolve_predictions(conn, now=None):
    """Marks each open prediction UP / DOWN / EXPIRED (or NO_DATA if candles are missing). Returns how many were resolved."""
    now = int(now or time.time())
    done = 0
    for p in conn.execute("SELECT id,symbol,candle_ts,entry_price FROM predictions WHERE status='open' AND candle_ts<=?",
                          (now - config.CANDLE_SEC,)).fetchall():
        end = p["candle_ts"] + config.HORIZON_SEC
        cs = conn.execute("SELECT ts,high,low FROM candles WHERE symbol=? AND interval='5m' AND ts>? AND ts<=? ORDER BY ts",
                          (p["symbol"], p["candle_ts"], end)).fetchall()
        entry = p["entry_price"]
        outcome = None
        for c in cs:
            if c["low"] <= entry * (1 - config.DOWN_PCT):
                outcome = "DOWN"
                break
            if c["high"] >= entry * (1 + config.UP_PCT):
                outcome = "UP"
                break
        if outcome is None:
            if len(cs) >= config.HORIZON_CANDLES:
                outcome = "EXPIRED"
            elif now > end + 900:
                outcome = "NO_DATA"
        if outcome:
            conn.execute("INSERT OR REPLACE INTO prediction_outcomes(prediction_id,resolved_ts,outcome) VALUES(?,?,?)",
                         (p["id"], now, outcome))
            conn.execute("UPDATE predictions SET status='resolved' WHERE id=?", (p["id"],))
            done += 1
    conn.commit()
    return done


def accuracy_report(conn, source="model", model_id=None):
    q = ("SELECT p.p_up,p.p_down,p.p_expired,p.label,o.outcome FROM predictions p JOIN prediction_outcomes o "
         "ON o.prediction_id=p.id WHERE p.source=? AND o.outcome!='NO_DATA'")
    args = [source]
    if model_id is not None:
        q += " AND p.model_id=?"
        args.append(model_id)
    rows = conn.execute(q, args).fetchall()
    n = len(rows)
    rep = {"source": source, "n": n, "pending": conn.execute("SELECT COUNT(*) FROM predictions WHERE status='open' AND source=?",
                                                              (source,)).fetchone()[0]}
    if n == 0:
        rep.update({"accuracy": None, "up_signals": 0, "up_precision": None, "ev_net": None, "calibration": []})
        return rep
    rep["accuracy"] = sum(r["label"] == r["outcome"] for r in rows) / n
    ups = [r for r in rows if r["p_up"] >= 0.30]
    rep["up_signals"] = len(ups)
    rep["up_precision"] = sum(r["outcome"] == "UP" for r in ups) / len(ups) if ups else None
    net = {"UP": config.WIN_NET, "DOWN": config.LOSS_NET, "EXPIRED": config.EXPIRED_NET}
    rep["ev_net"] = sum(net[r["outcome"]] for r in ups) / len(ups) if ups else None
    cal = []
    for lo, hi in ((0, .05), (.05, .1), (.1, .2), (.2, .3), (.3, .5), (.5, 1.01)):
        sel = [r for r in rows if lo <= r["p_up"] < hi]
        if sel:
            cal.append({"range": f"{int(lo * 100)}-{min(int(hi * 100), 100)}%", "n": len(sel),
                        "predicted": sum(r["p_up"] for r in sel) / len(sel),
                        "actual": sum(r["outcome"] == "UP" for r in sel) / len(sel)})
    rep["calibration"] = cal
    return rep
