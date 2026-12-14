"""Order book history: follows the biggest wall on each side and tells a wall that was EATEN (price traded into it) from one that was PULLED
(it vanished while price stayed away: often a fake wall). Spoofers who cancel in milliseconds cannot be caught this way, slower ones can."""
import time

PULL_NEAR_PCT = 1.5        # a pulled wall only matters if it was this close to the price
MIN_LIFE_SEC = 20          # and had been there for at least a couple of looks


class WallTracker:
    def __init__(self):
        self.state = {}        # (symbol, side) -> {price, value, first, last}
        self.last_snap = {}

    def update(self, conn, symbol, an, now=None):
        """an = orderbook.analyze(). Returns the new events [{side, price, value, kind, life}] and stores them."""
        now = int(now or time.time())
        if not an or not an.get("ok"):
            return []
        events, mid = [], an["mid"]
        for side, levels in (("bid", an["bids"]), ("ask", an["asks"])):
            w = an["walls"].get(side)
            key = (symbol, side)
            prev = self.state.get(key)
            if prev and (not w or abs(w["price"] - prev["price"]) > 1e-12):
                still = next((l for l in levels if abs(l["price"] - prev["price"]) < 1e-12), None)
                if not still or still["value"] < 0.3 * prev["value"]:                      # the old wall is gone
                    life = now - prev["first"]
                    crossed = (mid >= prev["price"] * 0.9995) if side == "ask" else (mid <= prev["price"] * 1.0005)
                    if life >= MIN_LIFE_SEC and prev["dist"] <= PULL_NEAR_PCT:
                        events.append({"side": side, "price": prev["price"], "value": prev["value"], "kind": "eaten" if crossed else "pulled", "life": life})
                    self.state.pop(key, None)
                    prev = None
                else:
                    prev = None if not w else prev
            if w:
                cur = self.state.get(key)
                if cur and abs(cur["price"] - w["price"]) < 1e-12:
                    cur.update(last=now, value=max(cur["value"], w["value"]), dist=w["distance_pct"])
                else:
                    self.state[key] = {"price": w["price"], "value": w["value"], "first": now, "last": now, "dist": w["distance_pct"]}
        for e in events:
            conn.execute("INSERT INTO wall_events(ts,symbol,side,price,value,kind,life_sec) VALUES(?,?,?,?,?,?,?)", (now, symbol, e["side"], e["price"], e["value"], e["kind"], e["life"]))
        if events:
            conn.commit()
        return events

    def snapshot(self, conn, symbol, an, now=None):
        """One compact book summary per coin per minute, kept 14 days: the history a future model can learn from."""
        now = int(now or time.time())
        m = now // 60 * 60
        if not an or not an.get("ok") or self.last_snap.get(symbol) == m:
            return
        self.last_snap[symbol] = m
        b1 = an["bands"][1]
        conn.execute("INSERT OR REPLACE INTO book_snap(symbol,ts,spread,buy_share,pressure,near_buy,near_sell) VALUES(?,?,?,?,?,?,?)",
                     (symbol, m, an["spread_pct"], an["buy_share"], an["pressure"], b1["buy"], b1["sell"]))
        conn.commit()


def fake_wall_count(conn, symbol, hours=3, now=None):
    return conn.execute("SELECT COUNT(*) FROM wall_events WHERE symbol=? AND kind='pulled' AND ts>=?", (symbol, int(now or time.time()) - hours * 3600)).fetchone()[0]


def prune(conn, now=None):
    now = int(now or time.time())
    conn.execute("DELETE FROM book_snap WHERE ts<?", (now - 14 * 86400,))
    conn.execute("DELETE FROM wall_events WHERE ts<?", (now - 30 * 86400,))
    conn.commit()
