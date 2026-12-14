"""'Flow' prediction: the model's probability, adjusted by the live order book and by price momentum.

This is a hypothesis, not a fact: NAXIS saves it as its own prediction source ("flow") next to "model", and both are judged by the same
+4% before -2% test, so the Predictions page shows whether the order book and momentum really add anything.
The adjustment is small and bounded (it can move the UP chance by at most about +/-1.2 on the log-odds scale).
"""
import math


def _logit(p):
    p = min(max(p, 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def adjust(probs, an, mom=None, of=None):
    """probs = (p_up, p_down, p_expired). an = orderbook.analyze() result. mom = {"g5":..,"g10":..,"g15":..} in percent, or None.
    Returns (new_probs, notes)."""
    pu, pd, pe = probs
    shift, notes = 0.0, []
    imb = an.get("pressure", 0.0)
    fake = (of or {}).get("fake", 0)
    shift += 0.8 * imb * (0.5 if fake >= 2 else 1.0)                       # fake-looking walls: trust the book less
    if fake >= 2:
        notes.append(f"{fake} pulled walls recently: order book trusted less")
    if of and of.get("trades", 0) >= 5:
        r = max(-1.0, min(1.0, of["ratio"] / 0.4))
        shift += 0.6 * r
        if abs(r) >= 0.3:
            notes.append(f"real trades last 5 min lean to {'buyers' if r > 0 else 'sellers'} ({of['ratio'] * 100:+.0f}% net)")
    if abs(imb) >= 0.08:
        notes.append(f"order book leans {'to buyers' if imb > 0 else 'to sellers'} ({an['buy_share']:.0f}% buy pressure)")
    aw, bw = an["walls"].get("ask"), an["walls"].get("bid")
    if aw and aw["distance_pct"] <= 1.0:
        shift -= 0.25
        notes.append(f"big sell wall {aw['distance_pct']:.1f}% above the price")
    if bw and bw["distance_pct"] <= 1.0:
        shift += 0.15
        notes.append(f"big buy wall {bw['distance_pct']:.1f}% below the price")
    if an["spread_pct"] > 1.5:
        shift -= 0.3
        notes.append(f"wide spread {an['spread_pct']:.1f}% eats the profit")
    if an["liquidity"] in ("very thin", "thin"):
        shift -= 0.2
        notes.append(f"{an['liquidity']} order book")
    if mom:
        g5, g15 = mom.get("g5"), mom.get("g15")
        if g5 is not None and g5 >= 1.0:
            if imb > 0.1:
                shift += 0.3
                notes.append(f"rising {g5:+.1f}% in 5 min and buyers back it")
            elif imb < -0.1:
                shift -= 0.3
                notes.append(f"rising {g5:+.1f}% in 5 min but sellers are stacking up")
        if g15 is not None and g15 >= 8.0:
            shift -= 0.25
            notes.append(f"already up {g15:.1f}% in 15 min: chasing a spike")
    shift = max(-1.2, min(1.2, shift))
    new_u = 1.0 / (1.0 + math.exp(-(_logit(pu) + shift)))
    rest, old_rest = 1.0 - new_u, pd + pe
    if old_rest > 0:
        k = rest / old_rest
        new_d, new_e = pd * k, pe * k
    else:
        new_d = new_e = rest / 2.0
    return (new_u, new_d, new_e), notes
