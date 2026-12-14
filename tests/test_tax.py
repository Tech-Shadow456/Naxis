"""India crypto tax estimate: 30% + cess on each gain, no loss set-off, 1% TDS credit, financial years."""
import time
from datetime import datetime

from app import paper, server, tax
from tests.helpers import Base


def set_price(conn, sym, p):
    conn.execute("INSERT OR REPLACE INTO market_latest(symbol,ts,price,volume_quote,change_24h,bid,ask) VALUES(?,?,?,?,?,?,?)", (sym, 1, p, 1e6, 0, p, p))
    conn.commit()


def ts(y, m, d, h=12):
    return int(datetime(y, m, d, h).timestamp() + 0)       # local clock; the tests only use mid-day dates away from the 1 April boundary


class TaxTests(Base):
    def trade(self, sym, buy, sell, qty, rate_o=90.0, rate_c=90.0, closed=None):
        paper_id = paper.open_position(self.conn, sym, buy, qty, stop_price=buy * 0.5, target_price=buy * 3)
        closed = closed or int(time.time())
        self.conn.execute("UPDATE paper_positions SET status='closed', exit_price=?, closed_ts=?, opened_ts=?, rate_open=?, rate_close=? WHERE id=?",
                          (sell, closed, closed - 86400, None if rate_o is None else (1.0 if sym.endswith("INR") else rate_o), None if rate_c is None else (1.0 if sym.endswith("INR") else rate_c), paper_id))
        self.conn.commit()
        return paper_id

    def test_gain_tax_cess_and_tds(self):
        set_price(self.conn, "USDTINR", 90.0)
        self.trade("AAAINR", 1000, 1500, 10)                      # INR pair: gain 5,000
        r = tax.report(self.conn)
        s = r["summary"]
        self.assertAlmostEqual(s["gains"], 5000.0)
        self.assertAlmostEqual(s["tax"], 5000 * 0.30 * 1.04)      # 30% plus 4% cess
        self.assertAlmostEqual(s["tds"], 15000 * 0.01)            # 1% of the sale value
        self.assertAlmostEqual(s["net"], s["tax"] - s["tds"])
        self.assertFalse(s["estimated"])

    def test_losses_do_not_reduce_tax(self):
        set_price(self.conn, "USDTINR", 90.0)
        self.trade("AAAINR", 1000, 1500, 10)                      # +5,000
        self.trade("BBBINR", 1000, 400, 10)                       # -6,000: cannot be set off
        s = tax.report(self.conn)["summary"]
        self.assertAlmostEqual(s["gains"], 5000.0)
        self.assertAlmostEqual(s["losses"], -6000.0)
        self.assertAlmostEqual(s["tax"], 5000 * 0.30 * 1.04)      # still taxed on the full gain

    def test_usdt_uses_rate_at_trade_time_and_flags_missing(self):
        set_price(self.conn, "USDTINR", 100.0)
        self.trade("SOLUSDT", 100, 110, 1, rate_o=80.0, rate_c=90.0)         # buy 8,000, sell 9,900
        r = tax.report(self.conn)
        self.assertAlmostEqual(r["summary"]["gains"], 9900 - 8000)
        self.trade("ETHUSDT", 100, 110, 1, rate_o=None, rate_c=None)         # no saved rate: today's 100 is used and flagged
        r = tax.report(self.conn)
        self.assertTrue(r["summary"]["estimated"])
        self.assertAlmostEqual(r["summary"]["gains"], 1900 + 1000)

    def test_financial_year_split(self):
        set_price(self.conn, "USDTINR", 90.0)
        self.trade("AAAINR", 100, 200, 1, closed=ts(2026, 3, 10))            # FY 2025-26
        self.trade("BBBINR", 100, 300, 1, closed=ts(2026, 6, 10))            # FY 2026-27
        self.assertEqual(tax.fy_of(ts(2026, 3, 10)), "2025-26")
        self.assertEqual(tax.fy_of(ts(2026, 6, 10)), "2026-27")
        r = tax.report(self.conn, "2025-26")
        self.assertEqual((r["fy"], r["summary"]["trades"], round(r["summary"]["gains"])), ("2025-26", 1, 100))
        self.assertEqual(r["years"], ["2026-27", "2025-26"])

    def test_settings_and_api(self):
        set_price(self.conn, "USDTINR", 90.0)
        self.trade("AAAINR", 1000, 1500, 10)
        server.post_tax_settings(self.conn, {"rate": 25, "cess": 0, "tds": 2}, None)
        s = server.api_tax(self.conn, {}, None)["summary"]
        self.assertAlmostEqual(s["tax"], 5000 * 0.25)
        self.assertAlmostEqual(s["tds"], 15000 * 0.02)
        with self.assertRaises(ValueError):
            server.post_tax_settings(self.conn, {"rate": 400}, None)

    def test_rates_are_saved_when_a_position_is_opened_and_closed(self):
        set_price(self.conn, "USDTINR", 85.0)
        pid = paper.open_position(self.conn, "SOLUSDT", 100, 1)
        set_price(self.conn, "USDTINR", 92.0)
        paper.close_position(self.conn, pid, 120)
        p = self.conn.execute("SELECT rate_open, rate_close FROM paper_positions WHERE id=?", (pid,)).fetchone()
        self.assertEqual((p["rate_open"], p["rate_close"]), (85.0, 92.0))
        self.assertEqual(server.api_rate(self.conn, {}, None)["buy_cost"] > 0, True)
