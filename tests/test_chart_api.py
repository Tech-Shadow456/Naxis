"""The coin page data: 300 candles plus every chart indicator, lined up with the candles."""
from app import server
from tests.helpers import Base, make_candles


class ChartApiTests(Base):
    def test_coin_has_indicators_aligned(self):
        cs = make_candles(250, seed=9)
        for i, c in enumerate(cs):
            self.conn.execute("INSERT INTO candles VALUES('SOLUSDT','5m',?,?,?,?,?,?)", (1_700_000_000 + i * 300, c[1], c[2], c[3], c[4], c[5]))
        self.conn.execute("INSERT INTO market_latest(symbol,ts,price,volume_quote,change_24h,bid,ask) VALUES('SOLUSDT',1,100,1000,1,99,101)")
        self.conn.commit()
        d = server.api_coin(self.conn, {"symbol": ["SOLUSDT"]}, type("A", (), {"monitor": None})())
        n = len(d["candles"])
        self.assertEqual(n, 250)
        for k in ("ema9", "ema21", "ema50", "vwap", "atr", "macd", "macd_signal", "macd_hist", "bb_up", "bb_lo"):
            self.assertEqual(len(d["ind"][k]), n, k)
        self.assertTrue(d["ind"]["has_volume"])
        self.assertIsNotNone(d["ind"]["ema50"][-1])
        self.assertEqual(len(d["rsi"]), n)
