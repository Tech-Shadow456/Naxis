"""Trade book: trades that really happened, and who started each one (the aggressive side).
Buy = a buyer hit the sellers' price (pushes price up). Sell = a seller hit the buyers' price.
Kept as one summary per coin per minute, so cumulative volume delta (CVD) and large trades can be shown without storing every trade."""
import time
from collections import defaultdict, deque

LARGE_MIN_USD = 1500.0         # a trade must be at least this big ...
LARGE_X_MEDIAN = 12.0          # ... and many times bigger than the usual trade in that coin
LARGE_ABS_USD = 25000.0        # always large above this


class TradeBook:
    def __init__(self):
        self.seen = defaultdict(lambda: deque(maxlen=800))      # recent trade ids per coin
        self.seen_set = defaultdict(set)
        self.sizes = defaultdict(lambda: deque(maxlen=300))     # recent trade values in USD, for the 'usual trade' size

    def _new(self, sym, t):
        k = t["id"]
        if k in self.seen_set[sym]:
            return False
        dq = self.seen[sym]
        if len(dq) == dq.maxlen:
            self.seen_set[sym].discard(dq[0])
        dq.append(k)
        self.seen_set[sym].add(k)
        return True

    def ingest(self, conn, sym, trades, usd_per_quote=1.0, now=None):
        """trades: [{id, ts, price, qty, side}] side = 'buy' or 'sell' (the aggressor). Returns {'new': n, 'large': [...]}"""
        now = int(now or time.time())
        buckets, large, n, fresh = {}, [], 0, []
        for t in sorted(trades, key=lambda t: t["ts"]):
            if not self._new(sym, t):
                continue
            n += 1
            fresh.append(t)
            val = t["price"] * t["qty"]
            usd = val * usd_per_quote
            med = sorted(self.sizes[sym])[len(self.sizes[sym]) // 2] if len(self.sizes[sym]) >= 20 else None
            self.sizes[sym].append(usd)
            m = int(t["ts"]) // 60 * 60
            b = buckets.setdefault(m, [0.0, 0.0, 0.0, 0.0, 0, 0, 0.0, 0.0])
            i = 0 if t["side"] == "buy" else 1
            b[i] += val
            b[2 + i] += t["qty"]
            b[4 + i] += 1
            is_large = usd >= LARGE_ABS_USD or (med is not None and usd >= max(LARGE_MIN_USD, LARGE_X_MEDIAN * med))
            if is_large:
                b[6 + i] += val
                large.append({"symbol": sym, "side": t["side"], "price": t["price"], "qty": t["qty"], "value": val, "usd": usd, "ts": t["ts"]})
        for m, b in buckets.items():
            conn.execute("INSERT INTO trade_flow(symbol,minute,buy_val,sell_val,buy_qty,sell_qty,n_buy,n_sell,big_buy,big_sell) VALUES(?,?,?,?,?,?,?,?,?,?) "
                         "ON CONFLICT(symbol,minute) DO UPDATE SET buy_val=buy_val+excluded.buy_val, sell_val=sell_val+excluded.sell_val, "
                         "buy_qty=buy_qty+excluded.buy_qty, sell_qty=sell_qty+excluded.sell_qty, n_buy=n_buy+excluded.n_buy, n_sell=n_sell+excluded.n_sell, "
                         "big_buy=big_buy+excluded.big_buy, big_sell=big_sell+excluded.big_sell", (sym, m, *b))
        if buckets:
            conn.commit()
        return {"new": n, "large": large, "trades": fresh}


def delta(conn, sym, minutes=5, now=None):
    """Buying and selling over the last few minutes. ratio is (buy - sell) / (buy + sell): +1 all buyers, -1 all sellers."""
    now = int(now or time.time())
    r = conn.execute("SELECT COALESCE(SUM(buy_val),0), COALESCE(SUM(sell_val),0), COALESCE(SUM(n_buy+n_sell),0), COALESCE(SUM(big_buy),0), COALESCE(SUM(big_sell),0) "
                     "FROM trade_flow WHERE symbol=? AND minute>=?", (sym, now // 60 * 60 - minutes * 60 + 60)).fetchone()
    buy, sell, n, bb, bs = r
    tot = buy + sell
    return {"buy": buy, "sell": sell, "delta": buy - sell, "ratio": (buy - sell) / tot if tot > 0 else 0.0, "trades": n, "big_buy": bb, "big_sell": bs}


def cvd_series(conn, sym, minutes=120, now=None):
    """[(minute, cumulative delta)] over the window, starting from 0."""
    now = int(now or time.time())
    cum, out = 0.0, []
    for m, b, s in conn.execute("SELECT minute, buy_val, sell_val FROM trade_flow WHERE symbol=? AND minute>=? ORDER BY minute", (sym, now - minutes * 60)):
        cum += b - s
        out.append((m, cum))
    return out


def candle_delta(conn, sym, interval=300, n=60, now=None):
    """Net buying per candle: [(candle_ts, delta, buy, sell)]. A simple 'footprint-lite'."""
    now = int(now or time.time())
    out = {}
    for m, b, s in conn.execute("SELECT minute, buy_val, sell_val FROM trade_flow WHERE symbol=? AND minute>=? ORDER BY minute", (sym, now - interval * n)):
        k = m // interval * interval
        x = out.setdefault(k, [0.0, 0.0])
        x[0] += b
        x[1] += s
    return [(k, v[0] - v[1], v[0], v[1]) for k, v in sorted(out.items())]


def prune(conn, now=None):
    conn.execute("DELETE FROM trade_flow WHERE minute<?", (int(now or time.time()) - 3 * 86400,))
    conn.commit()
