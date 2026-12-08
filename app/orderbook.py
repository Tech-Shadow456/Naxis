"""Order book analysis: who is stronger, buyers or sellers, where the big walls are, and what it costs to trade.

A "book" is {"bids": [[price, qty], ...] best (highest) price first, "asks": [[price, qty], ...] best (lowest) price first}.
Buyers = bids (people waiting to buy). Sellers = asks (people waiting to sell). Quantity is in coins.
"""


def normalize(raw_bids, raw_asks, depth=25):
    """Accepts lists of [price, qty] or {price: qty} dicts from any exchange and returns a clean, sorted book."""
    def side(x, desc):
        items = x.items() if isinstance(x, dict) else x
        lv = [(float(i[0]), float(i[1])) for i in items] if not isinstance(x, dict) else [(float(p), float(q)) for p, q in items]
        lv = [(p, q) for p, q in lv if p > 0 and q > 0]
        lv.sort(key=lambda t: t[0], reverse=desc)
        return [[p, q] for p, q in lv[:depth]]
    return {"bids": side(raw_bids, True), "asks": side(raw_asks, False)}


def top_ratio(book, depth=10):
    """Share of buy quantity among the top `depth` buy and sell orders (0.5 = balanced). Same meaning as the old order book ratio."""
    b = sum(q for _, q in book["bids"][:depth])
    a = sum(q for _, q in book["asks"][:depth])
    return b / (a + b) if a + b > 0 else 0.5


def _within(levels, mid, pct, bid_side):
    lim = mid * (1 - pct / 100.0) if bid_side else mid * (1 + pct / 100.0)
    return sum(p * q for p, q in levels if (p >= lim if bid_side else p <= lim))


def _slippage(levels, amount, ref, buying):
    """Percent worse than the best price if you trade `amount` (in the quote currency) right now. None if the book is too thin."""
    left, cost, base = amount, 0.0, 0.0
    for p, q in levels:
        take = min(left, p * q)
        cost += take
        base += take / p
        left -= take
        if left <= 1e-9:
            break
    if left > 1e-6 or base <= 0:
        return None
    avg = cost / base
    return (avg - ref) / ref * 100 if buying else (ref - avg) / ref * 100


def _wall(levels):
    """The biggest order on one side, if it is much bigger than the typical order there."""
    if len(levels) < 5:
        return None
    vals = sorted(p * q for p, q in levels)
    med, total = vals[len(vals) // 2], sum(vals)
    p, q = max(levels, key=lambda t: t[0] * t[1])
    val = p * q
    if med > 0 and val >= 3 * med and val >= 0.15 * total:
        return {"price": p, "qty": q, "value": val, "x_typical": val / med}
    return None


def analyze(book, quote_per_usd=1.0):
    """Full read of the order book. quote_per_usd converts dollar sizes to the coin's quote currency (INR pairs)."""
    bids, asks = book.get("bids") or [], book.get("asks") or []
    if not bids or not asks:
        return {"ok": False, "note": "The order book is empty on one side."}
    bb, ba = bids[0][0], asks[0][0]
    mid = (bb + ba) / 2.0
    spread = (ba - bb) / mid * 100.0
    bq, aq = bids[0][1], asks[0][1]
    micro = (ba * bq + bb * aq) / (bq + aq)              # price weighted toward the thinner side: leans toward where price is likely to go
    micro_tilt = (micro - mid) / mid * 100.0
    bands = []
    for pct in (0.5, 1.0, 2.0):
        b, a = _within(bids, mid, pct, True), _within(asks, mid, pct, False)
        bands.append({"pct": pct, "buy": b, "sell": a, "imbalance": (b - a) / (b + a) if b + a > 0 else 0.0})
    ratio10 = top_ratio(book, 10)
    near = bands[1]["imbalance"]
    scale = spread / 2.0 if spread > 0 else 0.05
    tilt = max(-1.0, min(1.0, micro_tilt / scale)) if scale > 0 else 0.0
    pressure = max(-1.0, min(1.0, 0.5 * near + 0.3 * (2 * ratio10 - 1) + 0.2 * tilt))
    if pressure >= 0.25:
        verdict = "Buyers clearly stronger"
    elif pressure >= 0.08:
        verdict = "Buyers slightly stronger"
    elif pressure <= -0.25:
        verdict = "Sellers clearly stronger"
    elif pressure <= -0.08:
        verdict = "Sellers slightly stronger"
    else:
        verdict = "Balanced"
    walls = {"bid": _wall(bids), "ask": _wall(asks)}
    for side, w in walls.items():
        if w:
            w["distance_pct"] = abs(w["price"] - mid) / mid * 100.0
    near_usd = (bands[1]["buy"] + bands[1]["sell"]) / quote_per_usd
    liquidity = "very thin" if near_usd < 2000 else "thin" if near_usd < 20000 else "okay" if near_usd < 200000 else "deep"
    slip = {}
    for usd in (100, 1000, 5000):
        amt = usd * quote_per_usd
        slip[str(usd)] = {"buy": _slippage(asks, amt, ba, True), "sell": _slippage(bids, amt, bb, False)}
    notes = [f"{verdict}: within 1% of the price there are {bands[1]['buy']:,.0f} waiting to buy and {bands[1]['sell']:,.0f} waiting to sell."]
    if spread > 1.5:
        notes.append(f"The buy/sell gap is {spread:.2f}%: you lose that much just by buying and selling straight away.")
    if walls["ask"] and walls["ask"]["distance_pct"] <= 2:
        notes.append(f"A big sell wall sits {walls['ask']['distance_pct']:.1f}% above the price: price may struggle to rise past it.")
    if walls["bid"] and walls["bid"]["distance_pct"] <= 2:
        notes.append(f"A big buy wall sits {walls['bid']['distance_pct']:.1f}% below the price: it may act as support (walls can also be pulled away).")
    if liquidity in ("very thin", "thin"):
        notes.append(f"The book is {liquidity}: a few orders can move the price a lot, so fake pumps and sharp drops are more likely.")
    s1 = slip["1000"]["buy"]
    if s1 is None:
        notes.append("A $1,000 buy would eat the whole visible book.")
    elif s1 > 0.5:
        notes.append(f"Buying $1,000 now would cost {s1:.2f}% above the best price.")

    def rows(levels):
        out, cum_q, cum_v = [], 0.0, 0.0
        for p, q in levels:
            cum_q += q
            cum_v += p * q
            out.append({"price": p, "qty": q, "value": p * q, "cum_qty": cum_q, "cum_value": cum_v})
        return out
    return {"ok": True, "best_bid": bb, "best_ask": ba, "mid": mid, "spread_pct": spread, "micro": micro, "micro_tilt_pct": micro_tilt,
            "bands": bands, "ratio10": ratio10, "pressure": pressure, "buy_share": 50 + 50 * pressure, "verdict": verdict,
            "walls": walls, "liquidity": liquidity, "slippage": slip, "notes": notes,
            "bids": rows(bids), "asks": rows(asks),
            "total_buy": sum(p * q for p, q in bids), "total_sell": sum(p * q for p, q in asks)}
