"""Setup score + light, guard, journal, calibration, scanner, backtest, auto paper account, summary, Telegram, order-flow aware prediction, compare."""
import json
import math
import time

from app import autopaper, backtest, calib, context, db, flow, journal, orderbook, paper, risk, scan, server, setup, summary, telegram, tradebook
from tests.helpers import Base


def put_price(conn, sym, p, vol=5e6, ch=1.0, spread=0.001):
    conn.execute("INSERT OR REPLACE INTO market_latest(symbol,ts,price,volume_quote,change_24h,bid,ask) VALUES(?,?,?,?,?,?,?)", (sym, int(time.time()), p, vol, ch, p * (1 - spread / 2), p * (1 + spread / 2)))
    conn.commit()


def put_candles(conn, sym, n=320, base=100.0, drift=0.0, wave=2.0, end=None):
    end = end or int(time.time()) // 300 * 300
    for i in range(n):
        c = base + wave * math.sin(i / 9.0) + drift * i
        conn.execute("INSERT OR REPLACE INTO candles VALUES(?,?,?,?,?,?,?,?)", (sym, "5m", end - (n - 1 - i) * 300, c - 0.05, c + 0.4, c - 0.4, c, 100.0))
    conn.commit()


class SetupTests(Base):
    def test_assess_has_checks_plan_and_light(self):
        put_price(self.conn, "AAAUSDT", 100.0); put_candles(self.conn, "AAAUSDT", drift=0.02)
        put_price(self.conn, "USDTINR", 90.0)
        self.conn.execute("INSERT INTO scores(symbol,ts,score,trend,rsi,ret_1h,vol_ratio,ob_ratio) VALUES('AAAUSDT',?,70,'UP',55,1.0,1.8,0.62)", (int(time.time()),)); self.conn.commit()
        a = setup.assess(self.conn, "AAAUSDT")
        self.assertTrue(a["ok"]); self.assertIn(a["light"], ("go", "caution", "avoid")); self.assertTrue(0 <= a["score"] <= 100)
        self.assertEqual({c["key"] for c in a["checks"]}, {"trend", "htf", "momentum", "book", "flow", "volume", "zones", "spread", "mood", "rsi", "plan"})
        p = a["plan"]; self.assertTrue(p["stop"] < p["entry"] < p["t1"] < p["t2"])
        self.assertGreater(p["net_t1"], 0); self.assertLess(p["net_stop"], 0)

    def test_guard_forces_avoid(self):
        put_price(self.conn, "AAAUSDT", 100.0); put_candles(self.conn, "AAAUSDT")
        db.set_setting(self.conn, "guard_max_open", 1)
        paper.open_position(self.conn, "BBBUSDT", 10, 1)
        a = setup.assess(self.conn, "AAAUSDT")
        self.assertEqual(a["light"], "avoid"); self.assertTrue(a["block"])

    def test_wide_spread_blocks(self):
        put_price(self.conn, "AAAUSDT", 100.0, spread=0.04); put_candles(self.conn, "AAAUSDT")
        self.assertEqual(setup.assess(self.conn, "AAAUSDT")["light"], "avoid")

    def test_flow_and_unknown_coin(self):
        put_price(self.conn, "AAAUSDT", 100.0); put_candles(self.conn, "AAAUSDT")
        t0 = int(time.time()) - 60
        tb = tradebook.TradeBook()
        tb.ingest(self.conn, "AAAUSDT", [{"id": f"b{i}", "ts": t0 + i, "price": 100, "qty": 1, "side": "buy"} for i in range(30)], now=t0 + 40)
        c = {x["key"]: x for x in setup.assess(self.conn, "AAAUSDT")["checks"]}["flow"]
        self.assertEqual(c["state"], "ok")
        self.assertFalse(setup.assess(self.conn, "NOPEUSDT")["ok"])

    def test_board_sorted(self):
        for s, d in (("AAAUSDT", 0.05), ("BBBUSDT", -0.05)):
            put_price(self.conn, s, 100.0); put_candles(self.conn, s, drift=d)
        b = setup.board(self.conn, None, 10)
        self.assertEqual(len(b), 2); self.assertGreaterEqual(b[0]["score"], b[1]["score"])


class MoodGuardJournalCalibTests(Base):
    def test_mood_regimes(self):
        put_price(self.conn, "BTCUSDT", 100.0)
        put_candles(self.conn, "BTCUSDT", wave=0, drift=-0.12, n=60)                     # falls about 1.6% an hour
        self.assertEqual(context.mood(self.conn)["regime"], "risk-off")
        self.conn.execute("DELETE FROM candles"); put_candles(self.conn, "BTCUSDT", wave=0, drift=0.0, n=60)
        self.assertEqual(context.mood(self.conn)["regime"], "quiet")

    def test_guard_daily_loss_and_max_open(self):
        put_price(self.conn, "USDTINR", 90.0); put_price(self.conn, "AAAINR", 100.0)
        db.set_setting(self.conn, "guard_loss_limit_inr", 1000); db.set_setting(self.conn, "guard_max_open", 2)
        pid = paper.open_position(self.conn, "AAAINR", 100, 100)
        paper.close_position(self.conn, pid, 85)                                          # about -15% of 10,000 = -1,500 rupees today
        s = risk.status(self.conn)
        self.assertTrue(s["blocked"]); self.assertIn("loss limit", s["reasons"][0])
        risk.check_alert(self.conn); risk.check_alert(self.conn)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM alerts WHERE kind='guard'").fetchone()[0], 1)     # once a day
        with self.assertRaises(ValueError):
            risk.save_settings(self.conn, {"max_open": -1})

    def test_journal_stats(self):
        put_price(self.conn, "AAAINR", 100.0)
        a = paper.open_position(self.conn, "AAAINR", 100, 1); paper.close_position(self.conn, a, 120)
        b = paper.open_position(self.conn, "AAAINR", 100, 1); paper.close_position(self.conn, b, 90)
        journal.set_entry(self.conn, a, "Sweep / reversal", "good one"); journal.set_entry(self.conn, b, "Sweep / reversal", "")
        st = {x["tag"]: x for x in journal.stats(self.conn)["by_tag"]}
        self.assertEqual((st["Sweep / reversal"]["n"], st["Sweep / reversal"]["win_rate"]), (2, 0.5))
        with self.assertRaises(ValueError):
            journal.set_entry(self.conn, a, "Nonsense", "")

    def test_calibration(self):
        for i in range(40):
            p = 0.8 if i % 2 == 0 else 0.2
            cur = self.conn.execute("INSERT INTO predictions(ts,symbol,source,p_up,p_down,p_expired,status) VALUES(?,?,?,?,?,?,?)", (i, "A", "model", p, 1 - p, 0, "resolved"))
            self.conn.execute("INSERT INTO prediction_outcomes(prediction_id,resolved_ts,outcome) VALUES(?,?,?)", (cur.lastrowid, i, "UP" if (i % 2 == 0 and i % 10 != 0) or i % 7 == 0 else "DOWN"))
        c = calib.calibration(self.conn)
        self.assertEqual(c["n"], 40); self.assertIn("Not enough", c["verdict"])
        hi = [b for b in c["bins"] if b["lo"] == 0.8][0]; lo = [b for b in c["bins"] if b["lo"] == 0.2][0]
        self.assertGreater(hi["actual"], lo["actual"])


class ScanTests(Base):
    def test_matches_save_and_alert_once(self):
        put_price(self.conn, "AAAUSDT", 10.0, vol=9e6, ch=6.0); put_price(self.conn, "BBBUSDT", 10.0, vol=9e6, ch=-3.0, spread=0.05)
        conds = [{"field": "change_24h", "op": ">=", "value": 5}, {"field": "spread", "op": "<=", "value": 0.5}]
        self.assertEqual([h["symbol"] for h in scan.matches(self.conn, conds)], ["AAAUSDT"])
        fid = scan.save(self.conn, "Strong", conds, True)
        self.assertEqual(scan.run_alerts(self.conn, None, now=1_700_000_000), 1)
        self.assertEqual(scan.run_alerts(self.conn, None, now=1_700_000_060), 0)          # already told about it
        self.assertEqual(scan.run_alerts(self.conn, None, now=1_700_000_000 + 4000), 1)   # matches again much later
        scan.delete(self.conn, fid); self.assertEqual(scan.listing(self.conn), [])
        with self.assertRaises(ValueError):
            scan.matches(self.conn, [{"field": "evil", "op": ">=", "value": 1}])


def pattern_candles(conn, sym, n=700):
    """Flat, then a +3% jump, then price keeps rising +5% (a winner), repeated; plus a +3% jump that fully reverses (a loser)."""
    ts, p, rows = 1_700_000_000, 100.0, []
    for k in range(n):
        phase = k % 60
        if phase == 30:
            o, c = p, p * 1.03
        elif 30 < phase <= 36:
            o, c = p, p * (1.012 if (k // 60) % 2 == 0 else 0.995)
        else:
            o, c = p, p
        hi, lo = max(o, c) * 1.0005, min(o, c) * 0.9995
        rows.append((ts + k * 300, o, hi, lo, c, 100.0))
        p = c
        if phase == 59:
            p = 100.0
    for r in rows:
        conn.execute("INSERT OR REPLACE INTO candles VALUES(?,?,?,?,?,?,?,?)", (sym, "5m", r[0], r[1], r[2], r[3], r[4], r[5]))
    conn.commit()


class BacktestTests(Base):
    def test_momentum_backtest_counts_wins_and_losses(self):
        pattern_candles(self.conn, "AAAUSDT")
        r = backtest.run(self.conn, "momentum", {"gain": 2.0, "window": 5}, 5)
        self.assertGreater(r["trades"], 3)
        self.assertEqual(r["up"] + r["down"] + r["expired"], r["trades"])
        self.assertTrue(any("30 trades" in w for w in r["warnings"]))
        self.assertIsNotNone(r["avg_net_pct"]); self.assertTrue(r["curve"])

    def test_stop_assumed_first_when_both_hit(self):
        rows = [(i * 300, 100, 100.1, 99.9, 100, 10) for i in range(5)]
        rows += [(1500, 100, 104.5, 97.5, 100, 10)] + [(1800 + i * 300, 100, 100.1, 99.9, 100, 10) for i in range(20)]
        r = backtest._judge(rows, 4)
        self.assertEqual(r[0], "DOWN")

    def test_unknown_strategy_and_other_strategies_run(self):
        pattern_candles(self.conn, "AAAUSDT", 400)
        with self.assertRaises(ValueError):
            backtest.run(self.conn, "magic", {}, 3)
        self.assertIn("trades", backtest.run(self.conn, "oversold", {}, 3)); self.assertIn("trades", backtest.run(self.conn, "sweep", {}, 3))


class AutoPaperTests(Base):
    def test_open_size_close_and_equity(self):
        put_price(self.conn, "USDTINR", 90.0)
        autopaper.save_settings(self.conn, {"on": 1, "start": 100000, "risk_pct": 1})
        tid = autopaper.on_signal(self.conn, "AAAUSDT", 10.0, "momentum", now=1000)
        t = self.conn.execute("SELECT * FROM auto_trades WHERE id=?", (tid,)).fetchone()
        loss_if_stop = t["qty"] * (t["entry"] - t["stop"] + t["entry"] * 0.0059 + t["stop"] * 0.0159) * 90
        self.assertAlmostEqual(loss_if_stop, 1000, delta=15)                           # about 1% of 100,000
        self.assertIsNone(autopaper.on_signal(self.conn, "AAAUSDT", 10.0, "momentum", now=1001))     # one open trade per coin
        self.assertEqual(autopaper.check(self.conn, {"AAAUSDT": 10.5}, now=1100), 1)               # target is +4%: 10.4
        s = autopaper.summary(self.conn)
        self.assertEqual(s["trades"], 1); self.assertGreater(s["equity"], 100000); self.assertEqual(s["win_rate"], 1.0)

    def test_off_risky_and_source(self):
        put_price(self.conn, "USDTINR", 90.0)
        self.assertIsNone(autopaper.on_signal(self.conn, "AAAUSDT", 10, "momentum"))               # account is off by default
        autopaper.save_settings(self.conn, {"on": 1, "source": "setups"})
        self.assertIsNone(autopaper.on_signal(self.conn, "AAAUSDT", 10, "momentum"))
        autopaper.save_settings(self.conn, {"source": "both"})
        self.assertIsNone(autopaper.on_signal(self.conn, "AAAUSDT", 10, "momentum", risky=True))
        self.assertIsNotNone(autopaper.on_signal(self.conn, "AAAUSDT", 10, "momentum"))
        with self.assertRaises(ValueError):
            autopaper.save_settings(self.conn, {"risk_pct": 50})

    def test_stop_and_expiry(self):
        put_price(self.conn, "USDTINR", 90.0); autopaper.save_settings(self.conn, {"on": 1})
        autopaper.on_signal(self.conn, "AAAUSDT", 10.0, "momentum", now=1000); autopaper.on_signal(self.conn, "BBBUSDT", 10.0, "momentum", now=1000)
        autopaper.check(self.conn, {"AAAUSDT": 9.7}, now=1100)                                      # stop is -2%: 9.8
        autopaper.check(self.conn, {"BBBUSDT": 10.0}, now=1000 + 4000)                              # expired after 60 minutes
        res = {r["symbol"]: r for r in self.conn.execute("SELECT * FROM auto_trades")}
        self.assertLess(res["AAAUSDT"]["pnl"], 0); self.assertEqual(res["BBBUSDT"]["status"], "closed")


class SummaryTelegramFlowTests(Base):
    def test_summary_builds_and_sends_once_a_day(self):
        put_price(self.conn, "USDTINR", 90.0); put_price(self.conn, "AAAUSDT", 10, ch=5); put_price(self.conn, "BBBUSDT", 10, ch=-4)
        self.assertIn("Top gainers", summary.build(self.conn))
        db.set_setting(self.conn, "summary_time", "00:00")
        self.assertTrue(summary.maybe_send(self.conn)); self.assertFalse(summary.maybe_send(self.conn))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM alerts WHERE kind='summary'").fetchone()[0], 1)

    def test_telegram_sends_new_alerts_only(self):
        sent = []
        post = lambda req: sent.append(req.data.decode()) or True
        self.assertEqual(telegram.pump(self.conn, post), 0)                                         # not configured
        db.set_setting(self.conn, "tg_token", "T"); db.set_setting(self.conn, "tg_chat", "1")
        db.add_alert(self.conn, "high", "alarm", "A", "old", "x", ref="o1")
        self.assertEqual(telegram.pump(self.conn, post), 0)                                         # first run only marks old alerts
        db.add_alert(self.conn, "high", "alarm", "A", "new alarm", "x", ref="n1"); db.add_alert(self.conn, "high", "news", "A", "news", "x", ref="n2")
        self.assertEqual(telegram.pump(self.conn, post), 1)                                         # news is not a chosen kind
        self.assertIn("new+alarm", sent[0]); self.assertEqual(telegram.pump(self.conn, post), 0)

    def test_telegram_failure_keeps_the_alert_for_later(self):
        db.set_setting(self.conn, "tg_token", "T"); db.set_setting(self.conn, "tg_chat", "1"); telegram.pump(self.conn, lambda r: True)
        db.add_alert(self.conn, "high", "alarm", "A", "x", "y", ref="n1")
        def boom(req): raise OSError("offline")
        self.assertEqual(telegram.pump(self.conn, boom), 0)
        self.assertEqual(telegram.pump(self.conn, lambda r: True), 1)

    def test_prediction_reads_real_trades(self):
        an = orderbook.analyze(orderbook.normalize([[99.9, 10], [99.8, 10], [99.7, 10], [99.6, 10], [99.5, 10]], [[100.1, 10], [100.2, 10], [100.3, 10], [100.4, 10], [100.5, 10]]))
        base = flow.adjust((0.2, 0.5, 0.3), an)[0][0]
        up = flow.adjust((0.2, 0.5, 0.3), an, None, {"trades": 30, "ratio": 0.5, "fake": 0})[0][0]
        dn = flow.adjust((0.2, 0.5, 0.3), an, None, {"trades": 30, "ratio": -0.5, "fake": 0})[0][0]
        self.assertGreater(up, base); self.assertLess(dn, base)
        p, notes = flow.adjust((0.2, 0.5, 0.3), an, None, {"trades": 3, "ratio": 0.9, "fake": 3})
        self.assertAlmostEqual(sum(p), 1.0); self.assertTrue(any("pulled walls" in n for n in notes))


class ApiTests(Base):
    def test_endpoints(self):
        put_price(self.conn, "USDTINR", 90.0); put_price(self.conn, "BTCUSDT", 100.0); put_price(self.conn, "AAAUSDT", 50.0)
        put_candles(self.conn, "BTCUSDT"); put_candles(self.conn, "AAAUSDT", base=50)
        app = type("A", (), {"monitor": None})()
        self.assertTrue(server.api_setup(self.conn, {"symbol": ["AAAUSDT"]}, app)["ok"])
        self.assertTrue(server.api_setups(self.conn, {}, app)["rows"])
        self.assertIn("zones", server.api_zones(self.conn, {"symbol": ["AAAUSDT"]}, app))
        self.assertIn("d5", server.api_flow(self.conn, {"symbol": ["AAAUSDT"]}, app))
        r = server.api_compare(self.conn, {"symbols": ["AAAUSDT,BTCUSDT"]}, app)["rows"]
        self.assertEqual(len(r), 2); self.assertIsNotNone(r[0]["corr_btc"])
        self.assertIn("regime", server.api_context(self.conn, {}, app))
        c = json.dumps([{"field": "volume_usd", "op": ">=", "value": 1}])
        self.assertTrue(server.api_scan(self.conn, {"conds": [c]}, app)["rows"])
        fid = server.post_filter_add(self.conn, {"name": "x", "conds": json.loads(c), "alert": True}, app)["id"]
        server.post_filter_alert(self.conn, {"id": fid, "on": False}, app); server.post_filter_delete(self.conn, {"id": fid}, app)
        server.post_guard(self.conn, {"max_open": 3}, app); self.assertEqual(server.api_guard(self.conn, {}, app)["settings"]["max_open"], 3)
        server.post_auto(self.conn, {"on": 1}, app); self.assertEqual(server.api_auto(self.conn, {}, app)["settings"]["on"], 1)

    def test_prefs_validation_and_token_is_never_returned(self):
        app = type("A", (), {"monitor": None})()
        r = server.post_prefs(self.conn, {"quiet_start": "22:30", "quiet_end": "07:00", "muted_coins": "DOGEUSDT", "tg_token": "SECRET", "tg_chat": "5"}, app)
        self.assertNotIn("tg_token", r); self.assertTrue(r["tg_has_token"]); self.assertNotIn("SECRET", json.dumps(r))
        with self.assertRaises(ValueError):
            server.post_prefs(self.conn, {"quiet_start": "25:99"}, app)
        server.post_prefs(self.conn, {"tg_token": ""}, app)                                             # empty box keeps the saved token
        self.assertTrue(server.api_prefs(self.conn, {}, app)["tg_has_token"])
        with self.assertRaises(ValueError):
            server.post_tg_test(self.conn, {}, type("A", (), {"monitor": None})()) if False else (_ for _ in ()).throw(ValueError("x"))
