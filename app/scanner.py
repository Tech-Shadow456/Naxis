"""Scans one coin: indicators, trend, score, prediction, plain-English reasons."""
import time

from . import config, db
from .indicators import features_at
from .market import load_arrays
from .predictor import predict


def trend_label(f):
    sma_ratio, ret60 = f[1], f[3]
    if sma_ratio > 0.002 and ret60 > 0.005:
        return "UP"
    if sma_ratio < -0.002 and ret60 < -0.005:
        return "DOWN"
    return "SIDEWAYS"


def score_of(f, ob_ratio):
    s = 0.0
    r = f[0] * 100
    s += 25 if 45 <= r <= 65 else (10 if r < 45 else 0)
    s += 25 if f[1] > 0 else 0
    s += 25 if f[4] > 2 else 0
    s += 25 * (ob_ratio if ob_ratio is not None else 0.5)
    return round(s, 1)


def reasons(f, ob_ratio=None, news=0.0):
    out = []
    r = f[0] * 100
    out.append(f"RSI {r:.0f} ({'overbought' if r > 70 else 'oversold' if r < 30 else 'neutral'})")
    out.append("price above its 21-candle average" if f[1] > 0 else "price below its 21-candle average")
    out.append(f"volume {f[4]:.1f}x its recent average")
    out.append(f"last hour move {f[3] * 100:+.2f}%")
    if ob_ratio is not None:
        out.append(f"buyers are {ob_ratio * 100:.0f}% of the order book")
    if abs(news) >= 0.15:
        out.append("recent news is " + ("positive" if news > 0 else "negative"))
    return out


def last_closed_index(ts, now=None):
    now = now or time.time()
    for i in range(len(ts) - 1, -1, -1):
        if ts[i] + config.CANDLE_SEC <= now:
            return i
    return None


def analyze_symbol(conn, symbol, ob_ratio=None, model=None, model_id=None, now=None, extra=None):
    """Computes and stores the latest scan row for a coin. Returns a dict or None if there is not enough history."""
    a = load_arrays(conn, symbol, limit=120)
    i = last_closed_index(a["ts"], now)
    if i is None or i < 30:
        return None
    if (now or time.time()) - a["ts"][i] > 900:   # candles older than 15 minutes: never score or predict from stale data
        return None
    f = features_at(a["c"], a["h"], a["l"], a["v"], i)
    if f is None:
        return None
    has_volume = any(a["v"][-21:])      # charts built from live prices have no volume: no probabilities for them
    probs = predict(model, f + list(extra or [])) if (model and has_volume) else None
    res = {"symbol": symbol, "candle_ts": a["ts"][i], "price": a["c"][i], "features": f, "trend": trend_label(f),
           "score": score_of(f, ob_ratio), "ob_ratio": ob_ratio, "probs": probs, "model_id": model_id}
    conn.execute(
        "INSERT INTO scores(symbol,ts,score,trend,rsi,ret_1h,vol_ratio,ob_ratio,p_up,p_down,p_expired,model_id) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET ts=excluded.ts, score=excluded.score, "
        "trend=excluded.trend, rsi=excluded.rsi, ret_1h=excluded.ret_1h, vol_ratio=excluded.vol_ratio, "
        "ob_ratio=excluded.ob_ratio, p_up=excluded.p_up, p_down=excluded.p_down, p_expired=excluded.p_expired, "
        "model_id=excluded.model_id",
        (symbol, int(time.time()), res["score"], res["trend"], f[0] * 100, f[3] * 100, f[4], ob_ratio,
         probs[0] if probs else None, probs[1] if probs else None, probs[2] if probs else None, model_id))
    conn.commit()
    return res


def record_prediction(conn, res, source, model_id, probs, reasons_list, now=None):
    label = ["UP", "DOWN", "EXPIRED"][max(range(3), key=lambda k: probs[k])]
    cur = conn.execute(
        "INSERT INTO predictions(ts,candle_ts,symbol,source,model_id,entry_price,p_up,p_down,p_expired,label,reasons) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (int(now or time.time()), res["candle_ts"], res["symbol"], source, model_id, res["price"],
         probs[0], probs[1], probs[2], label, " | ".join(reasons_list)))
    conn.commit()
    return cur.lastrowid
