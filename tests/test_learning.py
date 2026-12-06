import json
import os
import unittest
from tests.helpers import Base, make_candles
from app import learning, market


class TestLearning(Base):
    def load(self, coins=3, n=900):
        for i in range(coins):
            market.store_candles(self.conn, f"C{i}USDT", make_candles(n, seed=i + 5, vol=0.012))

    def test_not_enough_data(self):
        r = learning.train_candidate(self.conn)
        self.assertFalse(r["ok"])
        self.assertIn("backfill", r["reason"])

    def test_dataset_skips_gaps_and_is_time_sorted(self):
        cs = make_candles(300)
        gap = cs[:150] + cs[160:]      # 10 missing candles
        market.store_candles(self.conn, "GAPUSDT", gap)
        rows = learning.build_dataset(self.conn, min_candles=100)
        self.assertTrue(rows)
        self.assertEqual([r[0] for r in rows], sorted(r[0] for r in rows))
        ts_ok = {c[0] for c in gap}
        for t, _, f, lab in rows:
            self.assertIn(lab, ("UP", "DOWN", "EXPIRED"))
            self.assertTrue(all(((t - k * 300) in ts_ok) for k in range(0, 21)), "window crosses a gap")

    def test_split_has_gap_and_no_overlap(self):
        self.load()
        rows = learning.build_dataset(self.conn)
        tr, te = learning.split_by_time(rows)
        self.assertLess(max(r[0] for r in tr), min(r[0] for r in te) - 3000)

    def test_train_approve_rollback_flow(self):
        self.load()
        r = learning.train_candidate(self.conn, epochs=3)
        self.assertTrue(r["ok"], r)
        mid = r["id"]
        self.assertTrue(os.path.exists(self.conn.execute("SELECT file FROM model_versions WHERE id=?", (mid,)).fetchone()[0]))
        self.assertEqual(learning.load_active_model(self.conn)[0], None)    # nothing active until a human approves
        learning.approve(self.conn, mid)
        self.assertEqual(learning.load_active_model(self.conn)[0], mid)
        with self.assertRaises(ValueError):
            learning.approve(self.conn, mid)                                  # already approved
        r2 = learning.train_candidate(self.conn, epochs=3)
        learning.approve(self.conn, r2["id"])
        self.assertEqual(learning.load_active_model(self.conn)[0], r2["id"])
        learning.rollback(self.conn)
        self.assertEqual(learning.load_active_model(self.conn)[0], mid)
        learning.rollback(self.conn)
        self.assertIsNone(learning.load_active_model(self.conn)[0])
        with self.assertRaises(ValueError):
            learning.rollback(self.conn)

    def test_metrics_are_complete_and_honest(self):
        self.load()
        m = learning.train_candidate(self.conn, epochs=3)["metrics"]
        for k in ("logloss", "baseline_logloss", "n_train", "n_test", "thresholds", "calibration", "alert_p_up"):
            self.assertIn(k, m)
        self.assertGreater(m["n_test"], 100)

    def test_news_experiment_skipped_without_news(self):
        self.load()
        res = learning.run_experiments(self.conn, epochs=2)
        self.assertTrue(res[0]["result"]["ok"])
        self.assertFalse(res[1]["result"]["ok"])
        self.assertTrue(res[1]["verdict"].startswith("SKIPPED"))
        self.assertEqual(len(learning.list_experiments(self.conn)), 2)

    def test_reject(self):
        self.load()
        mid = learning.train_candidate(self.conn, epochs=2)["id"]
        learning.reject(self.conn, mid)
        with self.assertRaises(ValueError):
            learning.approve(self.conn, mid)


if __name__ == "__main__":
    unittest.main()
