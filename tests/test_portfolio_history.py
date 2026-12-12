"""Portfolio entries with a buy date, closing, deleting, and alarm history."""
import time

from app import alarms, paper, server
from tests.helpers import Base


def price(conn, sym, p):
    conn.execute("INSERT OR REPLACE INTO market_latest(symbol,ts,price,volume_quote,change_24h,bid,ask) VALUES(?,?,?,?,?,?,?)", (sym, 1, p, 1e6, 0, p, p))
    conn.commit()


class PortfolioTests(Base):
    def test_buy_and_sell_dates(self):
        price(self.conn, "SOLUSDT", 110.0)
        day = int(time.time()) - 5 * 86400
        pid = server.post_pos_add(self.conn, {"symbol": "SOLUSDT", "price": 100, "qty": 2, "bought": str(day), "note": "from exchange"}, None)["id"]
        p = self.conn.execute("SELECT * FROM paper_positions WHERE id=?", (pid,)).fetchone()
        self.assertEqual((p["opened_ts"], p["note"]), (day, "from exchange"))
        r = server.post_pos_close(self.conn, {"id": pid, "price": 112, "sold": str(day + 86400)}, None)
        self.assertGreater(r["pnl"], 0)
        self.assertEqual(self.conn.execute("SELECT closed_ts FROM paper_positions WHERE id=?", (pid,)).fetchone()[0], day + 86400)

    def test_iso_date_text_and_bad_dates(self):
        price(self.conn, "SOLUSDT", 110.0)
        pid = server.post_pos_add(self.conn, {"symbol": "SOLUSDT", "price": 100, "qty": 1, "bought": "2026-01-05T10:30"}, None)["id"]
        self.assertGreater(self.conn.execute("SELECT opened_ts FROM paper_positions WHERE id=?", (pid,)).fetchone()[0], 1_700_000_000)
        with self.assertRaises(ValueError):
            server.post_pos_add(self.conn, {"symbol": "SOLUSDT", "price": 100, "qty": 1, "bought": str(int(time.time()) + 99999)}, None)
        with self.assertRaises(ValueError):
            server.post_pos_add(self.conn, {"symbol": "SOLUSDT", "price": 100, "qty": 1, "bought": "not a date"}, None)
        with self.assertRaises(ValueError):                       # cannot sell before it was bought
            server.post_pos_close(self.conn, {"id": pid, "price": 105, "sold": "2025-01-01T10:00"}, None)

    def test_delete_position(self):
        pid = paper.open_position(self.conn, "SOLUSDT", 100, 1)
        server.post_pos_delete(self.conn, {"id": pid}, None)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM paper_positions").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM paper_trades").fetchone()[0], 0)


class AlarmHistoryTests(Base):
    def test_cancelled_and_hit_alarms_stay_in_history(self):
        price(self.conn, "BTCUSDT", 100.0)
        a = alarms.add(self.conn, "BTCUSDT", 105); b = alarms.add(self.conn, "BTCUSDT", 95)
        alarms.check(self.conn, {"BTCUSDT": 106})                    # a is hit
        alarms.remove(self.conn, b["id"])                            # b is cancelled
        d = server.api_alarms(self.conn, {}, None)
        self.assertEqual(d["active"], [])
        self.assertEqual(sorted(x["status"] for x in d["history"]), ["cancelled", "triggered"])
        alarms.remove(self.conn, b["id"])                            # removing a history item deletes it
        self.assertEqual(len(server.api_alarms(self.conn, {}, None)["history"]), 1)
        server.post_alarm_clear(self.conn, {}, None)
        self.assertEqual(server.api_alarms(self.conn, {}, None)["history"], [])
