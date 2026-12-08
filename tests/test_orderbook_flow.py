"""Order book analysis, the flow prediction, and the new order book / pulse / sparkline APIs."""
import math
import time

from app import flow, market, momentum, orderbook, server
from tests.helpers import Base


def book(bids, asks):
    return orderbook.normalize(bids, asks)


BALANCED = book([[100, 10], [99.9, 10], [99.8, 10], [99.7, 10], [99.6, 10]], [[100.1, 10], [100.2, 10], [100.3, 10], [100.4, 10], [100.5, 10]])
BUYERS = book([[100, 100], [99.9, 100], [99.8, 100], [99.7, 100], [99.6, 100]], [[100.1, 5], [100.2, 5], [100.3, 5], [100.4, 5], [100.5, 5]])
SELLERS = book([[100, 5], [99.9, 5], [99.8, 5], [99.7, 5], [99.6, 5]], [[100.1, 100], [100.2, 100], [100.3, 100], [100.4, 100], [100.5, 100]])


class OrderBookTests(Base):
    def test_normalize_sorts_and_accepts_dicts(self):
        b = orderbook.normalize({"99": "5", "100": "1"}, [["102", "2"], ["101", "3"], ["0", "9"]])
        self.assertEqual(b["bids"][0], [100.0, 1.0])               # buyers: highest price first
        self.assertEqual(b["asks"][0], [101.0, 3.0])               # sellers: lowest price first
        self.assertEqual(len(b["asks"]), 2)                        # zero-price junk dropped

    def test_verdicts(self):
        self.assertEqual(orderbook.analyze(BALANCED)["verdict"], "Balanced")
        self.assertIn("Buyers", orderbook.analyze(BUYERS)["verdict"])
        self.assertIn("Sellers", orderbook.analyze(SELLERS)["verdict"])
        self.assertGreater(orderbook.analyze(BUYERS)["pressure"], 0.25)
        self.assertLess(orderbook.analyze(SELLERS)["pressure"], -0.25)

    def test_top_ratio_matches_old_meaning(self):
        self.assertAlmostEqual(orderbook.top_ratio(BALANCED), 0.5)
        self.assertGreater(orderbook.top_ratio(BUYERS), 0.9)

    def test_spread_depth_cumulative(self):
        a = orderbook.analyze(BALANCED)
        self.assertAlmostEqual(a["spread_pct"], 0.1 / 100.05 * 100, places=4)
        self.assertEqual(len(a["bids"]), 5)
        self.assertAlmostEqual(a["bids"][-1]["cum_qty"], 50)
        self.assertAlmostEqual(a["asks"][1]["cum_qty"], 20)

    def test_wall_detection(self):
        b = book([[100, 5], [99.9, 5], [99.8, 5], [99.7, 5], [99.6, 5]], [[100.1, 5], [100.2, 5], [100.3, 400], [100.4, 5], [100.5, 5]])
        w = orderbook.analyze(b)["walls"]
        self.assertEqual(w["ask"]["price"], 100.3)
        self.assertIsNone(w["bid"])

    def test_slippage_and_thin_book(self):
        a = orderbook.analyze(BALANCED)
        self.assertGreaterEqual(a["slippage"]["100"]["buy"], 0)
        tiny = orderbook.analyze(book([[100, 1], [99, 1]], [[100.1, 1], [101, 1]]))
        self.assertIsNone(tiny["slippage"]["1000"]["buy"])         # the visible book (about $200) cannot fill a $1,000 buy
        self.assertTrue(any("eat the whole visible book" in n for n in tiny["notes"]))
        thin = orderbook.analyze(book([[1, 1]], [[1.1, 1]]))
        self.assertEqual(thin["liquidity"], "very thin")

    def test_empty_side(self):
        self.assertFalse(orderbook.analyze({"bids": [], "asks": [[1, 1]]})["ok"])


class FlowTests(Base):
    P = (0.20, 0.50, 0.30)

    def test_probabilities_stay_valid(self):
        for b in (BALANCED, BUYERS, SELLERS):
            p, _ = flow.adjust(self.P, orderbook.analyze(b), {"g5": 2.0, "g15": 9.0})
            self.assertAlmostEqual(sum(p), 1.0)
            self.assertTrue(all(0 <= x <= 1 for x in p))

    def test_buyers_raise_sellers_lower(self):
        up = flow.adjust(self.P, orderbook.analyze(BUYERS))[0][0]
        dn = flow.adjust(self.P, orderbook.analyze(SELLERS))[0][0]
        self.assertGreater(up, self.P[0])
        self.assertLess(dn, self.P[0])

    def test_shift_is_bounded(self):
        p, _ = flow.adjust((0.5, 0.25, 0.25), orderbook.analyze(BUYERS), {"g5": 3.0, "g15": 1.0})
        self.assertLess(p[0], 1 / (1 + math.exp(-1.2)) + 1e-9)

    def test_momentum_rules(self):
        a = orderbook.analyze(BUYERS)
        base = flow.adjust(self.P, a)[0][0]
        self.assertGreater(flow.adjust(self.P, a, {"g5": 2.0, "g15": 3.0})[0][0], base)      # rising and buyers back it
        self.assertLess(flow.adjust(self.P, a, {"g5": 2.0, "g15": 12.0})[0][0], flow.adjust(self.P, a, {"g5": 2.0, "g15": 3.0})[0][0])  # chasing
        self.assertTrue(any("chasing" in n for n in flow.adjust(self.P, a, {"g15": 12.0})[1]))

    def test_expired_only_probability(self):
        p, _ = flow.adjust((0.2, 0.0, 0.0), orderbook.analyze(BALANCED))
        self.assertAlmostEqual(sum(p), 1.0)


class ApiTests(Base):
    def test_gains_helper(self):
        det = momentum.Detector()
        for i in range(70):
            det.record([{"symbol": "AAAUSDT", "price": 100.0 + (3.0 if i >= 60 else 0)}], 1000 + i * 15)
        g = det.gains("AAAUSDT", 1000 + 69 * 15)
        self.assertAlmostEqual(g["g5"], 3.0, places=3)
        self.assertIsNone(det.gains("NOPE"))

    def test_orderbook_api_and_cache(self):
        calls = []

        class C:
            symbol_feed, candle_source = {}, "coindcx"

            def book_for(self, sym, feed=None, depth=25):
                calls.append(sym)
                return BUYERS

        class Mon:
            client = C()
        app = type("A", (), {"monitor": Mon()})()
        a = server.api_orderbook(self.conn, {"symbol": ["btcusdt"]}, app)
        self.assertTrue(a["ok"]); self.assertEqual(a["symbol"], "BTCUSDT"); self.assertEqual(len(a["bids"]), 5)
        server.api_orderbook(self.conn, {"symbol": ["BTCUSDT"]}, app)
        self.assertEqual(len(calls), 1)                            # second request within 3 s is served from the cache

    def test_orderbook_api_errors_are_friendly(self):
        app = type("A", (), {"monitor": None})()
        self.assertIn("error", server.api_orderbook(self.conn, {"symbol": ["X"]}, app))

        class C:
            symbol_feed, candle_source = {}, "coindcx"

            def book_for(self, *a, **k):
                raise RuntimeError("no such pair")

        app2 = type("A", (), {"monitor": type("M", (), {"client": C()})()})()
        self.assertIn("No exchange order book", server.api_orderbook(self.conn, {"symbol": ["ZZZUSDT"]}, app2)["error"])

    def test_market_has_sparklines_and_home_has_pulse(self):
        now = int(time.time())
        market.store_tickers(self.conn, [{"symbol": "AAAUSDT", "price": 1.0, "volume_quote": 5e6, "change_24h": 5.0, "bid": .99, "ask": 1.01},
                                         {"symbol": "BBBUSDT", "price": 2.0, "volume_quote": 4e6, "change_24h": -3.0, "bid": 1.99, "ask": 2.01}], now)
        det = momentum.Detector()
        for i in range(40):
            det.record([{"symbol": "AAAUSDT", "price": 1.0 + i * .001}], now - 600 + i * 15)
        app = type("A", (), {"monitor": type("M", (), {"momentum": det})()})()
        rows = {r["symbol"]: r for r in server.api_market(self.conn, {}, app)["rows"]}
        self.assertTrue(5 <= len(rows["AAAUSDT"]["spark"]) <= 21)
        self.assertIsNone(rows["BBBUSDT"]["spark"])
        h = server.api_home(self.conn, {}, app)
        self.assertEqual((h["pulse"]["up"], h["pulse"]["down"]), (1, 1))
        self.assertEqual(h["heat"][0]["symbol"], "AAAUSDT")

    def test_book_for_normalizes_each_exchange(self):
        d = {"bids": {"100": "2", "99": "3"}, "asks": {"101": "1", "102": "4"}}
        import json
        c = market.Client(fetch=lambda url, timeout=10: json.dumps(d), min_interval=0)
        c.pair_of = lambda s: "B-X_USDT"
        b = c.book_for("XUSDT", "coindcx")
        self.assertEqual(b["bids"][0], [100.0, 2.0]); self.assertEqual(b["asks"][0], [101.0, 1.0])
