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
