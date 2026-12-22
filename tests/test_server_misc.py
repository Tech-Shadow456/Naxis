import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from tests.helpers import Base, fake_fetch_factory, make_candles
from app import assistant, backup, config, hwcheck, learning, market, monitor, server


class TestServer(Base):
    def setUp(self):
        super().setUp()
        market.store_candles(self.conn, "BTCUSDT", make_candles(200))
        self.srv = server.make_server(self.db_path, None, "127.0.0.1", 0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def req(self, path, body=None, headers=None, host=None):
        h = dict(headers or {})
        if host:
            h["Host"] = host
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h.setdefault("Content-Type", "application/json")
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if resp.headers["Content-Type"] == "application/json" else raw)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_pages_and_static(self):
        code, raw = self.req("/")
        self.assertEqual(code, 200)
        self.assertIn(b"NAXIS", raw)
        self.assertEqual(self.req("/app.js")[0], 200)
        self.assertEqual(self.req("/../app/config.py")[0], 404)
        self.assertEqual(self.req("/%2e%2e/app/config.py")[0], 404)

    def test_all_get_endpoints_work_on_empty_db(self):
        for p in server.GET:
            code, body = self.req(p + ("?symbol=BTCUSDT" if p == "/api/coin" else ""))
            self.assertEqual(code, 200, p)

    def test_market_lists_every_coin(self):
        self.conn.executemany("INSERT INTO market_latest(symbol,ts,price,volume_quote,bid,ask) VALUES(?,?,1,?,1,1)",
                              [(f"C{i}USDT", int(time.time()), float(i)) for i in range(900)])
        self.conn.commit()
        code, d = self.req("/api/market")
        self.assertEqual(d["total"], 900)
        self.assertIn("C0USDT", [r["symbol"] for r in d["rows"]])       # the lowest-volume coin is not cut off

    def test_market_returns_every_coin(self):
        self.conn.executemany("INSERT INTO market_latest(symbol,ts,price,volume_quote) VALUES(?,?,?,?)",
                              [(f"C{i}USDT", int(time.time()), 0.0 if i % 7 == 0 else 1.0, i) for i in range(950)])
        self.conn.commit()
        code, d = self.req("/api/market")
        self.assertEqual((len(d["rows"]), d["total"]), (950, 950))
        self.assertEqual(len(self.req("/api/market?q=C9")[1]["rows"]), 61)

    def test_coin_endpoint(self):
        code, d = self.req("/api/coin?symbol=BTCUSDT")
        self.assertEqual(len(d["candles"]), 200)
        self.assertEqual(len(d["rsi"]), 200)
        self.assertIsNone(d["sma21"][0])

    def test_post_security(self):
        self.assertEqual(self.req("/api/chat", {"text": "hi"})[0], 403)                          # missing header
        self.assertEqual(self.req("/api/chat", {"text": "hi"}, {"X-NAXIS": "1"}, host="evil.com")[0], 403)  # wrong host
        self.assertEqual(self.req("/api/chat", {"text": "hi"}, {"X-NAXIS": "1"})[0], 200)

    def test_positions_flow_and_errors(self):
        H = {"X-NAXIS": "1"}
        code, r = self.req("/api/positions/add", {"symbol": "BTCUSDT", "price": "100", "qty": "2"}, H)
        self.assertEqual(code, 200)
        self.assertEqual(self.req("/api/positions/add", {"symbol": "BTC", "price": "1", "qty": "1"}, H)[0], 400)
        rows = self.req("/api/positions")[1]["rows"]
        self.assertEqual(rows[0]["status"], "open")
        self.assertEqual(self.req("/api/positions/close", {"id": r["id"], "price": "104"}, H)[0], 200)

    def test_approval_needs_typed_confirmation(self):
        H = {"X-NAXIS": "1"}
        market.store_candles(self.conn, "AAAUSDT", make_candles(900, seed=2, vol=0.012))
        market.store_candles(self.conn, "BBBUSDT", make_candles(900, seed=3, vol=0.012))
        mid = learning.train_candidate(self.conn, epochs=2)["id"]
        self.assertEqual(self.req("/api/learning/approve", {"id": mid}, H)[0], 400)
        self.assertEqual(self.req("/api/learning/approve", {"id": mid, "confirm": "yes"}, H)[0], 400)
        self.assertEqual(self.req("/api/learning/approve", {"id": mid, "confirm": "APPROVE"}, H)[0], 200)
        self.assertEqual(self.req("/api/learning/rollback", {"confirm": "no"}, H)[0], 400)
        self.assertEqual(self.req("/api/learning/rollback", {"confirm": "ROLLBACK"}, H)[0], 200)


class TestOnDemand(Base):
    def test_opening_any_coin_loads_its_chart(self):
        c = market.Client(fetch=fake_fetch_factory(), min_interval=0)
        mon = monitor.Monitor(self.db_path, c)
        srv = server.make_server(self.db_path, mon, "127.0.0.1", 0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            port = srv.server_address[1]

            def get(sym):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/coin?symbol={sym}", timeout=20) as r:
                    return json.loads(r.read())
            d = get("NOBINUSDT")                       # not on Binance: CoinDCX candles are used
            self.assertGreater(len(d["candles"]), 50)
            self.assertIsNone(d["candle_note"])
            self.assertIsNotNone(d["score"])           # scanned on demand too
            d2 = get("SOLINR")                         # INR coin measured on its USDT market
            self.assertGreater(len(d2["candles"]), 50)
            self.assertIsNone(get("BTCUSDT")["candle_note"])
        finally:
            srv.shutdown()
            srv.server_close()


class TestLiveCharts(Base):
    def test_update_live_candles_tracks_open_high_low_close(self):
        state = {}
        t = 1_700_000_100
        for price, now in ((10.0, t), (12.0, t + 20), (9.0, t + 40), (11.0, t + 60)):
            market.update_live_candles(self.conn, [{"symbol": "AAAUSDT", "price": price}], {"AAAUSDT"}, now, state)
        r = self.conn.execute("SELECT open,high,low,close,volume,COUNT(*) FROM candles").fetchone()
        self.assertEqual(tuple(r), (10.0, 12.0, 9.0, 11.0, 0.0, 1))
        market.update_live_candles(self.conn, [{"symbol": "AAAUSDT", "price": 11.5}], {"AAAUSDT"}, t + 400, state)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM candles").fetchone()[0], 2)
        market.update_live_candles(self.conn, [{"symbol": "ZZZUSDT", "price": 1}], {"AAAUSDT"}, t, state)  # not in the set
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM candles WHERE symbol='ZZZUSDT'").fetchone()[0], 0)
        state.clear()                                            # app restart: continues the same candle from the database
        market.update_live_candles(self.conn, [{"symbol": "AAAUSDT", "price": 13.0}], {"AAAUSDT"}, t + 60, state)
        self.assertEqual(self.conn.execute("SELECT high FROM candles WHERE ts=?", (t // 300 * 300,)).fetchone()[0], 13.0)

    def test_coin_without_any_feed_gets_live_chart(self):
        c = market.Client(fetch=fake_fetch_factory(), min_interval=0)
        mon = monitor.Monitor(self.db_path, c)
        mon.ticker_cycle(self.conn)
        srv = server.make_server(self.db_path, mon, "127.0.0.1", 0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            port = srv.server_address[1]
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/coin?symbol=NOFEEDUSDT", timeout=20) as r:
                d = json.loads(r.read())
            self.assertTrue(d["live_chart"])
            self.assertEqual(len(d["candles"]), 1)               # seeded with the live price
            self.assertIn("live prices", d["candle_note"])
            mon.ticker_cycle(self.conn)                            # later cycles keep building it
            self.assertIn("NOFEEDUSDT", market.live_set(self.conn))
            self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM candles WHERE symbol='NOFEEDUSDT'").fetchone()[0], 1)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_tier2_marks_unfed_coins_and_never_predicts_without_volume(self):
        from app import learning, predictor, scanner
        c = market.Client(fetch=fake_fetch_factory(), min_interval=0)
        mon = monitor.Monitor(self.db_path, c)
        mon.ticker_cycle(self.conn)
        mon.tier2_cycle(self.conn)
        self.assertIn("NOFEEDUSDT", market.live_set(self.conn))
        self.assertNotIn("BTCUSDT", market.live_set(self.conn))
        # a price-only chart: scanned, but no probabilities even when a model exists
        market.store_candles(self.conn, "FLATUSDT", [(r[0], r[1], r[2], r[3], r[4], 0.0) for r in make_candles(200)])
        model = predictor.baseline_model(["UP", "DOWN", "EXPIRED"], 8)
        res = scanner.analyze_symbol(self.conn, "FLATUSDT", None, model, 1)
        self.assertIsNotNone(res)
        self.assertIsNone(res["probs"])
        market.store_candles(self.conn, "REALUSDT", make_candles(200))
        self.assertIsNotNone(scanner.analyze_symbol(self.conn, "REALUSDT", None, model, 1)["probs"])
        # and price-only charts are never used for training
        self.assertFalse([r for r in learning.build_dataset(self.conn, min_candles=100) if r[1] == "FLATUSDT"])
        self.assertTrue([r for r in learning.build_dataset(self.conn, min_candles=100) if r[1] == "REALUSDT"])


class TestSmallCoinScanning(Base):
    def test_monitor_scans_small_coins_with_full_predictions(self):
        from app import learning
        c = market.Client(fetch=fake_fetch_factory(), min_interval=0)
        mon = monitor.Monitor(self.db_path, c)
        mon.ticker_cycle(self.conn)
        for s in ("BTCUSDT", "ETHUSDT"):                                  # an approved model so predictions are made
            market.store_candles(self.conn, s, make_candles(900, seed=len(s) + 3, vol=0.012))
        learning.approve(self.conn, learning.train_candidate(self.conn, epochs=2)["id"])
        mon.tier2_cycle(self.conn)
        for sym in ("KCONLYUSDT", "MEXONLYUSDT"):
            self.assertGreater(self.conn.execute("SELECT COUNT(*) FROM candles WHERE symbol=?", (sym,)).fetchone()[0], 200, sym)
            sc = self.conn.execute("SELECT p_up FROM scores WHERE symbol=?", (sym,)).fetchone()
            self.assertIsNotNone(sc, sym)
            self.assertIsNotNone(sc["p_up"], sym + " should get probabilities")
            self.assertNotIn(sym, market.live_set(self.conn))
        self.assertIn("NOFEEDUSDT", market.live_set(self.conn))          # truly feedless coin falls back to the live chart
        self.assertIsNone(self.conn.execute("SELECT p_up FROM scores WHERE symbol='NOFEEDUSDT'").fetchone()
                          and self.conn.execute("SELECT p_up FROM scores WHERE symbol='NOFEEDUSDT'").fetchone()["p_up"])

    def test_small_coins_rotate(self):
        c = market.Client(fetch=fake_fetch_factory(), min_interval=0)
        mon = monitor.Monitor(self.db_path, c)
        mon.ticker_cycle(self.conn)
        from app import config
        old = config.SMALL_PER_CYCLE
        config.SMALL_PER_CYCLE = 1
        try:
            seen = set()
            for _ in range(4):
                seen |= {s for s in mon.pick_coins(self.conn) if s in ("KCONLYUSDT", "MEXONLYUSDT")}
            self.assertEqual(seen, {"KCONLYUSDT", "MEXONLYUSDT"})
        finally:
            config.SMALL_PER_CYCLE = old


class TestMisc(Base):
    def test_assistant_commands(self):
        self.assertIn("top", assistant.reply(self.conn, "help"))
        self.assertIn("No scan data", assistant.reply(self.conn, "top"))
        self.assertIn("No open positions", assistant.reply(self.conn, "my positions"))
        self.assertIn("No judged", assistant.reply(self.conn, "accuracy"))
        self.assertIn("Brain", assistant.reply(self.conn, "write me a python loop"))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM chat_messages").fetchone()[0], 10)

    def test_backup_restore_roundtrip(self):
        from app import db
        db.set_setting(self.conn, "k", "before")
        f = backup.backup(self.db_path)
        db.set_setting(self.conn, "k", "after")
        self.conn.close()
        backup.restore(f, self.db_path)
        self.conn = db.connect(self.db_path)
        self.assertEqual(db.get_setting(self.conn, "k"), "before")
        bad = f + ".bad"
        with open(bad, "wb") as fh:
            fh.write(b"not a database")
        with self.assertRaises(Exception):
            backup.restore(bad, self.db_path)

    def test_hardware_report(self):
        r = hwcheck.check()
        self.assertIn("recommendation", r)
        self.assertIn("Verdict", hwcheck.report())

    def test_monitor_cycles_with_fake_exchange(self):
        c = market.Client(fetch=fake_fetch_factory(), min_interval=0)
        m = monitor.Monitor(self.db_path, c)
        m.ticker_cycle(self.conn)
        self.assertGreater(self.conn.execute("SELECT COUNT(*) FROM market_latest").fetchone()[0], 2)
        m.tier2_cycle(self.conn)
        self.assertGreater(self.conn.execute("SELECT COUNT(*) FROM candles").fetchone()[0], 100)
        sc = self.conn.execute("SELECT * FROM scores WHERE symbol='BTCUSDT'").fetchone()
        self.assertIsNotNone(sc)
        self.assertIsNone(sc["p_up"])            # no approved model, so no probabilities invented
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM predictions").fetchone()[0], 0)

    def test_monitor_makes_predictions_only_with_approved_model(self):
        c = market.Client(fetch=fake_fetch_factory(), min_interval=0)
        m = monitor.Monitor(self.db_path, c)
        m.ticker_cycle(self.conn)
        m.tier2_cycle(self.conn)
        for s in ("BTCUSDT", "ETHUSDT"):
            market.store_candles(self.conn, s, make_candles(900, seed=len(s), vol=0.012))
        mid = learning.train_candidate(self.conn, epochs=2)["id"]
        learning.approve(self.conn, mid)
        m.tier2_cycle(self.conn)
        srcs = {r[0] for r in self.conn.execute("SELECT DISTINCT source FROM predictions")}
        self.assertEqual(srcs, {"model", "baseline", "flow"})          # flow = model + order book + momentum, judged separately
        fl = self.conn.execute("SELECT reasons,p_up,p_down,p_expired FROM predictions WHERE source='flow' LIMIT 1").fetchone()
        self.assertIn("flow:", fl["reasons"])
        self.assertAlmostEqual(fl["p_up"] + fl["p_down"] + fl["p_expired"], 1.0)
        sc = self.conn.execute("SELECT p_up,p_down,p_expired FROM scores WHERE symbol='BTCUSDT'").fetchone()
        self.assertAlmostEqual(sum(sc), 1.0)

    def test_stale_candles_are_never_scored(self):
        from app import scanner
        old = make_candles(200, end_ts=int(time.time()) - 6 * 3600)
        market.store_candles(self.conn, "OLDUSDT", old)
        self.assertIsNone(scanner.analyze_symbol(self.conn, "OLDUSDT"))
        market.store_candles(self.conn, "NEWUSDT", make_candles(200))
        self.assertIsNotNone(scanner.analyze_symbol(self.conn, "NEWUSDT"))

    def test_guard_cycle_updates_price_and_alerts(self):
        from app import paper
        c = market.Client(fetch=fake_fetch_factory(), min_interval=0)
        m = monitor.Monitor(self.db_path, c)
        m.ticker_cycle(self.conn)
        paper.open_position(self.conn, "ETHUSDT", 52.0, 1)
        m.guard_cycle(self.conn)            # CoinDCX fake price is 50 -> about -3.8%, below the 2% stop
        self.assertEqual(self.conn.execute("SELECT level FROM paper_positions").fetchone()[0], "STOP")
        self.assertTrue(self.conn.execute("SELECT 1 FROM alerts WHERE title LIKE '%STOP HIT%'").fetchone())

    def test_diagnose_reports(self):
        from app import diagnose
        res = diagnose.run(market.Client(fetch=fake_fetch_factory(), min_interval=0))
        names = [r["name"] for r in res]
        self.assertIn("Binance candles", names)
        self.assertTrue(next(r for r in res if r["name"] == "Binance candles")["ok"])
        self.assertIn("RECOMMENDED", diagnose.report(res))
        bad = diagnose.run(market.Client(fetch=fake_fetch_factory(binance_down_hosts=tuple(market.Client.BINANCE_HOSTS)), min_interval=0))
        self.assertIn("coindcx", diagnose.report(bad).lower())

    def test_monitor_survives_exchange_down(self):
        def down(url, timeout=10):
            raise IOError("no internet")
        m = monitor.Monitor(self.db_path, market.Client(fetch=down, min_interval=0))
        m.client.get_json = lambda *a, **k: (_ for _ in ()).throw(market.ApiError("down"))
        with self.assertRaises(market.ApiError):
            m.ticker_cycle(self.conn)               # the thread runner catches this; the app keeps going
        m.status = {}


if __name__ == "__main__":
    unittest.main()


class TestSafe500(TestServer):
    def test_an_unexpected_server_error_never_leaks_the_raw_exception(self):
        orig = server.GET["/api/health"]
        server.GET["/api/health"] = lambda conn, qs, app: 1 / 0          # force a genuine, unexpected crash
        try:
            status, body = self.req("/api/health")
        finally:
            server.GET["/api/health"] = orig
        self.assertEqual(status, 500)
        self.assertNotIn("division", body["error"])
        self.assertNotIn("/api/health", body["error"])                  # no path/internals leaked to the client
        self.assertIn("id ", body["error"])
        row = self.conn.execute("SELECT detail FROM data_issues WHERE source='server' ORDER BY id DESC LIMIT 1").fetchone()
        self.assertIsNotNone(row)
        self.assertIn("division by zero", row["detail"])                # the real detail IS kept, just server-side only


class TestTelegramTokenEncrypted(TestServer):
    def test_telegram_token_is_never_stored_in_plain_text(self):
        from app import db, secrets_store
        status, out = self.req("/api/prefs", {"tg_token": "123456:ABC-secret-bot-token", "tg_chat": "999"}, {"X-NAXIS": "1"})
        self.assertEqual(status, 200)
        stored = db.get_setting(self.conn, "tg_token", "")
        self.assertNotIn("ABC-secret-bot-token", stored)
        self.assertTrue(stored.startswith(secrets_store.PREFIX))
        self.assertTrue(out["tg_has_token"])
        self.assertNotIn("tg_token", out)                                      # never sent back to the browser either

    def test_a_token_saved_before_encryption_existed_still_works(self):
        from app import db, telegram
        db.set_setting(self.conn, "tg_token", "legacy-plaintext-token")        # simulates an older install's data
        db.set_setting(self.conn, "tg_chat", "999")
        self.assertTrue(telegram.configured(self.conn))
        self.assertEqual(telegram._token(self.conn), "legacy-plaintext-token")
