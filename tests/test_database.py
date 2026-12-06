import unittest
from tests.helpers import Base
from app import db


class TestDatabase(Base):
    def test_all_tables_exist(self):
        counts = db.table_counts(self.conn)
        self.assertEqual(set(counts), set(db.TABLES))
        self.assertIn("candles", counts)

    def test_settings_roundtrip(self):
        self.assertIsNone(db.get_setting(self.conn, "x"))
        db.set_setting(self.conn, "x", 5)
        db.set_setting(self.conn, "x", 6)
        self.assertEqual(db.get_setting(self.conn, "x"), "6")

    def test_alert_dedupe_by_ref(self):
        a = db.add_alert(self.conn, "info", "t", "BTCUSDT", "hi", "msg", ref="r1")
        b = db.add_alert(self.conn, "info", "t", "BTCUSDT", "hi", "msg", ref="r1")
        self.assertIsNotNone(a)
        self.assertIsNone(b)

    def test_integrity(self):
        self.assertEqual(self.conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")


if __name__ == "__main__":
    unittest.main()
