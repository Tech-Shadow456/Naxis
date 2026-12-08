import unittest
from app import indicators as ind
from tests.helpers import make_candles


class TestIndicators(unittest.TestCase):
    def test_rsi_extremes(self):
        self.assertEqual(ind.rsi([float(i) for i in range(1, 40)]), 100.0)
        self.assertLess(ind.rsi([float(40 - i) for i in range(40)]), 1.0)

    def arrays(self):
        cs = make_candles(100)
        return [r[4] for r in cs], [r[2] for r in cs], [r[3] for r in cs], [r[5] for r in cs]

    def test_features_shape(self):
        c, h, l, v = self.arrays()
        f = ind.features_at(c, h, l, v, 60)
        self.assertEqual(len(f), len(ind.FEATURES))
        self.assertIsNone(ind.features_at(c, h, l, v, 10))

    def test_no_look_ahead(self):
        c, h, l, v = self.arrays()
        f1 = ind.features_at(c, h, l, v, 60)
        c2, h2, l2, v2 = c[:], h[:], l[:], v[:]
        for k in range(61, 100):
            c2[k] *= 3
            h2[k] *= 3
            l2[k] *= 3
            v2[k] *= 3
        self.assertEqual(f1, ind.features_at(c2, h2, l2, v2, 60))

    def test_label_cases(self):
        n = 30
        base = [100.0] * n
        h, l = [100.0] * n, [100.0] * n
        self.assertEqual(ind.label_at(base, h, l, 5), "EXPIRED")
        h2 = h[:]
        h2[8] = 104.5
        self.assertEqual(ind.label_at(base, h2, l, 5), "UP")
        l2 = l[:]
        l2[7] = 97.9
        self.assertEqual(ind.label_at(base, h2, l2, 5), "DOWN")  # stop touched first
        l3 = l[:]
        l3[8] = 97.0
        self.assertEqual(ind.label_at(base, h2, l3, 5), "DOWN")  # same candle: assume the worst
        self.assertIsNone(ind.label_at(base, h, l, 25))  # future unknown


if __name__ == "__main__":
    unittest.main()


class TestChartIndicators(unittest.TestCase):
    def setUp(self):
        from tests.helpers import make_candles
        cs = make_candles(120, seed=3)
        self.ts = [c[0] for c in cs]; self.o = [c[1] for c in cs]; self.h = [c[2] for c in cs]
        self.l = [c[3] for c in cs]; self.c = [c[4] for c in cs]; self.v = [c[5] for c in cs]

    def test_ema_matches_manual(self):
        from app.indicators import ema_series
        e = ema_series([1, 2, 3, 4, 5, 6], 3)
        self.assertEqual(e[:2], [None, None]); self.assertAlmostEqual(e[2], 2.0); self.assertAlmostEqual(e[3], 3.0)

    def test_lengths_and_warmup(self):
        from app.indicators import ema_series, atr_series, macd_series, boll_series, vwap_series
        n = len(self.c)
        self.assertEqual(len(atr_series(self.h, self.l, self.c)), n)
        line, sig, hist = macd_series(self.c)
        self.assertTrue(line[24] is None and line[25] is not None and sig[32] is None and sig[33] is not None)
        up, lo = boll_series(self.c)
        self.assertTrue(all(u > d for u, d in zip(up[19:], lo[19:])))
        vw = vwap_series(self.ts, self.h, self.l, self.c, self.v)
        self.assertTrue(all(min(self.l) <= x <= max(self.h) for x in vw if x))

    def test_vwap_none_without_volume(self):
        from app.indicators import vwap_series
        self.assertEqual(vwap_series([0, 300], [2, 2], [1, 1], [1.5, 1.5], [0, 0]), [None, None])
