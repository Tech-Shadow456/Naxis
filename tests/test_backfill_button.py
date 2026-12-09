"""The Learning page can download history by itself (no terminal)."""
import time

from app import market, server
from tests.helpers import Base


class FakeClient:
    def candles_any(self, sym, interval, limit):
        now = int(time.time()) // 300 * 300
        return [(now - (limit if limit < 50 else 50) * 300 + i * 300, 1, 2, 0.5, 1.5, 10) for i in range(50)], "coindcx"


class BackfillButtonTests(Base):
    def test_backfill_runs_in_background_and_saves_candles(self):
        market.store_tickers(self.conn, [{"symbol": "AAAUSDT", "price": 1.0, "volume_quote": 9e6, "change_24h": 1, "bid": .99, "ask": 1.01},
                                         {"symbol": "BBBUSDT", "price": 2.0, "volume_quote": 8e6, "change_24h": 1, "bid": 1.99, "ask": 2.01}], int(time.time()))
        app = type("A", (), {"monitor": type("M", (), {"client": FakeClient()})(), "db_path": self.db_path, "train": {}})()
        self.assertTrue(server.post_backfill(self.conn, {"n": 5}, app)["started"])
        for _ in range(100):
            if not app.backfill["running"]:
                break
            time.sleep(0.05)
        self.assertFalse(app.backfill["running"])
        self.assertGreaterEqual(app.backfill["saved"], 2)
        self.assertEqual(self.conn.execute("SELECT COUNT(DISTINCT symbol) FROM candles WHERE interval='5m'").fetchone()[0], app.backfill["saved"])
        self.assertIn("backfill", server.api_learning(self.conn, {}, app))

    def test_needs_live_connection(self):
        with self.assertRaises(ValueError):
            server.post_backfill(self.conn, {}, type("A", (), {"monitor": None})())
