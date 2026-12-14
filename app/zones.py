"""Liquidity zones and sweeps, built only from candles NAXIS already saves.

A liquidity zone is a price where many orders probably wait: stops sit just beyond recent highs and lows, beyond equal highs / lows
(price turned back twice at the same level) and around round numbers. A sweep is a candle that pokes through a zone (taking those orders)
and closes back on the other side: often a sign the move was a trap. Rule of thumb, not a guarantee.
Candles are rows (ts, open, high, low, close, volume), oldest first."""
import math


def atr(rows, n=14):
    if len(rows) < 2:
        return 0.0
    tr = [max(r[2] - r[3], abs(r[2] - rows[i][4]), abs(r[3] - rows[i][4])) for i, r in enumerate(rows[1:])]
    tr = tr[-n:]
    return sum(tr) / len(tr) if tr else 0.0


def swings(rows, n=3):
    """Indexes of swing highs and swing lows (a high higher than the n candles on each side, and the same for lows)."""
    hi, lo = [], []
    for i in range(n, len(rows) - n):
        h, l = rows[i][2], rows[i][3]
        if all(h >= rows[j][2] for j in range(i - n, i + n + 1)) and h > rows[i - 1][2]:
            hi.append(i)
        if all(l <= rows[j][3] for j in range(i - n, i + n + 1)) and l < rows[i - 1][3]:
            lo.append(i)
    return hi, lo


def round_step(price):
    mag = 10 ** math.floor(math.log10(price)) if price > 0 else 1
    return mag / 2


def build_zones(rows, max_pct=8.0):
    """Zones around the last price, nearest first. Each: {price, kind, label, side, strength, dist_pct}."""
    if len(rows) < 30:
        return []
    last = rows[-1][4]
    a = atr(rows) or last * 0.002
    zones = []

    def add(price, kind, label, strength=1, touches=1):
        d = (price - last) / last * 100
        if abs(d) <= max_pct:
            zones.append({"price": price, "kind": kind, "label": label, "side": "resistance" if price > last else "support", "strength": strength, "touches": touches, "dist_pct": d})
    day = rows[-288:]
    add(max(r[2] for r in day), "day_high", "24h high", 2)
    add(min(r[3] for r in day), "day_low", "24h low", 2)
    if len(rows) >= 400:
        prev = rows[-576:-288] if len(rows) >= 576 else rows[:-288]
        add(max(r[2] for r in prev), "prev_high", "prev 24h high", 2)
        add(min(r[3] for r in prev), "prev_low", "prev 24h low", 2)
    shi, slo = swings(rows[-300:], 3)
    seg = rows[-300:]
    tol = max(last * 0.0015, 0.25 * a)
    for kind, idxs, key in (("high", shi, 2), ("low", slo, 3)):
        pts = sorted((seg[i][key], i) for i in idxs)
        groups = []
        for p, i in pts:
            if groups and abs(p - groups[-1][-1][0]) <= tol:
                groups[-1].append((p, i))
            else:
                groups.append([(p, i)])
        for g in groups:
            price = sum(p for p, _ in g) / len(g)
            if len(g) >= 2:
                add(price, "equal_" + kind + "s", "equal " + kind + "s", 3 + len(g), len(g))
        for p, i in sorted(pts, key=lambda t: -t[1])[:3]:                     # the three most recent swings
            add(p, "swing_" + kind, "swing " + kind, 1)
    step = round_step(last)
    base = math.floor(last / step) * step
    for k in (-1, 0, 1, 2):
        add(base + k * step, "round", "round number", 1)
    merged = []
    for z in sorted(zones, key=lambda z: (-z["strength"], abs(z["dist_pct"]))):
        if all(abs(z["price"] - m["price"]) > tol for m in merged):
            merged.append(z)
    return sorted(merged, key=lambda z: abs(z["dist_pct"]))[:14]


def detect_sweeps(rows, zones, lookback=6, vol_mult=1.5, now=None, interval=300):
    """Recent completed candles that swept a zone and closed back. side 'bull' = lows swept then reclaimed (buyers stepped in)."""
    out = []
    if len(rows) < 25 or not zones:
        return out
    n = len(rows)
    closed = n if now is None or rows[-1][0] + interval <= now else n - 1
    for i in range(max(21, closed - lookback), closed):
        r, prev = rows[i], rows[i - 1]
        vavg = sum(x[5] for x in rows[i - 20:i]) / 20 or 1
        spike = r[5] > vol_mult * vavg
        for z in zones:
            p = z["price"]
            if r[3] < p * (1 - 0.0005) and r[4] > p and prev[4] > p:
                out.append({"ts": r[0], "side": "bull", "level": p, "kind": z["kind"], "label": z["label"], "extreme": r[3], "close": r[4], "volume_spike": spike})
            elif r[2] > p * (1 + 0.0005) and r[4] < p and prev[4] < p:
                out.append({"ts": r[0], "side": "bear", "level": p, "kind": z["kind"], "label": z["label"], "extreme": r[2], "close": r[4], "volume_spike": spike})
    seen, uniq = set(), []
    for s in sorted(out, key=lambda s: (-s["ts"], -(1 if s["volume_spike"] else 0))):
        k = (s["ts"], s["side"])
        if k not in seen:
            seen.add(k)
            uniq.append(s)
    return uniq


def analyze(rows, now=None):
    rows = [tuple(r) for r in rows]
    zones = build_zones(rows)
    return {"zones": zones, "sweeps": detect_sweeps(rows, zones, now=now), "atr": atr(rows), "last": rows[-1][4] if rows else None}
