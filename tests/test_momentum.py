"""Momentum alerts: rules, cooldown, filters, judging. Synthetic prices only."""
import unittest

from app import config, db, momentum
from tests.helpers import Base


def row(sym, price, vol=500000.0, spread=0.002):
    return {"symbol": sym, "price": price, "bid": price * (1 - spread / 2), "ask": price * (1 + spread / 2),
            "volume_quote": vol, "change_24h": 0.0}


def run(det, conn, sym, prices, t0=1000, step=15, **kw):
    """Feed one coin a list of prices, one every `step` seconds. Returns all alerts fired."""
    fired = []
    for i, p in enumerate(prices):
        fired += det.feed(conn, [row(sym, p, **kw)], t0 + i * step)
    return fired


class MomentumTests(Base):
    def cooldown_on(self):
        db.set_setting(self.conn, "mom_cooldown_min", 15)

    def filters_on(self):
        db.set_setting(self.conn, "mom_min_volume_usdt", 20000)
        db.set_setting(self.conn, "mom_max_spread_pct", 2.5)

    def test_defaults_no_cooldown_no_filters(self):
        cfg = momentum.settings(self.conn)
        self.assertEqual((cfg["cooldown_min"], cfg["min_volume_usdt"], cfg["max_spread_pct"]), (0, 0, 0))
        det = momentum.Detector()                      # a thin, wide-spread coin still alerts, and keeps alerting
        fired = run(det, self.conn, "AAAUSDT", [100.0] * 40 + [102.5] * 6, vol=10.0, spread=0.2)
        self.assertGreater(len(fired), 1)

    def flat_then(self, det, final, flat_secs=900, **kw):
        n = flat_secs // 15
        fired = run(det, self.conn, "AAAUSDT", [100.0] * n, **kw)
        assert not fired
        return fired + det.feed(self.conn, [row("AAAUSDT", final, **kw)], 1000 + n * 15)

    def test_no_alert_for_small_move(self):
        self.assertEqual(self.flat_then(momentum.Detector(), 100.5), [])

    def test_five_minute_gain_alerts_once(self):
        self.cooldown_on()
        det = momentum.Detector()
        prices = [100.0] * 40 + [102.5] * 12          # +2.5% jump, then holds
        fired = run(det, self.conn, "AAAUSDT", prices)
        self.assertEqual(len(fired), 1)               # holds for 3 minutes: still only ONE alert (cooldown)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM alerts WHERE kind='momentum'").fetchone()[0], 1)

    def test_cooldown_survives_restart(self):
        self.cooldown_on()
        run(momentum.Detector(), self.conn, "AAAUSDT", [100.0] * 40 + [102.5] * 4)
        again = run(momentum.Detector(), self.conn, "AAAUSDT", [100.0] * 40 + [102.5] * 4, t0=1000 + 40 * 15 + 30)
        self.assertEqual(again, [])                   # new Detector (restart) still respects the saved alert

    def test_cooldown_ends(self):
        self.cooldown_on()
        det = momentum.Detector()
        run(det, self.conn, "AAAUSDT", [100.0] * 40 + [102.5] * 4)
        late = 1000 + 3600
        det.feed(self.conn, [row("AAAUSDT", 100.0)], late - 300)
        det.hist["AAAUSDT"].clear()
        for i in range(40):
            det.feed(self.conn, [row("AAAUSDT", 100.0)], late + i * 15)
        got = det.feed(self.conn, [row("AAAUSDT", 103.0)], late + 40 * 15)
        self.assertEqual(len(got), 1)

    def test_strongest_rule_only(self):
        det = momentum.Detector()
        got = run(det, self.conn, "AAAUSDT", [100.0] * 60 + [109.0])   # +9% fits 5, 10 and 15 min rules at once
        self.assertEqual(len(got), 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM momentum_signals").fetchone()[0], 1)

    def test_fast_spike(self):
        got = run(momentum.Detector(), self.conn, "AAAUSDT", [100.0] * 10 + [100.0, 100.0, 100.0, 103.0])
        self.assertEqual([g["rule"] for g in got], ["spike"])

    def test_gradual_climb(self):
        det = momentum.Detector()
        prices = []
        for k in range(61):                           # +1.2% every 5 min (20 samples) is too slow for the 5m rule, fine for climb
            prices.append(100.0 * (1.0 + 0.012 * k / 20.0) if k < 61 else 0)
        got = run(det, self.conn, "AAAUSDT", prices)
        self.assertTrue(any(g["rule"] == "climb" for g in got))

    def test_filters_skip_thin_coin(self):
        self.filters_on()
        det = momentum.Detector()
        self.assertEqual(self.flat_then(det, 110.0, vol=500.0), [])      # tiny volume: probably a fake pump

    def test_risky_coin_still_alerts_with_warning(self):
        got = self.flat_then(momentum.Detector(), 110.0, vol=500.0)          # thin coin: NOT hidden any more
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0]["risky"])
        a = self.conn.execute("SELECT title,message,level FROM alerts WHERE kind='momentum'").fetchone()
        self.assertIn("RISKY", a["title"]); self.assertIn("very low trading", a["message"]); self.assertEqual(a["level"], "high")
        s = self.conn.execute("SELECT risky,risk_note FROM momentum_signals").fetchone()
        self.assertEqual(s["risky"], 1); self.assertIn("very low trading", s["risk_note"])

    def test_wide_spread_and_stale_and_single_jump_reasons(self):
        got = self.flat_then(momentum.Detector(), 110.0, spread=0.06)
        self.assertIn("wide buy/sell gap", self.conn.execute("SELECT message FROM alerts").fetchone()[0])
        det = momentum.Detector()
        run(det, self.conn, "BBBUSDT", [100.0] * 60)
        r = row("BBBUSDT", 110.0); r["bid"], r["ask"] = 99.9, 100.1
        det.feed(self.conn, [r], 1000 + 60 * 15)
        self.assertIn("old or odd trade", self.conn.execute("SELECT message FROM alerts WHERE symbol='BBBUSDT'").fetchone()[0])

    def test_normal_coin_has_no_warning(self):
        got = self.flat_then(momentum.Detector(), 110.0, vol=5_000_000)       # liquid coin, but the jump is one update
        self.assertEqual(len(got), 1)
        self.assertFalse(got[0]["risky"])
        self.assertNotIn("RISKY", self.conn.execute("SELECT title FROM alerts").fetchone()[0])

    def test_warning_can_be_turned_off(self):
        db.set_setting(self.conn, "mom_risk_on", 0)
        got = self.flat_then(momentum.Detector(), 110.0, vol=500.0)
        self.assertFalse(got[0]["risky"])

    def test_mute_saves_alert_silently(self):
        db.set_setting(self.conn, "mom_notify", 0)
        got = self.flat_then(momentum.Detector(), 110.0)
        self.assertEqual(len(got), 1)                                     # still detected and tracked
        a = self.conn.execute("SELECT acked FROM alerts WHERE kind='momentum'").fetchone()
        self.assertEqual(a["acked"], 1)                                   # but already read: no pop-up, no phone notification
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM alerts WHERE acked=0").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM momentum_signals").fetchone()[0], 1)

    def test_not_muted_by_default(self):
        self.flat_then(momentum.Detector(), 110.0)
        self.assertEqual(self.conn.execute("SELECT acked FROM alerts WHERE kind='momentum'").fetchone()[0], 0)

    def test_risk_stats(self):
        for risky, out in ((1, "DOWN"), (1, "DOWN"), (0, "UP")):
            self.conn.execute("INSERT INTO momentum_signals(ts,symbol,rule,gain,entry_price,status,outcome,risky) VALUES(1,'A','m5',2.5,100,'resolved',?,?)", (out, risky))
        r = momentum.risk_stats(self.conn)
        self.assertEqual((r["risky"]["judged"], r["risky"]["win_rate"], r["normal"]["win_rate"]), (2, 0.0, 1.0))

    def test_filters_skip_wide_spread_and_stale(self):
        self.filters_on()
        self.assertEqual(self.flat_then(momentum.Detector(), 110.0, spread=0.06), [])
        det = momentum.Detector()
        run(det, self.conn, "BBBUSDT", [100.0] * 60)
        r = row("BBBUSDT", 110.0)
        r["bid"], r["ask"] = 99.9, 100.1                                  # quotes did not move: last price is stale
        self.assertEqual(det.feed(self.conn, [r], 1000 + 60 * 15), [])

    def test_gap_in_history_is_ignored(self):
        det = momentum.Detector()
        det.feed(self.conn, [row("AAAUSDT", 100.0)], 1000)
        got = det.feed(self.conn, [row("AAAUSDT", 110.0)], 1000 + 280)    # nearest old sample is 280 s old: no 5-min comparison
        self.assertEqual(got, [])

    def test_turned_off_and_inr(self):
        db.set_setting(self.conn, "mom_on", 0)
        self.assertEqual(self.flat_then(momentum.Detector(), 110.0), [])

    def test_inr_pairs_off_by_default(self):
        det = momentum.Detector()
        self.conn.execute("INSERT INTO market_latest(symbol,ts,price) VALUES('USDTINR',1000,85)")
        run(det, self.conn, "AAAINR", [100.0] * 60)
        self.assertEqual(det.feed(self.conn, [row("AAAINR", 110.0, vol=50_000_000)], 1000 + 60 * 15), [])

    def test_judging_up_down_expired(self):
        det = momentum.Detector()
        for sym, later, expect in (("UPUSDT", 104.5, "UP"), ("DNUSDT", 97.5, "DOWN"), ("FLTUSDT", 100.5, "EXPIRED")):
            self.conn.execute("INSERT INTO momentum_signals(ts,symbol,rule,gain,entry_price) VALUES(1000,?,?,?,100)", (sym, "m5", 2.5))
            now = 1000 + (config.HORIZON_SEC if expect == "EXPIRED" else 120)
            det.settle(self.conn, {sym: later}, now)
            self.assertEqual(self.conn.execute("SELECT outcome FROM momentum_signals WHERE symbol=?", (sym,)).fetchone()[0], expect)

    def test_stats(self):
        self.conn.execute("INSERT INTO momentum_signals(ts,symbol,rule,gain,entry_price,status,outcome) VALUES(1,'A','m5',2.5,100,'resolved','UP')")
        self.conn.execute("INSERT INTO momentum_signals(ts,symbol,rule,gain,entry_price,status,outcome) VALUES(1,'B','m5',2.5,100,'resolved','DOWN')")
        self.conn.commit()
        m5 = [r for r in momentum.stats(self.conn) if r["rule"] == "m5"][0]
        self.assertEqual((m5["judged"], m5["up"], m5["win_rate"]), (2, 1, 0.5))

    def test_old_database_is_upgraded(self):
        import os, sqlite3
        path = os.path.join(self.tmp, "old.db")
        c = sqlite3.connect(path)
        c.execute("CREATE TABLE momentum_signals(id INTEGER PRIMARY KEY, ts INTEGER, symbol TEXT, rule TEXT, gain REAL, entry_price REAL, "
                  "status TEXT DEFAULT 'open', outcome TEXT, resolved_ts INTEGER)")
        c.execute("INSERT INTO momentum_signals(ts,symbol,rule,gain,entry_price) VALUES(1,'X','m5',2.5,10)")
        c.commit(); c.close()
        conn = db.init_db(path)
        cols = [r[1] for r in conn.execute("PRAGMA table_info(momentum_signals)")]
        self.assertIn("risky", cols); self.assertIn("risk_note", cols)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM momentum_signals").fetchone()[0], 1)    # old rows kept
        conn.close()


if __name__ == "__main__":
    unittest.main()
