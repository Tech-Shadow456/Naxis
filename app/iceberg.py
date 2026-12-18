"""Iceberg detection: a big hidden order that shows only a small part of itself and refills.
Sign of it: trades keep hitting the same price level for much more value than the level ever showed in the order book, and the level still holds.
- bid side: sellers keep hitting a bid that never looked big, and price does not break down  => a hidden BUYER is absorbing.
- ask side: buyers keep hitting an ask that never looked big, and price does not break up    => a hidden SELLER is absorbing.
This is inference from public data polled every few seconds, not something the exchange tells us. Treat it as a clue."""
from collections import deque

WINDOW = 900          # look at the last 15 minutes
MIN_HITS = 5          # trades that hit the level
MIN_USD = 3000.0      # value traded at the level
MIN_RATIO = 4.0       # traded value must be this many times the biggest size the level ever showed
EXPIRE = 600          # forget an iceberg that has not been hit for 10 minutes


def tick_of(levels):
    ps = sorted({p for p, _ in levels})
    diffs = [b - a for a, b in zip(ps, ps[1:]) if b - a > 0]
    return min(diffs) if diffs else (ps[0] * 1e-4 if ps else 1e-8)


class IcebergWatcher:
    def __init__(self):
        self.vis, self.traded, self.active = {}, {}, {}

    def update(self, sym, snap, trades, now, usd_per_quote=1.0):
        """snap = {'b': [[price, qty]...], 'a': [...]}, trades = new trades [{ts, price, qty, side}]. Returns icebergs detected for the first time."""
        bids, asks = snap["b"], snap["a"]
        if not bids or not asks:
            return []
        tick = min(tick_of(bids), tick_of(asks))
        key = lambda p: round(p / tick)
        for side, levels in (("bid", bids), ("ask", asks)):
            for p, q in levels:
                self.vis.setdefault((sym, side, key(p)), deque()).append((now, p * q))
        for t in trades:
            side = "bid" if t["side"] == "sell" else "ask"            # an aggressive seller hits the bids, an aggressive buyer lifts the asks
            self.traded.setdefault((sym, side, key(t["price"])), deque()).append((t["ts"], t["price"] * t["qty"]))
        new = []
        best_bid, best_ask = bids[0][0], asks[0][0]
        for store in (self.vis, self.traded):
            for k in [k for k in store if k[0] == sym]:
                dq = store[k]
                while dq and dq[0][0] < now - WINDOW:
                    dq.popleft()
                if not dq:
                    del store[k]
        for (s, side, k), dq in list(self.traded.items()):
            if s != sym:
                continue
            total, hits = sum(v for _, v in dq), len(dq)
            vmax = max((v for _, v in self.vis.get((s, side, k), ())), default=0.0)
            price = k * tick
            near = best_bid >= price - 2 * tick if side == "bid" else best_ask <= price + 2 * tick
            if hits >= MIN_HITS and total * usd_per_quote >= MIN_USD and vmax > 0 and total >= MIN_RATIO * vmax and near:
                ice = {"side": side, "price": price, "traded": total, "visible_max": vmax, "ratio": total / vmax, "hits": hits, "usd": total * usd_per_quote, "first": self.active.get((s, side, k), {}).get("first", now), "last": max(t for t, _ in dq)}
                if (s, side, k) not in self.active:
                    new.append(ice)
                self.active[(s, side, k)] = ice
        for k in [k for k, v in self.active.items() if now - v["last"] > EXPIRE]:
            del self.active[k]
        return new

    def current(self, sym):
        return [dict(v) for (s, _, _), v in self.active.items() if s == sym]
