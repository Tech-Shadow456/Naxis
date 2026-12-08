"""Technical indicators. Every function only looks at data up to the index you give it (no look-ahead)."""
import math

from . import config

FEATURES = ["rsi", "sma_ratio", "ret_15m", "ret_60m", "vol_ratio", "volatility", "range_pos", "ret_5m"]


def sma(x, n):
    s = x[-n:]
    return sum(s) / len(s)


def rsi(c, n=14):
    if len(c) <= n:
        return 50.0
    g = sum(max(c[k] - c[k - 1], 0.0) for k in range(len(c) - n, len(c)))
    l = sum(max(c[k - 1] - c[k], 0.0) for k in range(len(c) - n, len(c)))
    return 100.0 if l == 0 else 100.0 - 100.0 / (1.0 + g / l)


def features_at(c, h, l, v, i):
    """8 numbers describing the market at candle i, using candles 0..i only. None if not enough history."""
    if i < 30 or i >= len(c):
        return None
    w = c[i - 20:i + 1]
    r = [w[k] / w[k - 1] - 1.0 for k in range(1, 21)]
    mu = sum(r) / 20.0
    vol = math.sqrt(sum((x - mu) ** 2 for x in r) / 20.0)
    gains = sum(max(c[k] - c[k - 1], 0.0) for k in range(i - 13, i + 1))
    loss = sum(max(c[k - 1] - c[k], 0.0) for k in range(i - 13, i + 1))
    rs = 100.0 if loss == 0 else 100.0 - 100.0 / (1.0 + gains / loss)
    s9 = sum(c[i - 8:i + 1]) / 9.0
    s21 = sum(c[i - 20:i + 1]) / 21.0
    vr = v[i] / (sum(v[i - 19:i + 1]) / 20.0 + 1e-12)
    hi = max(h[i - 19:i + 1])
    lo = min(l[i - 19:i + 1])
    rp = (c[i] - lo) / (hi - lo) if hi > lo else 0.5
    return [rs / 100.0, s9 / s21 - 1.0, c[i] / c[i - 3] - 1.0, c[i] / c[i - 12] - 1.0,
            min(vr, 10.0), vol, rp, c[i] / c[i - 1] - 1.0]


def label_at(c, h, l, i, horizon=None, up=None, down=None):
    """What happened after buying at close[i]? Looks only at FUTURE candles i+1..i+horizon.
    'DOWN' if -2% was touched first (if both in one candle we assume the worst), 'UP' if +4% first,
    else 'EXPIRED'. Returns None if the future is not fully known yet."""
    horizon = horizon or config.HORIZON_CANDLES
    up = config.UP_PCT if up is None else up
    down = config.DOWN_PCT if down is None else down
    if i + horizon >= len(h):
        return None
    p = c[i]
    for k in range(i + 1, i + horizon + 1):
        if l[k] <= p * (1 - down):
            return "DOWN"
        if h[k] >= p * (1 + up):
            return "UP"
    return "EXPIRED"


# ---- series versions for charts (each returns a list as long as the input, None where there is not enough data) ----
def ema_series(c, n):
    out, k, e = [None] * len(c), 2.0 / (n + 1), None
    for i, x in enumerate(c):
        if i == n - 1:
            e = sum(c[:n]) / n
        elif i >= n:
            e = x * k + e * (1 - k)
        if i >= n - 1:
            out[i] = e
    return out


def vwap_series(ts, h, l, c, v):
    """VWAP that restarts every UTC day. None where no volume has traded yet (coins without volume data)."""
    out, day, pv, vv = [], None, 0.0, 0.0
    for t, hi, lo, cl, vo in zip(ts, h, l, c, v):
        if t // 86400 != day:
            day, pv, vv = t // 86400, 0.0, 0.0
        pv += (hi + lo + cl) / 3.0 * vo
        vv += vo
        out.append(pv / vv if vv > 0 else None)
    return out


def atr_series(h, l, c, n=14):
    """Average True Range (Wilder). How much a candle normally moves, in price units."""
    tr = [h[0] - l[0]] + [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, len(c))]
    out = [None] * len(c)
    if len(c) < n:
        return out
    a = sum(tr[:n]) / n
    out[n - 1] = a
    for i in range(n, len(c)):
        a = (a * (n - 1) + tr[i]) / n
        out[i] = a
    return out


def macd_series(c, fast=12, slow=26, sig=9):
    ef, es = ema_series(c, fast), ema_series(c, slow)
    line = [None if a is None or b is None else a - b for a, b in zip(ef, es)]
    first = next((i for i, x in enumerate(line) if x is not None), None)
    signal, hist = [None] * len(c), [None] * len(c)
    if first is not None:
        part = ema_series(line[first:], sig)
        for j, x in enumerate(part):
            signal[first + j] = x
            if x is not None:
                hist[first + j] = line[first + j] - x
    return line, signal, hist


def boll_series(c, n=20, k=2.0):
    up, lo = [None] * len(c), [None] * len(c)
    for i in range(n - 1, len(c)):
        w = c[i - n + 1:i + 1]
        m = sum(w) / n
        sd = math.sqrt(sum((x - m) ** 2 for x in w) / n)
        up[i], lo[i] = m + k * sd, m - k * sd
    return up, lo
