import time
import unittest
from tests.helpers import Base
from app import config, evaluator, paper, db

T0 = 1_700_000_100  # a 5-minute boundary


class TestEvaluator(Base):
    def pred(self, price=100.0, source="model", p_up=0.4, label="UP"):
        cur = self.conn.execute("INSERT INTO predictions(ts,candle_ts,symbol,source,entry_price,p_up,p_down,p_expired,label) "
                                "VALUES(?,?,?,?,?,?,?,?,?)", (T0, T0, "AAAUSDT", source, price, p_up, 0.3, 0.3, label))
        self.conn.commit()
        return cur.lastrowid

    def candles(self, rows):
        for k, (h, l) in enumerate(rows, 1):
            self.conn.execute("INSERT INTO candles VALUES('AAAUSDT','5m',?,?,?,?,?,1)", (T0 + k * 300, 100, h, l, 100))
        self.conn.commit()

    def outcome(self, pid):
        r = self.conn.execute("SELECT outcome FROM prediction_outcomes WHERE prediction_id=?", (pid,)).fetchone()
        return r[0] if r else None

    def test_up(self):
        pid = self.pred()
        self.candles([(101, 99.5), (104.2, 100)])
        self.assertEqual(evaluator.resolve_predictions(self.conn, now=T0 + 4000), 1)
        self.assertEqual(self.outcome(pid), "UP")

    def test_down_first(self):
        pid = self.pred()
        self.candles([(100.5, 97.5), (105, 100)])
        evaluator.resolve_predictions(self.conn, now=T0 + 4000)
        self.assertEqual(self.outcome(pid), "DOWN")

    def test_expired_and_waiting_and_no_data(self):
        pid = self.pred()
        self.candles([(101, 99)] * 5)
        evaluator.resolve_predictions(self.conn, now=T0 + 1000)
        self.assertIsNone(self.outcome(pid))                      # still waiting
        evaluator.resolve_predictions(self.conn, now=T0 + config.HORIZON_SEC + 2000)
        self.assertEqual(self.outcome(pid), "NO_DATA")            # candles missing
        pid2 = self.pred()
        self.conn.execute("DELETE FROM candles")
        self.candles([(101, 99)] * 12)
        evaluator.resolve_predictions(self.conn, now=T0 + config.HORIZON_SEC + 100)
        self.assertEqual(self.outcome(pid2), "EXPIRED")

    def test_accuracy_report(self):
        self.assertEqual(evaluator.accuracy_report(self.conn)["n"], 0)
        a, b = self.pred(p_up=0.5, label="UP"), self.pred(p_up=0.5, label="UP")
        self.candles([(104.5, 100)])
        evaluator.resolve_predictions(self.conn, now=T0 + 4000)
        r = evaluator.accuracy_report(self.conn)
        self.assertEqual(r["n"], 2)
        self.assertEqual(r["accuracy"], 1.0)
        self.assertAlmostEqual(r["ev_net"], config.WIN_NET)


class TestPaper(Base):
    def test_net_pnl_matches_costs(self):
        pnl, pct = paper.net_pnl(100, 104, 1)
        self.assertAlmostEqual(pct / 100, config.WIN_NET, places=6)
        pnl0, pct0 = paper.net_pnl(100, 100, 1)
        self.assertLess(pct0, -2.0)

    def test_open_close(self):
        pid = paper.open_position(self.conn, "solusdt", 100, 2)
        p = self.conn.execute("SELECT * FROM paper_positions WHERE id=?", (pid,)).fetchone()
        self.assertAlmostEqual(p["stop_price"], 98.0)
        self.assertAlmostEqual(p["target_price"], 104.0)
        pnl, pct = paper.close_position(self.conn, pid, 104)
        self.assertGreater(pnl, 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM paper_trades").fetchone()[0], 2)
        with self.assertRaises(ValueError):
            paper.close_position(self.conn, pid, 104)

    def test_validation(self):
        for args in (("BTC", 1, 1), ("BTCUSDT", 0, 1), ("BTCUSDT", 1, -1)):
            with self.assertRaises(ValueError):
                paper.open_position(self.conn, *args)
        with self.assertRaises(ValueError):
            paper.open_position(self.conn, "BTCUSDT", 100, 1, stop_price=101)

    def test_guard_levels_and_dedupe(self):
        paper.open_position(self.conn, "SOLUSDT", 100, 1)
        seq = [(100.5, 0), (98.9, 1), (98.9, 0), (98.3, 1), (97.9, 1), (97.0, 0)]
        total = 0
        for price, expect in seq:
            n = paper.guard_check(self.conn, {"SOLUSDT": price})
            self.assertEqual(n, expect, f"price {price}")
            total += n
        levels = [r["title"] for r in self.conn.execute("SELECT title FROM alerts ORDER BY id")]
        self.assertTrue(any("STOP HIT" in t for t in levels))
        self.assertTrue(any("Weakening" in t for t in levels))
        self.assertTrue(any("Danger" in t for t in levels))

    def test_guard_lock_profit_and_target(self):
        paper.open_position(self.conn, "SOLUSDT", 100, 1)
        paper.guard_check(self.conn, {"SOLUSDT": 103.0})
        self.assertEqual(paper.guard_check(self.conn, {"SOLUSDT": 101.9}), 1)  # fell >1% from the 103 peak
        self.assertEqual(self.conn.execute("SELECT level FROM paper_positions").fetchone()[0], "LOCK")
        self.assertEqual(paper.guard_check(self.conn, {"SOLUSDT": 104.2}), 1)  # target


if __name__ == "__main__":
    unittest.main()
