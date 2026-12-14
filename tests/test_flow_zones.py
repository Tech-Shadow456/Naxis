"""Trade book + CVD, wall history, liquidity zones and sweeps, quiet hours / coin mute, smarter alarms."""
import time

from app import alarms, db, events, orderbook, tradebook, walls, zones
from tests.helpers import Base


def trades(side, n, base_ts, val=100.0, start=0, price=10.0):
    return [{"id": f"{side}{start + i}", "ts": base_ts + i, "price": price, "qty": val / price, "side": side} for i in range(n)]


class TradeBookTests(Base):
    def test_dedupe_cvd_and_delta(self):
        tb, t0 = tradebook.TradeBook(), 1_700_000_000
        r = tb.ingest(self.conn, "AAAUSDT", trades("buy", 10, t0) + trades("sell", 4, t0 + 10), now=t0 + 20)
        self.assertEqual(r["new"], 14)
        self.assertEqual(tb.ingest(self.conn, "AAAUSDT", trades("buy", 10, t0), now=t0 + 20)["new"], 0)         # same trades again: ignored
        d = tradebook.delta(self.conn, "AAAUSDT", 5, now=t0 + 20)
        self.assertAlmostEqual(d["buy"], 1000); self.assertAlmostEqual(d["sell"], 400); self.assertAlmostEqual(d["ratio"], 600 / 1400)
        self.assertGreater(tradebook.cvd_series(self.conn, "AAAUSDT", 60, now=t0 + 20)[-1][1], 0)

    def test_large_trade_detection(self):
        tb, t0 = tradebook.TradeBook(), 1_700_000_000
        tb.ingest(self.conn, "AAAUSDT", trades("buy", 60, t0, val=50.0), now=t0 + 60)                      # usual trade is about $50
        r = tb.ingest(self.conn, "AAAUSDT", [{"id": "big", "ts": t0 + 70, "price": 10, "qty": 400, "side": "sell"}], now=t0 + 80)   # $4,000 sale
        self.assertEqual([(x["side"], round(x["usd"])) for x in r["large"]], [("sell", 4000)])
        self.assertAlmostEqual(tradebook.delta(self.conn, "AAAUSDT", 5, now=t0 + 80)["big_sell"], 4000)

    def test_inr_coin_large_threshold_uses_dollars(self):
        tb, t0 = tradebook.TradeBook(), 1_700_000_000
        r = tb.ingest(self.conn, "AAAINR", [{"id": "x", "ts": t0, "price": 100, "qty": 5000, "side": "buy"}], usd_per_quote=1 / 90.0, now=t0)   # 500,000 INR = about $5,555 > no median yet, below $25k
        self.assertEqual(r["large"], [])
        r = tb.ingest(self.conn, "AAAINR", [{"id": "y", "ts": t0 + 1, "price": 100, "qty": 30000, "side": "buy"}], usd_per_quote=1 / 90.0, now=t0 + 1)  # about $33,000
        self.assertEqual(len(r["large"]), 1)

    def test_candle_delta(self):
        tb, t0 = tradebook.TradeBook(), 1_700_000_100
        tb.ingest(self.conn, "AAAUSDT", trades("buy", 5, t0, 100) + trades("sell", 2, t0 + 400, 100), now=t0 + 500)
        cd = tradebook.candle_delta(self.conn, "AAAUSDT", 300, 10, now=t0 + 500)
        self.assertEqual(sum(1 for c in cd if c[1] > 0), 1); self.assertEqual(sum(1 for c in cd if c[1] < 0), 1)


def book(bid_wall=False, ask_wall=False, mid=100.0, ask_wall_price=100.5):
    bids = [[mid - 0.1 * (i + 1), 10] for i in range(8)]
    asks = [[mid + 0.1 * (i + 1), 10] for i in range(8)]
    if bid_wall:
        bids[3][1] = 1000
    if ask_wall:
        asks[3] = [ask_wall_price, 1000]
        asks.sort()
    return orderbook.analyze(orderbook.normalize(bids, asks))


class WallTests(Base):
    def test_pulled_wall_is_flagged_and_eaten_wall_is_not(self):
        wt, t0 = walls.WallTracker(), 1_700_000_000
        wt.update(self.conn, "AAAUSDT", book(ask_wall=True, ask_wall_price=100.4), now=t0)
        wt.update(self.conn, "AAAUSDT", book(ask_wall=True, ask_wall_price=100.4), now=t0 + 30)
        ev = wt.update(self.conn, "AAAUSDT", book(), now=t0 + 40)                                   # wall gone, price did not move
        self.assertEqual([(e["side"], e["kind"]) for e in ev], [("ask", "pulled")])
        self.assertEqual(walls.fake_wall_count(self.conn, "AAAUSDT", now=t0 + 50), 1)
        wt2 = walls.WallTracker()
        wt2.update(self.conn, "BBBUSDT", book(ask_wall=True, ask_wall_price=100.4), now=t0)
        wt2.update(self.conn, "BBBUSDT", book(ask_wall=True, ask_wall_price=100.4), now=t0 + 30)
        ev = wt2.update(self.conn, "BBBUSDT", book(mid=100.45), now=t0 + 40)                       # price traded up into the wall: eaten
        self.assertEqual([e["kind"] for e in ev], ["eaten"])

    def test_snapshot_once_per_minute(self):
        wt = walls.WallTracker()
        wt.snapshot(self.conn, "AAAUSDT", book(), now=1_700_000_000); wt.snapshot(self.conn, "AAAUSDT", book(), now=1_700_000_030)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM book_snap").fetchone()[0], 1)


def candles(n=320, base=100.0, wiggle=0.0):
    import math
    rows = []
    for i in range(n):
        c = base + 2 * math.sin(i / 9.0) + wiggle * i
        rows.append((1_700_000_000 + i * 300, c, c + 0.4, c - 0.4, c + 0.05, 100.0))
    return rows


class ZoneTests(Base):
    def test_zones_include_day_extremes_and_swings(self):
        z = zones.build_zones(candles())
        kinds = {x["kind"] for x in z}
        self.assertTrue(kinds & {"day_high", "equal_highs", "swing_high"}); self.assertTrue(kinds & {"day_low", "equal_lows", "swing_low"})
        self.assertTrue(all(abs(x["dist_pct"]) <= 8 for x in z))

    def test_bullish_sweep_detected(self):
        rows = candles()
        zs = zones.build_zones(rows)
        low = min((x for x in zs if x["side"] == "support"), key=lambda x: abs(x["dist_pct"]))
        t = rows[-1][0] + 300
        prev_close = low["price"] + 0.8
        rows[-1] = (rows[-1][0], prev_close, prev_close + 0.3, prev_close - 0.2, prev_close, 100.0)                    # price above the zone
        rows.append((t, prev_close, prev_close + 0.2, low["price"] - 0.6, low["price"] + 0.4, 400.0))                   # wick below, close back above, volume spike
        rows.append((t + 300, low["price"] + 0.4, low["price"] + 0.9, low["price"] + 0.3, low["price"] + 0.8, 120.0))
        sw = zones.detect_sweeps(rows, [low], now=t + 700)
        self.assertTrue(any(s["side"] == "bull" and s["volume_spike"] for s in sw))

    def test_no_false_sweep_on_quiet_market(self):
        rows = candles()
        self.assertEqual([s for s in zones.detect_sweeps(rows, [{"price": 50.0, "kind": "x", "label": "x"}], now=rows[-1][0] + 600)], [])

    def test_equal_highs_found(self):
        rows = candles(base=100, wiggle=0)
        zs = zones.build_zones(rows)
        self.assertTrue(any(z["kind"] == "equal_highs" for z in zs))


class MuteAndAlarmTests(Base):
    def test_quiet_hours_silence_normal_alerts_but_not_alarms(self):
        db.set_setting(self.conn, "quiet_start", "22:00"); db.set_setting(self.conn, "quiet_end", "07:00")
        db._local_minutes = lambda: 23 * 60                                                               # 23:00
        db.add_alert(self.conn, "high", "momentum", "AAAUSDT", "m", "x", ref="r1"); db.add_alert(self.conn, "high", "alarm", "AAAUSDT", "a", "x", ref="r2")
        self.assertEqual([r[0] for r in self.conn.execute("SELECT acked FROM alerts ORDER BY id")], [1, 0])
        db._local_minutes = lambda: 12 * 60                                                               # midday: normal
        db.add_alert(self.conn, "high", "momentum", "AAAUSDT", "m", "x", ref="r3")
        self.assertEqual(self.conn.execute("SELECT acked FROM alerts WHERE ref='r3'").fetchone()[0], 0)

    def test_coin_mute(self):
        db.set_setting(self.conn, "muted_coins", "doge usdt, AAAUSDT")
        db.add_alert(self.conn, "high", "momentum", "AAAUSDT", "m", "x", ref="r1"); db.add_alert(self.conn, "high", "momentum", "BBBUSDT", "m", "x", ref="r2")
        db.add_alert(self.conn, "high", "alarm", "AAAUSDT", "a", "x", ref="r3")
        self.assertEqual([r[0] for r in self.conn.execute("SELECT acked FROM alerts ORDER BY id")], [1, 0, 0])

    def setUp(self):
        super().setUp()
        self.conn.execute("INSERT OR REPLACE INTO market_latest(symbol,ts,price,volume_quote,change_24h,bid,ask) VALUES('BTCUSDT',1,100,1e6,0,100,100)"); self.conn.commit()
        self._lm = db._local_minutes

    def tearDown(self):
        db._local_minutes = self._lm
        super().tearDown()

    def test_hold_alarm_needs_the_time(self):
        a = alarms.add(self.conn, "BTCUSDT", 105, "above", kind="hold", param=5)
        self.assertEqual(alarms.check(self.conn, {"BTCUSDT": 106}, now=1000), [])                          # starts the clock
        self.assertEqual(alarms.check(self.conn, {"BTCUSDT": 106}, now=1200), [])
        self.assertEqual(alarms.check(self.conn, {"BTCUSDT": 104}, now=1250), [])                          # dipped back: clock resets
        alarms.check(self.conn, {"BTCUSDT": 106}, now=1300)
        self.assertEqual(alarms.check(self.conn, {"BTCUSDT": 107}, now=1650), [a["id"]])                   # 350 s >= 5 min
        self.assertIn("stayed above", self.conn.execute("SELECT title FROM alerts").fetchone()[0])

    def test_move_alarm_either_direction(self):
        a = alarms.add(self.conn, "BTCUSDT", 0, kind="move", param=3)
        self.assertEqual(alarms.check(self.conn, {"BTCUSDT": 102}), [])
        self.assertEqual(alarms.check(self.conn, {"BTCUSDT": 96.5}), [a["id"]])

    def test_trailing_alarm_follows_the_high(self):
        a = alarms.add(self.conn, "BTCUSDT", 0, kind="trail", param=5)
        alarms.check(self.conn, {"BTCUSDT": 110})                                                          # new high 110, trigger level now 104.5
        self.assertEqual(alarms.check(self.conn, {"BTCUSDT": 105}), [])
        self.assertEqual(alarms.check(self.conn, {"BTCUSDT": 104}), [a["id"]])
        with self.assertRaises(ValueError):
            alarms.add(self.conn, "BTCUSDT", 0, kind="move", param=0)

    def test_events_feed_dedupes(self):
        self.assertIsNotNone(events.add(self.conn, "AAAUSDT", "sweep", "x", ref="k"))
        self.assertIsNone(events.add(self.conn, "AAAUSDT", "sweep", "x", ref="k"))
        self.assertEqual(len(events.recent(self.conn)), 1)
