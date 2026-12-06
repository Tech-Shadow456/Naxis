import random
import unittest
from app import predictor as pr


class TestPredictor(unittest.TestCase):
    def data(self, n=1200, seed=3):
        rnd = random.Random(seed)
        X, y = [], []
        for _ in range(n):
            a, b = rnd.gauss(0, 1), rnd.gauss(0, 1)
            lab = "UP" if a > 1.0 else ("DOWN" if b > 1.0 else "EXPIRED")  # learnable rule (synthetic test data)
            X.append([a, b, rnd.gauss(0, 1)])
            y.append(lab)
        return X, y

    def test_probabilities_sum_to_one(self):
        X, y = self.data(300)
        m = pr.train(X, y, epochs=3)
        p = pr.predict(m, X[0])
        self.assertAlmostEqual(sum(p), 1.0)
        self.assertEqual(len(p), 3)

    def test_learns_and_beats_baseline(self):
        X, y = self.data()
        tr, te = slice(0, 900), slice(900, 1200)
        m = pr.train(X[tr], y[tr], epochs=25)
        base = pr.baseline_model(y[tr], 3)
        em, eb = pr.evaluate(m, X[te], y[te]), pr.evaluate(base, X[te], y[te])
        self.assertLess(em["logloss"], eb["logloss"] - 0.05)

    def test_baseline_priors(self):
        b = pr.baseline_model(["UP"] * 10 + ["EXPIRED"] * 90, 2)
        p = pr.predict(b, [0, 0])
        self.assertAlmostEqual(p[0], 0.1, places=2)

    def test_pick_threshold(self):
        self.assertIsNone(pr.pick_alert_threshold({"thresholds": [{"thr": 0.3, "n": 100, "ev_net": -0.01}]}))
        self.assertEqual(pr.pick_alert_threshold({"thresholds": [{"thr": 0.3, "n": 5, "ev_net": 0.5},
                                                                 {"thr": 0.4, "n": 80, "ev_net": 0.01}]}), 0.4)


if __name__ == "__main__":
    unittest.main()
