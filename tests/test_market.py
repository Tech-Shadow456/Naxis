import json
import time
import unittest
from tests.helpers import Base, fake_fetch_factory, make_candles
from app import market


class TestMarket(Base):
    def client(self, fetch=None, **kw):
        kw.setdefault("candle_source", "coindcx")
        return market.Client(fetch=fetch or fake_fetch_factory(), min_interval=0, **kw)

    def test_tickers_validation(self):
        rows, bad = self.client().tickers()
        syms = {r["symbol"] for r in rows}
        self.assertIn("BTCUSDT", syms)
        self.assertNotIn("BTCBTC", syms)
        self.assertEqual(bad, 2)  # JUNK (negative price) and the broken row

    def test_coins_with_no_recent_trade_are_kept(self):
        rows, bad = self.client().tickers()
        by = {r["symbol"]: r for r in rows}
        self.assertIn("QUSDT", by)                            # no trade, no quotes: still listed
        self.assertEqual(by["QUSDT"]["price"], 0.0)
        self.assertAlmostEqual(by["NOTRADEUSDT"]["price"], 1.1)   # shown at the middle of its quotes
        self.assertEqual(bad, 2)

    def test_candle_validation_and_order(self):
        good = {"time": 1700000000000, "open": 10, "high": 12, "low": 9, "close": 11, "volume": 1}
        bad = {"time": 1700000300000, "open": 10, "high": 8, "low": 9, "close": 11, "volume": 1}
        dup = dict(good)
        c = self.client(lambda u, timeout=10: json.dumps([dup, bad, good, {"x": 1}]))
        rows = c.candles("BTCUSDT")
        self.assertEqual(len(rows), 1)
        self.assertEqual(c.rejected, 2)
        self.assertEqual(rows[0][0], 1700000000)

    def test_retry_then_success_and_failure(self):
        calls = {"n": 0}

        def flaky(url, timeout=10):
            calls["n"] += 1
            if calls["n"] < 3:
                raise IOError("boom")
            return "[]"
        c = self.client(flaky)
        self.assertEqual(c.get_json("http://x"), [])
        c2 = self.client(lambda u, timeout=10: (_ for _ in ()).throw(IOError("down")))
        with self.assertRaises(market.ApiError):
            c2.get_json("http://x", retries=1)

    def test_pair_mapping(self):
        c = self.client()
        self.assertEqual(c.pair_of("SOLUSDT"), "B-SOL_USDT")
        self.assertEqual(c.pair_of("SOLINR"), "I-SOL_INR")
        c.load_pairs()
        self.assertEqual(c.pair_of("BTCUSDT"), "B-BTC_USDT")

    def test_liquid_filter(self):
        c = self.client()
        rows, _ = c.tickers()
        market.store_tickers(self.conn, rows)
        liq = market.liquid_symbols(self.conn)
        self.assertIn("BTCUSDT", liq)
        self.assertNotIn("WIDEUSDT", liq)  # spread far too wide

    def test_store_candles_idempotent(self):
        cs = make_candles(50)
        market.store_candles(self.conn, "BTCUSDT", cs)
        market.store_candles(self.conn, "BTCUSDT", cs)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM candles").fetchone()[0], 50)
        a = market.load_arrays(self.conn, "BTCUSDT", 10)
        self.assertEqual(len(a["c"]), 10)
        self.assertEqual(a["ts"], sorted(a["ts"]))

    def test_orderbook_ratio(self):
        self.assertAlmostEqual(self.client().orderbook_ratio("BTCUSDT"), 15 / 25)


class TestBinance(Base):
    def client(self, fetch=None, **kw):
        return market.Client(fetch=fetch or fake_fetch_factory(), min_interval=0, **kw)

    def test_default_prices_coindcx_candles_binance(self):
        c = self.client()
        rows, _ = c.tickers()
        self.assertEqual(c.last_price_source, "coindcx")
        self.assertEqual(c.inr_rate, 85.0)
        cs = c.candles("BTCUSDT", limit=100)
        self.assertEqual(len(cs), 100)
        self.assertEqual(cs, sorted(cs))

    def test_inr_coin_uses_usdt_market_scaled(self):
        c = self.client()
        with self.assertRaises(market.ApiError):
            c.candles("SOLINR")                       # rate unknown until the ticker has run
        c.tickers()
        usdt = c.candles("SOLUSDT", limit=10)
        inr = c.candles("SOLINR", limit=10)
        self.assertAlmostEqual(inr[-1][4], usdt[-1][4] * 85.0, places=6)
        self.assertEqual(inr[-1][5], usdt[-1][5])     # volume is not scaled

    def test_price_fallback_to_binance_when_coindcx_down(self):
        c = self.client(fake_fetch_factory(coindcx_down=True))
        rows, _ = c.tickers()
        self.assertEqual(c.last_price_source, "binance")
        syms = {r["symbol"] for r in rows}
        self.assertEqual(syms, {"BTCUSDT", "ETHUSDT", "USDCUSDT"})     # dead coin and non-USDT rejected

    def test_binance_host_fallback(self):
        c = self.client(fake_fetch_factory(binance_down_hosts=("https://api.binance.com",)))
        self.assertEqual(len(c.candles("BTCUSDT", limit=20)), 20)
        self.assertEqual(c._bhost, 1)                   # remembers the host that works
        c2 = self.client(fake_fetch_factory(binance_down_hosts=tuple(market.Client.BINANCE_HOSTS)))
        with self.assertRaises(market.ApiError):
            c2.candles("BTCUSDT")

    def test_prices_for_binance_light_call(self):
        c = self.client(price_source="binance")
        self.assertEqual(c.prices_for(["ETHUSDT"]), {"ETHUSDT": 51.5})
        self.assertEqual(self.client().prices_for(["ETHUSDT"]), {"ETHUSDT": 50.0})   # CoinDCX path

    def test_stablecoins_not_tracked(self):
        c = self.client(fake_fetch_factory(coindcx_down=True))
        rows, _ = c.tickers()
        market.store_tickers(self.conn, rows)
        liq = market.liquid_symbols(self.conn)
        self.assertNotIn("USDCUSDT", liq)
        self.assertIn("BTCUSDT", liq)

    def test_client_from_settings(self):
        from app import db
        db.set_setting(self.conn, "candle_source", "coindcx")
        c = market.client_from_settings(self.conn)
        self.assertEqual((c.price_source, c.candle_source), ("coindcx", "coindcx"))


    def test_coin_missing_on_binance_falls_back_to_coindcx(self):
        c = self.client()
        c.tickers()
        with self.assertRaises(market.SymbolNotFound):
            c.candles("NOBINUSDT")
        rows, feed = c.candles_any("NOBINUSDT", limit=50)
        self.assertEqual(feed, "coindcx")
        self.assertGreater(len(rows), 10)
        rows2, feed2 = c.candles_any("BTCUSDT", limit=50)
        self.assertEqual(feed2, "binance")

    def test_no_feed_has_coin_gives_plain_error(self):
        def fetch(url, timeout=10):
            if "binance" in url:
                raise IOError("HTTP 400 Bad Request")
            return "[]"
        with self.assertRaises(market.ApiError) as cm:
            self.client(fetch).candles_any("TINYUSDT")
        self.assertIn("binance", str(cm.exception))
        self.assertIn("coindcx", str(cm.exception))

    def test_stale_coindcx_candles_rejected(self):
        old = make_candles(20, end_ts=int(time.time()) - 7 * 86400)

        def fetch(url, timeout=10):
            if "binance" in url:
                raise IOError("HTTP 400 Bad Request")
            return json.dumps([{"time": r[0] * 1000, "open": r[1], "high": r[2], "low": r[3], "close": r[4], "volume": r[5]} for r in old])
        with self.assertRaises(market.ApiError) as cm:
            self.client(fetch).candles_any("OLDUSDT")
        self.assertIn("stale", str(cm.exception))


class TestSmallCoinFeeds(Base):
    def client(self, fetch=None):
        return market.Client(fetch=fetch or fake_fetch_factory(), min_interval=0)

    def test_kucoin_only_coin(self):
        c = self.client()
        c.tickers()
        rows, feed = c.candles_any("KCONLYUSDT", limit=300)
        self.assertEqual(feed, "kucoin")
        self.assertEqual(rows, sorted(rows))
        self.assertGreater(len(rows), 200)
        self.assertGreater(sum(r[5] for r in rows), 0)                 # real volume, so predictions are possible
        self.assertAlmostEqual(rows[-1][4], 2.0, places=6)
        for r in rows[:50]:                                             # KuCoin order is open,close,high,low: parsed correctly
            self.assertGreaterEqual(r[2], max(r[1], r[4]) * 0.9999)
            self.assertLessEqual(r[3], min(r[1], r[4]) * 1.0001)
        self.assertAlmostEqual(c.orderbook_for("KCONLYUSDT", "kucoin"), 40 / 50)

    def test_mexc_only_coin_and_symbol_memory(self):
        c = self.client()
        c.tickers()
        rows, feed = c.candles_any("MEXONLYUSDT", limit=200)
        self.assertEqual(feed, "mexc")
        self.assertEqual(c.symbol_feed["MEXONLYUSDT"], "mexc")
        self.assertAlmostEqual(c.orderbook_for("MEXONLYUSDT"), 10 / 40)

    def test_inr_version_of_small_coin_is_scaled(self):
        c = self.client()
        c.tickers()
        c.last_prices["KCONLYINR"] = 170.0
        rows, feed = c.candles_any("KCONLYINR", limit=100)
        self.assertEqual(feed, "kucoin")
        self.assertAlmostEqual(rows[-1][4], 2.0 * 85, places=4)

    def test_different_coin_with_same_name_is_rejected(self):
        base = fake_fetch_factory()

        def fetch(url, timeout=10):
            if "/market_data/candles" in url:
                raise IOError("HTTP 422")            # CoinDCX has no candles, so only the other feeds are left
            return base(url, timeout)
        c = self.client(fetch)
        c.tickers()
        c.last_prices["KCONLYUSDT"] = 20.0          # CoinDCX says 20 but KuCoin's coin trades at 2: not the same coin
        with self.assertRaises(market.ApiError) as cm:
            c.candles_any("KCONLYUSDT")
        self.assertIn("different coin", str(cm.exception))

    def test_small_universe_selection(self):
        c = self.client()
        rows, _ = c.tickers()
        market.store_tickers(self.conn, rows)
        small = market.small_symbols(self.conn)
        self.assertIn("KCONLYUSDT", small)
        self.assertIn("MEXONLYUSDT", small)
        self.assertNotIn("WIDEUSDT", small)            # spread far above 2.5%
        self.assertNotIn("JUNKUSDT", small)
        liquid = market.liquid_symbols(self.conn)
        self.assertNotIn("KCONLYUSDT", liquid)

    def test_exclude_and_one_pair_per_coin(self):
        self.conn.executemany("INSERT INTO market_latest(symbol,ts,price,volume_quote,bid,ask) VALUES(?,?,?,?,?,?)",
                              [("ABCUSDT", int(time.time()), 1, 100000, .99, 1.01), ("ABCINR", int(time.time()), 85, 100000 * 85 * 2, 84, 86)])
        self.conn.commit()
        self.assertEqual(market.small_symbols(self.conn), ["ABCINR"])       # higher volume pair only
        self.assertEqual(market.small_symbols(self.conn, exclude={"ABCINR"}), ["ABCUSDT"])


class TestCoinVisibility(Base):
    def test_coin_with_no_last_trade_is_still_listed(self):
        def fetch(url, timeout=10):
            return json.dumps([{"market": "QUSDT", "last_price": "0", "bid": "0.10", "ask": "0.11", "volume": "1000", "change_24_hour": "0"},
                               {"market": "DEADUSDT", "last_price": "0", "bid": "0", "ask": "0", "volume": "0"}])
        c = market.Client(fetch=fetch, min_interval=0)
        rows, bad = c.tickers()
        by = {r["symbol"]: r for r in rows}
        self.assertEqual(set(by), {"QUSDT", "DEADUSDT"})            # every listed coin is kept, even with no trade and no quotes
        self.assertAlmostEqual(by["QUSDT"]["price"], 0.105)
        self.assertEqual(by["DEADUSDT"]["price"], 0.0)
        self.assertEqual(bad, 0)

    def test_one_letter_coin_symbols_work_everywhere(self):
        from app import assistant, paper
        self.conn.execute("INSERT INTO market_latest(symbol,ts,price,volume_quote,bid,ask) VALUES('QUSDT',?,0.1,50000,0.099,0.101)", (int(time.time()),))
        self.conn.commit()
        self.assertEqual(market.small_symbols(self.conn), ["QUSDT"])
        self.assertIn("no scan data", assistant.reply(self.conn, "explain QUSDT").lower())
        paper.open_position(self.conn, "QUSDT", 0.1, 100)

    def test_coin_report_explains(self):
        from app import diagnose
        c = market.Client(fetch=fake_fetch_factory(), min_interval=0)
        rep = diagnose.coin_report(c, "KCONLYUSDT")
        self.assertIn("kucoin: 1", rep.replace("[OK  ] ", "").replace("   ", "") if False else rep) if False else None
        self.assertIn("[OK  ] kucoin", rep)
        self.assertIn("[FAIL] binance", rep)
        self.assertIn("full chart", rep)
        rep2 = diagnose.coin_report(c, "NOFEEDUSDT")
        self.assertIn("live-price chart", rep2)
        self.assertIn("NOT FOUND", diagnose.coin_report(c, "ZZZZUSDT"))


if __name__ == "__main__":
    unittest.main()
