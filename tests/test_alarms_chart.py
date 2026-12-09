"""Price alarms (rising and falling), display currency, and chart time frames."""
from app import alarms, currency, db, market, server
from tests.helpers import Base


def price(conn, sym, p, ts=1):
    conn.execute("INSERT OR REPLACE INTO market_latest(symbol,ts,price,volume_quote,change_24h,bid,ask) VALUES(?,?,?,?,?,?,?)", (sym, ts, p, 1e6, 0, p, p))
    conn.commit()


class AlarmTests(Base):
    def setUp(self):
        super().setUp()
        price(self.conn, "BTCUSDT", 100.0)
        price(self.conn, "USDTINR", 90.0)

    def test_rising_alarm_fires_at_or_above(self):
        a = alarms.add(self.conn, "btcusdt", 105)
        self.assertEqual(a["direction"], "above")
        self.assertEqual(alarms.check(self.conn, {"BTCUSDT": 104.9}), [])
        self.assertEqual(alarms.check(self.conn, {"BTCUSDT": 105.0}), [a["id"]])
        self.assertEqual(alarms.check(self.conn, {"BTCUSDT": 110.0}), [])          # fires once only
        al = self.conn.execute("SELECT title,level,kind,acked FROM alerts").fetchone()
        self.assertIn("rose to", al["title"]); self.assertEqual((al["kind"], al["acked"]), ("alarm", 0))

    def test_falling_alarm_fires_at_or_below(self):
        a = alarms.add(self.conn, "BTCUSDT", 95)
        self.assertEqual(a["direction"], "below")
        self.assertEqual(alarms.check(self.conn, {"BTCUSDT": 95.5}), [])
        self.assertEqual(alarms.check(self.conn, {"BTCUSDT": 94.0}), [a["id"]])
        self.assertIn("fell to", self.conn.execute("SELECT title FROM alerts").fetchone()[0])

    def test_both_directions_at_once(self):
        alarms.add(self.conn, "BTCUSDT", 110); alarms.add(self.conn, "BTCUSDT", 90)
        self.assertEqual(len(alarms.check(self.conn, {"BTCUSDT": 89})), 1)
        self.assertEqual(len(alarms.listing(self.conn, "BTCUSDT")["active"]), 1)

    def test_validation(self):
        for bad in (lambda: alarms.add(self.conn, "BTCUSDT", 100), lambda: alarms.add(self.conn, "BTCUSDT", 0),
                    lambda: alarms.add(self.conn, "BTCUSDT", 90, "above"), lambda: alarms.add(self.conn, "BTCUSDT", 110, "below"),
                    lambda: alarms.add(self.conn, "NOPEUSDT", 5)):
            with self.assertRaises(ValueError):
                bad()

    def test_remove_and_limits(self):
        a = alarms.add(self.conn, "BTCUSDT", 120); alarms.remove(self.conn, a["id"])
        self.assertEqual(alarms.listing(self.conn)["active"], [])
        for i in range(alarms.MAX_PER_COIN):
            alarms.add(self.conn, "BTCUSDT", 101 + i)
        with self.assertRaises(ValueError):
            alarms.add(self.conn, "BTCUSDT", 500)

    def test_alert_text_follows_display_currency(self):
        alarms.add(self.conn, "BTCUSDT", 105)
        db.set_setting(self.conn, "display_currency", "INR")
        alarms.check(self.conn, {"BTCUSDT": 106})
        self.assertIn("₹9,450", self.conn.execute("SELECT title FROM alerts").fetchone()[0])

    def test_api(self):
        r = server.post_alarm_add(self.conn, {"symbol": "BTCUSDT", "price": 99, "direction": "auto", "note": "dip"}, None)
        self.assertEqual(r["direction"], "below")
        self.assertEqual(len(server.api_alarms(self.conn, {"symbol": ["BTCUSDT"]}, None)["active"]), 1)
        server.post_alarm_delete(self.conn, {"id": r["id"]}, None)
        self.assertEqual(server.api_alarms(self.conn, {}, None)["active"], [])


class CurrencyChartTests(Base):
    def test_currency_toggle_and_texts(self):
        price(self.conn, "USDTINR", 90.0)
        self.assertEqual(server.api_rate(self.conn, {}, None)["mode"], "USD")
        self.assertEqual(currency.usd_text(self.conn, 800), "$800")
        server.post_currency(self.conn, {"mode": "inr"}, None)
        self.assertEqual(currency.usd_text(self.conn, 800), "₹72,000")
        self.assertEqual(currency.price_text(self.conn, "AAAINR", 250), "₹250.00")       # INR pairs are already rupees
        with self.assertRaises(ValueError):
            server.post_currency(self.conn, {"mode": "EUR"}, None)

    def test_chart_time_frames_from_saved_candles(self):
        base = 1_700_000_000 // 3600 * 3600
        for i in range(24):                                   # two hours of 5-minute candles
            self.conn.execute("INSERT INTO candles VALUES('AAAUSDT','5m',?,1,2,0.5,1.5,10)", (base + i * 300,))
        self.conn.commit()
        app = type("A", (), {"monitor": None})()
        five = server.api_chart(self.conn, {"symbol": ["AAAUSDT"], "tf": ["5m"]}, app)
        self.assertEqual(len(five["candles"]), 24)
        h = server.api_chart(self.conn, {"symbol": ["AAAUSDT"], "tf": ["1h"]}, app)
        self.assertEqual(len(h["candles"]), 2)
        self.assertEqual(h["candles"][0][5], 120)             # volumes add up
        self.assertEqual(len(h["ind"]["ema9"]), 2)
        self.assertEqual(server.api_chart(self.conn, {"symbol": ["AAAUSDT"], "tf": ["1m"]}, app)["candles"], [])
        self.assertIn("error", server.api_chart(self.conn, {"symbol": ["AAAUSDT"], "tf": ["7m"]}, app))

    def test_candles_tf_uses_exchange_for_other_frames(self):
        import json, time
        now = int(time.time()) // 3600 * 3600
        seen = []

        def fetch(url, timeout=10):
            seen.append(url)
            return json.dumps([[ (now - (3 - i) * 3600) * 1000, "1", "2", "0.5", "1.5", "10", 0, "0", 0, "0", "0", "0"] for i in range(4)])
        c = market.Client(fetch=fetch, min_interval=0)
        c.symbol_feed["AAAUSDT"] = "binance"
        rows, feed = c.candles_tf("AAAUSDT", "1h", 100)
        self.assertEqual((feed, len(rows)), ("binance", 4))
        self.assertIn("interval=1h", seen[0])
        with self.assertRaises(Exception):
            c.candles_tf("AAAUSDT", "9h")
