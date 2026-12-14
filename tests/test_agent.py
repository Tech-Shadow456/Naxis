"""NAXIS Trader: observing, judging, learning with validation, paper trading, the exam, approval, signals, auto-pause."""
import json
import random
import time

from app import agent, db, server
from tests.helpers import Base


def put_price(conn, sym, p, ts=None):
    conn.execute("INSERT OR REPLACE INTO market_latest(symbol,ts,price,volume_quote,change_24h,bid,ask) VALUES(?,?,?,?,?,?,?)", (sym, ts or int(time.time()), p, 5e6, 1.0, p * .999, p * 1.001))
    conn.commit()


def fake_assessment(sym="AAAUSDT", price=100.0, mood="risk-on", flow="ok", trend="ok"):
    keys = ["trend", "htf", "momentum", "book", "flow", "volume", "zones", "spread", "mood", "rsi", "plan"]
    st = {"trend": trend, "flow": flow}
    return {"ok": True, "symbol": sym, "price": price, "score": 70, "light": "go", "spread": 0.1, "atr_pct": 0.5, "mood": {"regime": mood},
            "checks": [{"key": k, "state": st.get(k, "ok"), "points": 5, "max": 8, "label": k, "text": ""} for k in keys],
            "plan": {"entry": price, "stop": price * 0.98, "t1": price * 1.04, "t2": price * 1.08}}


def seed_obs(conn, n=800, seed=1):
    """Observations where flow=ok AND trend=ok really wins (80%), everything else wins 15%. Older and newer data both show it."""
    rnd = random.Random(seed)
    now = int(time.time())
    for i in range(n):
        good = rnd.random() < 0.3
        toks = [f"trend={'ok' if good else rnd.choice(['ok', 'bad', 'warn'])}", f"flow={'ok' if good else rnd.choice(['bad', 'warn'])}", f"mood={rnd.choice(['risk-on', 'quiet'])}", f"hour={rnd.choice(['night', 'morning'])}",
                f"noise={rnd.choice(['x', 'y'])}"]
        win = rnd.random() < (0.85 if good else 0.15)
        out = "UP" if win else rnd.choice(["DOWN", "DOWN", "EXPIRED"])
        net = agent.cfg_net("a", "up") if out == "UP" else agent.cfg_net("a", "down") if out == "DOWN" else -0.005
        conn.execute("INSERT INTO agent_obs(ts,symbol,price,feats,a_out,a_net,b_out,b_net) VALUES(?,?,?,?,?,?,?,?)", (now - (n - i) * 600, "AAAUSDT", 100, json.dumps(toks), out, net, None, None))
    conn.commit()


class LearningTests(Base):
    def test_cfg_net_matches_the_known_breakeven(self):
        be = -agent.cfg_net("a", "down") / (agent.cfg_net("a", "up") - agent.cfg_net("a", "down"))
        self.assertAlmostEqual(be, 0.70, delta=0.02)                        # a rule needs about a 70% win rate at +4% / -2%

    def test_observation_recording_and_judging(self):
        put_price(self.conn, "AAAUSDT", 100.0)
        self.assertEqual(agent.record(self.conn, [fake_assessment()], now=1000), 1)
        self.assertEqual(agent.record(self.conn, [fake_assessment()], now=1100), 0)                 # not again within 10 minutes
        self.assertEqual(agent.record(self.conn, [fake_assessment()], now=1000 + 700), 1)
        agent.resolve(self.conn, {"AAAUSDT": 104.5}, now=1200)
        o = self.conn.execute("SELECT * FROM agent_obs ORDER BY id").fetchone()
        self.assertEqual((o["a_out"], o["b_out"]), ("UP", None))                                    # +4.5% wins style A, style B (+8%) still open
        agent.resolve(self.conn, {"AAAUSDT": 100.0}, now=1000 + 14500)
        self.assertEqual(self.conn.execute("SELECT b_out FROM agent_obs ORDER BY id").fetchone()[0], "EXPIRED")

    def test_mining_finds_the_real_pattern_and_ignores_noise(self):
        seed_obs(self.conn)
        rules = agent.mine(self.conn, "a")
        self.assertTrue(rules)
        self.assertTrue(any("flow=ok" in r["conds"] for r in rules))                                # the real pattern
        self.assertFalse(any("noise=" in c for r in rules for c in r["conds"]))                    # random tokens are not rules
        self.assertTrue(all(r["val_avg"] > 0 and r["avg"] > 0 and r["val_n"] >= 12 for r in rules))
        self.assertIn("supports", rules[0]["text"])

    def test_pure_noise_gives_no_rules(self):
        rnd = random.Random(7)
        for i in range(800):
            toks = [f"a={rnd.choice('xyz')}", f"b={rnd.choice('pq')}", f"c={rnd.choice('uvw')}"]
            out = "UP" if rnd.random() < 0.2 else "DOWN"
            self.conn.execute("INSERT INTO agent_obs(ts,symbol,price,feats,a_out,a_net) VALUES(?,?,?,?,?,?)", (int(time.time()) - (800 - i) * 600, "A", 100, json.dumps(toks), out, agent.cfg_net("a", "up" if out == "UP" else "down")))
        self.conn.commit()
        self.assertEqual(agent.mine(self.conn, "a"), [])                                            # honest answer: no edge

    def test_a_rule_that_fails_on_newer_data_is_rejected(self):
        rnd = random.Random(3)
        n = 800
        for i in range(n):
            older = i < 560
            good = rnd.random() < 0.3
            win = rnd.random() < ((0.9 if good else 0.15) if older else 0.1)                         # the pattern STOPS working in the newest 30%
            toks = [f"x={'ok' if good else 'no'}", f"y={rnd.choice('ab')}"]
            out = "UP" if win else "DOWN"
            self.conn.execute("INSERT INTO agent_obs(ts,symbol,price,feats,a_out,a_net) VALUES(?,?,?,?,?,?)", (int(time.time()) - (n - i) * 600, "A", 100, json.dumps(toks), out, agent.cfg_net("a", "up" if win else "down")))
        self.conn.commit()
        self.assertEqual(agent.mine(self.conn, "a"), [])

    def test_learn_stores_and_drops_rules(self):
        seed_obs(self.conn)
        r = agent.learn(self.conn)
        self.assertGreater(r["a"], 0); self.assertTrue(agent.active_rules(self.conn))
        self.conn.execute("DELETE FROM agent_obs"); self.conn.commit(); seed_obs(self.conn, seed=9, n=800)
        self.conn.execute("UPDATE agent_obs SET feats='[\"a=1\"]'"); self.conn.commit()           # the old pattern is gone
        agent.learn(self.conn)
        self.assertEqual(agent.active_rules(self.conn), [])
        self.assertGreater(self.conn.execute("SELECT COUNT(*) FROM agent_rules WHERE status='dropped'").fetchone()[0], 0)


def add_rule(conn):
    conn.execute("INSERT INTO agent_rules(created_ts,cfg,conds,n,win_rate,avg_net,val_n,val_avg,val_win,status,text,updated_ts) VALUES(1,'a',?,100,.8,.01,30,.01,.8,'active','flow and trend support',1)",
                 (json.dumps(["flow=ok", "trend=ok"]),))
    conn.commit()


def fake_closed_trades(conn, n, win_ratio, days=30, mood="risk-on", start_wallet=100000):
    now = int(time.time())
    for i in range(n):
        win = i % 10 < win_ratio * 10
        pnl = 900.0 if win else -1000.0
        t = now - int(days * 86400 * (1 - i / n))
        conn.execute("INSERT INTO agent_trades(ts,symbol,rule_id,cfg,entry,stop,target,qty,status,exit_price,exit_ts,pnl,net,expires,reason_exit,mood,signalled) VALUES(?,?,?,?,?,?,?,?,'closed',?,?,?,?,?,?,?,1)",
                     (t, "AAAUSDT", 1, "a", 100, 98, 104, 1, 104 if win else 98, t + 600, pnl, 0.0175 if win else -0.0412, t + 3600, "target" if win else "stop", mood if i % 2 else "quiet"))
    conn.commit()


class TraderTests(Base):
    def test_trader_opens_paper_trade_without_signal_until_approved(self):
        put_price(self.conn, "AAAUSDT", 100.0); put_price(self.conn, "USDTINR", 90.0); add_rule(self.conn)
        opened = agent.cycle(self.conn, [fake_assessment()], now=int(time.time()))
        self.assertEqual(len(opened), 1)
        t = self.conn.execute("SELECT * FROM agent_trades").fetchone()
        loss = t["qty"] * (t["entry"] - t["stop"] + t["entry"] * 0.0059 + t["stop"] * 0.0159) * 90
        self.assertAlmostEqual(loss, 1000, delta=20)                                                # 1% of the 100,000 wallet
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM alerts WHERE kind LIKE 'trader%'").fetchone()[0], 0)    # paper only: no notification yet
        self.assertEqual(agent.cycle(self.conn, [fake_assessment()], now=int(time.time()) + 5), [])  # never two trades in one coin

    def test_risk_off_stale_and_no_rule_means_no_trade(self):
        put_price(self.conn, "AAAUSDT", 100.0); put_price(self.conn, "USDTINR", 90.0)
        self.assertEqual(agent.cycle(self.conn, [fake_assessment()]), [])                           # no rule yet
        add_rule(self.conn)
        self.assertEqual(agent.cycle(self.conn, [fake_assessment(mood="risk-off")]), [])            # falling Bitcoin: stay out
        self.assertEqual(agent.cycle(self.conn, [fake_assessment(flow="bad")]), [])                 # the rule does not match
        put_price(self.conn, "AAAUSDT", 100.0, ts=int(time.time()) - 1000); put_price(self.conn, "USDTINR", 90.0, ts=int(time.time()) - 1000)
        self.assertEqual(agent.cycle(self.conn, [fake_assessment()]), [])                           # prices are stale

    def test_paper_trade_closes_and_equity_moves(self):
        put_price(self.conn, "AAAUSDT", 100.0); put_price(self.conn, "USDTINR", 90.0); add_rule(self.conn)
        now = int(time.time()); agent.cycle(self.conn, [fake_assessment()], now=now)
        self.assertEqual(agent.check_trades(self.conn, {"AAAUSDT": 104.2}, now=now + 60), 1)
        t = self.conn.execute("SELECT * FROM agent_trades").fetchone()
        self.assertEqual((t["status"], t["reason_exit"]), ("closed", "target")); self.assertGreater(agent.equity(self.conn), 100000)

    def test_exam_fails_then_passes_and_approval_rules(self):
        put_price(self.conn, "USDTINR", 90.0)
        self.assertEqual(agent.exam(self.conn)["state"], "collecting")
        with self.assertRaises(ValueError):
            agent.approve(self.conn)                                                                # cannot approve before passing
        seed_obs(self.conn)                                                                         # baseline for the edge check
        agent.save_settings(self.conn, {"min_trades": 100, "min_days": 14, "min_pf": 1.0})
        fake_closed_trades(self.conn, 120, 0.8)                                                     # 80% wins at +900 / -1000
        ex = agent.exam(self.conn)
        self.assertTrue(ex["passed"], [c for c in ex["criteria"] if not c["ok"]]); self.assertEqual(ex["state"], "ready")
        server.post_agent_approve(self.conn, {}, None)
        self.assertEqual(agent.exam(self.conn)["state"], "live")
        agent.revoke(self.conn); self.assertEqual(agent.exam(self.conn)["state"], "ready")

    def test_exam_fails_for_a_losing_trader(self):
        put_price(self.conn, "USDTINR", 90.0)
        fake_closed_trades(self.conn, 120, 0.4)                                                     # 40% wins: loses money
        ex = agent.exam(self.conn)
        self.assertFalse(ex["passed"]); self.assertEqual(ex["state"], "learning")
        self.assertFalse({c["key"]: c["ok"] for c in ex["criteria"]}["return"])

    def test_live_signals_buy_sell_with_user_sizing_and_follow(self):
        put_price(self.conn, "AAAUSDT", 100.0); put_price(self.conn, "USDTINR", 90.0); add_rule(self.conn)
        agent.save_settings(self.conn, {"user_budget": 50000, "user_risk": 1})
        db.set_setting(self.conn, "agent_approved", 1)
        now = int(time.time()); agent.cycle(self.conn, [fake_assessment()], now=now)
        buy = self.conn.execute("SELECT * FROM alerts WHERE kind='trader_buy'").fetchone()
        self.assertIn("BUY AAAUSDT", buy["title"]); self.assertEqual(buy["acked"], 0)
        sig = self.conn.execute("SELECT * FROM agent_signals WHERE action='BUY'").fetchone()
        self.assertGreater(sig["qty_user"], 0)
        self.assertLessEqual(sig["qty_user"] * 100 * 90, 50000 * 0.25 + 1)                           # never more than 25% of your budget
        agent.check_trades(self.conn, {"AAAUSDT": 97.0}, now=now + 60)
        sell = self.conn.execute("SELECT * FROM alerts WHERE kind='trader_sell'").fetchone()
        self.assertIn("stop hit", sell["message"])
        pid = server.post_agent_followed(self.conn, {"id": sig["id"]}, None)["id"]
        self.assertEqual(self.conn.execute("SELECT symbol FROM paper_positions WHERE id=?", (pid,)).fetchone()[0], "AAAUSDT")

    def test_sell_alerts_are_loud_in_quiet_hours_buys_are_not(self):
        db.set_setting(self.conn, "quiet_start", "00:00"); db.set_setting(self.conn, "quiet_end", "23:59")
        put_price(self.conn, "AAAUSDT", 100.0); put_price(self.conn, "USDTINR", 90.0); add_rule(self.conn); db.set_setting(self.conn, "agent_approved", 1)
        now = int(time.time()); agent.cycle(self.conn, [fake_assessment()], now=now); agent.check_trades(self.conn, {"AAAUSDT": 104.5}, now=now + 60)
        acked = {r["kind"]: r["acked"] for r in self.conn.execute("SELECT kind, acked FROM alerts")}
        self.assertEqual((acked["trader_buy"], acked["trader_sell"]), (1, 0))

    def test_it_pauses_itself_when_live_results_collapse(self):
        put_price(self.conn, "USDTINR", 90.0)
        db.set_setting(self.conn, "agent_approved", 1)
        fake_closed_trades(self.conn, 24, 0.2)                                                      # its last signals mostly lost
        agent.review(self.conn)
        self.assertEqual(agent.settings(self.conn)["paused"], 1)
        self.assertEqual(agent.exam(self.conn)["state"], "paused")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM alerts WHERE kind='trader_status'").fetchone()[0], 1)
        agent.resume(self.conn); self.assertEqual(agent.settings(self.conn)["paused"], 0)

    def test_summary_and_settings_validation(self):
        put_price(self.conn, "USDTINR", 90.0)
        s = server.api_agent(self.conn, {}, None)
        self.assertIn("exam", s); self.assertAlmostEqual(s["breakeven_a"], 70, delta=2)
        with self.assertRaises(ValueError):
            agent.save_settings(self.conn, {"risk_pct": 40})
        with self.assertRaises(ValueError):
            agent.followed(self.conn, 999)
