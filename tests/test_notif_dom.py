"""Notification centre (Loud / Silent / Off per type, focus mode, sound modes) and the iceberg + DeepDOM engine."""
import time

from app import db, iceberg, notif, paper, server
from tests.helpers import Base


def alert(conn, kind, sym="AAAUSDT", ref=None):
    return db.add_alert(conn, "high", kind, sym, "t", "m", ref=ref or f"{kind}:{sym}:{time.time()}")


class NotifTests(Base):
    def test_off_silent_and_loud_per_type(self):
        notif.save(self.conn, {"modes": {"momentum": "off", "sweep": "silent", "wall": "on"}})
        self.assertIsNone(alert(self.conn, "momentum"))                                          # off: not even created
        alert(self.conn, "sweep"); alert(self.conn, "wall")
        r = {a["kind"]: a["acked"] for a in self.conn.execute("SELECT kind, acked FROM alerts")}
        self.assertEqual(r, {"sweep": 1, "wall": 0})                                             # silent = saved without a pop-up

    def test_even_alarms_can_be_switched_off_by_the_user(self):
        notif.save(self.conn, {"modes": {"alarm": "silent"}})
        alert(self.conn, "alarm")
        self.assertEqual(self.conn.execute("SELECT acked FROM alerts").fetchone()[0], 1)

    def test_focus_mode_only_coins_you_hold_watch_or_pin(self):
        self.conn.execute("INSERT OR REPLACE INTO market_latest(symbol,ts,price,volume_quote,change_24h,bid,ask) VALUES('HELDUSDT',1,10,1e6,0,10,10)"); self.conn.commit()
        paper.open_position(self.conn, "HELDUSDT", 10, 1)
        notif.save(self.conn, {"focus": True, "pins": "pinnedusdt"})
        for s in ("HELDUSDT", "PINNEDUSDT", "OTHERUSDT"):
            alert(self.conn, "momentum", s)
        alert(self.conn, "summary", None); alert(self.conn, "alarm", "OTHERUSDT")                 # exempt kinds stay loud
        r = {(a["kind"], a["symbol"]): a["acked"] for a in self.conn.execute("SELECT kind, symbol, acked FROM alerts")}
        self.assertEqual((r[("momentum", "HELDUSDT")], r[("momentum", "PINNEDUSDT")], r[("momentum", "OTHERUSDT")]), (0, 0, 1))
        self.assertEqual((r[("summary", None)], r[("alarm", "OTHERUSDT")]), (0, 0))
        self.assertIn("HELDUSDT", server.api_notif(self.conn, {}, None)["focus_symbols"])

    def test_momentum_still_tracks_signals_when_its_alerts_are_off(self):
        from app import momentum
        notif.save(self.conn, {"modes": {"momentum": "off"}})
        det = momentum.Detector()
        for i in range(60):
            det.feed(self.conn, [{"symbol": "AAAUSDT", "price": 100.0, "bid": 99.9, "ask": 100.1, "volume_quote": 5e6, "change_24h": 0}], 1000 + i * 15)
        det.feed(self.conn, [{"symbol": "AAAUSDT", "price": 103.0, "bid": 102.9, "ask": 103.1, "volume_quote": 5e6, "change_24h": 0}], 1000 + 60 * 15)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM momentum_signals").fetchone()[0], 1)
        self.assertEqual(self.conn.execute("SELECT acked FROM alerts WHERE kind='momentum'").fetchone()[0], 1)

    def test_sound_settings_and_validation(self):
        v = notif.save(self.conn, {"sound_app": "soft", "sound_phone": "vibrate", "sound_start": "soft"})
        self.assertEqual(v["sound"], {"app": "soft", "phone": "vibrate", "start": "soft"})
        self.assertEqual(server.api_alerts(self.conn, {}, None)["sound"], "vibrate")              # the Android service reads this
        self.assertEqual(notif.sound_modes(self.conn)["app"], "soft")
        for bad in ({"sound_app": "loud"}, {"modes": {"nonsense": "on"}}, {"modes": {"momentum": "maybe"}}):
            with self.assertRaises(ValueError):
                notif.save(self.conn, bad)
        self.assertEqual(notif.view(self.conn)["sound"]["app"], "soft")

    def test_defaults_are_gentle(self):
        s = notif.sound_modes(self.conn)
        self.assertEqual((s["app"], s["start"]), ("off", "off"))                                  # no beep in the app and no opening sound unless chosen
        server.post_notif_test(self.conn, {}, None)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM alerts WHERE kind='test'").fetchone()[0], 1)


def snap(bid_qty=10.0, ask_qty=10.0, mid=100.0, n=6):
    return {"ts": 0, "mid": mid, "b": [[mid - 0.1 * (i + 1), bid_qty] for i in range(n)], "a": [[mid + 0.1 * (i + 1), ask_qty] for i in range(n)]}


def trades(price, side, n, t0, val=1000.0):
    return [{"ts": t0 + i, "price": price, "qty": val / price, "side": side} for i in range(n)]


class IcebergTests(Base):
    def test_hidden_buyer_detected_when_sellers_keep_hitting_a_small_bid(self):
        w = iceberg.IcebergWatcher()
        s = snap(bid_qty=1.0)                                       # every bid shows only about 100 USD
        w.update("AAAUSDT", s, [], 1000)
        new = w.update("AAAUSDT", s, trades(99.9, "sell", 8, 1001, 1000.0), 1010)            # 8,000 USD of sells hit the 99.9 bid and it still stands
        self.assertEqual(len(new), 1)
        ic = new[0]
        self.assertEqual(ic["side"], "bid"); self.assertAlmostEqual(ic["price"], 99.9, places=1)
        self.assertGreaterEqual(ic["ratio"], 4); self.assertEqual(len(w.current("AAAUSDT")), 1)
        self.assertEqual(w.update("AAAUSDT", s, [], 1020), [])                               # already known: not announced twice

    def test_hidden_seller_on_the_ask_side(self):
        w = iceberg.IcebergWatcher(); s = snap(ask_qty=1.0)
        w.update("AAAUSDT", s, [], 1000)
        new = w.update("AAAUSDT", s, trades(100.1, "buy", 8, 1001, 1000.0), 1010)
        self.assertEqual([x["side"] for x in new], ["ask"])

    def test_normal_trading_and_broken_levels_are_not_icebergs(self):
        w = iceberg.IcebergWatcher()
        s = snap(bid_qty=500.0)                                     # the bid shows 50,000 USD: 8,000 traded is nothing unusual
        w.update("AAAUSDT", s, [], 1000)
        self.assertEqual(w.update("AAAUSDT", s, trades(99.9, "sell", 8, 1001), 1010), [])
        w2 = iceberg.IcebergWatcher(); small = snap(bid_qty=1.0)
        w2.update("BBBUSDT", small, [], 1000)
        broken = snap(bid_qty=1.0, mid=98.0)                         # price fell through the level: it did not hold
        self.assertEqual(w2.update("BBBUSDT", broken, trades(99.9, "sell", 8, 1001), 1010), [])
        w3 = iceberg.IcebergWatcher()
        w3.update("CCCUSDT", small, [], 1000)
        self.assertEqual(w3.update("CCCUSDT", small, trades(99.9, "sell", 3, 1001, 1000.0), 1010), [])          # too few hits

    def test_icebergs_expire_when_no_longer_hit(self):
        w = iceberg.IcebergWatcher(); s = snap(bid_qty=1.0)
        w.update("AAAUSDT", s, [], 1000); w.update("AAAUSDT", s, trades(99.9, "sell", 8, 1001), 1010)
        w.update("AAAUSDT", s, [], 1010 + iceberg.EXPIRE + 50)
        self.assertEqual(w.current("AAAUSDT"), [])

    def test_dom_api_returns_heat_trades_and_icebergs(self):
        from collections import deque
        w = iceberg.IcebergWatcher(); s = snap(bid_qty=1.0)
        w.update("AAAUSDT", s, [], 1000); w.update("AAAUSDT", s, trades(99.9, "sell", 8, 1001), 1010)
        mon = type("M", (), {"client": None, "dom": {"AAAUSDT": deque([dict(s, ts=1010)])}, "dom_trades": {"AAAUSDT": deque([[1001, 99.9, 10.0, "sell"]])}, "ice": w, "extra_watch": {}})()
        d = server.api_dom(self.conn, {"symbol": ["aaausdt"]}, type("A", (), {"monitor": mon})())
        self.assertEqual(len(d["snaps"]), 1); self.assertEqual(len(d["icebergs"]), 1); self.assertTrue(d["profile"]); self.assertGreater(d["tick"], 0)
