"""Background monitoring in gentle tiers. Starts only when you run the app. Each job is isolated: one failing never stops the others."""
import logging
import os
import threading
import time

from . import (agent, alarms, autopaper, backup, config, context, currency, db, evaluator, events, flow, learning, market, momentum, news, orderbook, paper, risk, scan,
               scanner, setup, summary, telegram, tradebook, walls, zones, iceberg)

log = logging.getLogger("naxis")


def tier2_symbols(conn):
    syms = market.liquid_symbols(conn, config.TOP_N)
    for r in conn.execute("SELECT symbol FROM watchlist"):
        syms.append(r["symbol"])
    for r in conn.execute("SELECT DISTINCT symbol FROM paper_positions WHERE status='open'"):
        syms.append(r["symbol"])
    seen, out = set(), []
    for s in syms:
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


class Monitor:
    def __init__(self, db_path=None, client=None):
        self.db_path = db_path
        self.client = client
        self.stop = threading.Event()
        self.no_feed = {}
        self.live_state = {}
        self.small_cursor = 0
        self.status = {}
        self.threads = []
        self.momentum = momentum.Detector()
        self.tb, self.wt = tradebook.TradeBook(), walls.WallTracker()
        self.flow_cursor, self.extra_watch, self.flow_fail = 0, {}, {}
        self.live_book, self.board, self.mood = {}, [], None
        self.ice, self.dom, self.dom_trades = iceberg.IcebergWatcher(), {}, {}

    # ---- jobs -------------------------------------------------------------------------------
    def ticker_cycle(self, conn):
        rows, bad = self.client.tickers()
        if rows and bad / (len(rows) + bad) > 0.2:
            db.add_issue(conn, "ticker", f"{bad} of {len(rows) + bad} rows were invalid, e.g. " + ", ".join(self.client.last_rejected[:5]))
        now = int(time.time())
        market.store_tickers(conn, rows, now)
        live = market.live_set(conn)
        if live:
            market.update_live_candles(conn, rows, live, now, self.live_state)
        last = float(db.get_setting(conn, "last_snapshot", 0))
        if now - last >= config.SNAPSHOT_EVERY_SEC:
            liquid = set(market.liquid_symbols(conn))
            market.store_tickers(conn, [r for r in rows if r["symbol"] in liquid], now, snapshot=True)
            db.set_setting(conn, "last_snapshot", now)
        try:
            self.momentum.feed(conn, rows, now)         # your bot's rules; a failure here must never stop the price job
        except Exception as e:
            log.warning("momentum failed: %s", e)
            db.add_issue(conn, "momentum", e)
        try:
            px = {r["symbol"]: r["price"] for r in rows if r["price"] > 0}
            alarms.check(conn, px, now)                      # your price alarms, rising or falling
            autopaper.check(conn, px, now)                   # the virtual account's stops and targets
            agent.resolve(conn, px, now)                     # NAXIS Trader: judge what it observed
            agent.check_trades(conn, px, now)                # NAXIS Trader: its paper trades' stops and targets
        except Exception as e:
            log.warning("alarms failed: %s", e)
            db.add_issue(conn, "alarms", e)
        paper.guard_check(conn, {r["symbol"]: r["price"] for r in rows})

    def pick_coins(self, conn):
        """Big liquid coins + watchlist + positions every minute; small coins in rotation (a few per minute)."""
        big = tier2_symbols(conn)
        small = [s for s in market.small_symbols(conn, exclude=set(big))]   # every liquid-enough coin, not just a capped subset
        if small:
            k = self.small_cursor % len(small)
            part = (small + small)[k:k + config.SMALL_PER_CYCLE]
            self.small_cursor = k + config.SMALL_PER_CYCLE
            part = list(dict.fromkeys(part))
        else:
            part = []
        return big + part

    def tier2_cycle(self, conn):
        mid, model, meta = learning.load_active_model(conn)
        for sym in self.pick_coins(conn):
            if self.stop.is_set():
                break
            ob, an = None, None
            if time.time() - self.no_feed.get(sym, 0) >= 1800:    # coins no exchange has: retry only every 30 minutes
                try:
                    have = conn.execute("SELECT COUNT(*) FROM candles WHERE symbol=? AND interval='5m'", (sym,)).fetchone()[0]
                    rows, feed = self.client.candles_any(sym, "5m", 500 if have < 300 else 30)
                    market.store_candles(conn, sym, rows)
                    market.remove_live(conn, sym)
                    try:
                        book = self.client.book_for(sym, feed)               # one call gives the ratio AND the full analysis
                        ob = orderbook.top_ratio(book)
                        an = orderbook.analyze(book, market.inr_rate(conn) if sym.endswith("INR") else 1.0)
                    except Exception:
                        try:
                            ob = self.client.orderbook_for(sym, feed)
                        except Exception:
                            ob = None
                    if ob is not None:
                        self.momentum.ob_cache[sym] = ob
                except Exception as e:
                    self.no_feed[sym] = time.time()
                    market.add_live(conn, sym)                    # NAXIS will build this coin's chart from live prices
                    db.add_issue(conn, "nofeed:" + sym, e)
            extra = [news.news_score(conn, sym)] if meta.get("use_news") else None
            res = scanner.analyze_symbol(conn, sym, ob, model, mid, extra=extra)
            if res and model and res["probs"]:
                self.maybe_predict(conn, res, meta, mid, ob, extra, an)

    # ---- order flow: real trades, order book history, sweeps (every 10 seconds, a few coins at a time) ----------------------
    def flow_targets(self, conn, now, limit=8):
        core = [r[0] for r in conn.execute("SELECT DISTINCT symbol FROM paper_positions WHERE status='open'")]
        core += [r[0] for r in conn.execute("SELECT DISTINCT symbol FROM price_alarms WHERE status='active'")]
        core += [r[0] for r in conn.execute("SELECT DISTINCT symbol FROM momentum_signals WHERE ts>?", (now - 1800,))]
        core += [r[0] for r in conn.execute("SELECT symbol FROM watchlist")]
        self.extra_watch = {k: v for k, v in self.extra_watch.items() if v > now}
        core += list(self.extra_watch)
        core = list(dict.fromkeys(core))
        # The full tradeable universe, not just the top 30 -- this only changes how long a quiet coin's turn takes
        # to come back around (the pool is bigger), not how much work happens per 10-second tick (still `limit` coins).
        all_liquid = market.liquid_symbols(conn) + market.small_symbols(conn)
        rest = [s for s in all_liquid if s not in core]
        pick = core[:6]
        room = limit - len(pick)
        if rest and room > 0:
            for i in range(room):
                pick.append(rest[(self.flow_cursor + i) % len(rest)])
            self.flow_cursor = (self.flow_cursor + room) % max(1, len(rest))
        return list(dict.fromkeys(pick)), set(core)

    def flow_one(self, conn, sym, now, core=True):
        rate = market.inr_rate(conn) if sym.endswith("INR") else 1.0
        trades = self.client.trades_for(sym)
        res = self.tb.ingest(conn, sym, trades, 1.0 / rate, now)
        book = self.client.book_for(sym)
        an = orderbook.analyze(book, rate)
        self.momentum.ob_cache[sym] = orderbook.top_ratio(book)
        self.live_book[sym] = (now, an)
        for e in self.wt.update(conn, sym, an, now):
            word = "pulled away (likely fake)" if e["kind"] == "pulled" else "eaten by traders (real)"
            txt = f"{'Sell' if e['side'] == 'ask' else 'Buy'} wall of {e['value']:,.0f} at {e['price']:.6g} {word}"
            events.add(conn, sym, "wall", txt, "info", ref=f"wall:{sym}:{now}:{e['side']}")
            if e["kind"] == "pulled" and core:
                db.add_alert(conn, "medium", "wall", sym, f"🧱 {sym}: wall pulled", txt + ". Fake walls are used to push traders around: be careful trusting the order book.", ref=f"wallal:{sym}:{now // 60}:{e['side']}")
        self.wt.snapshot(conn, sym, an, now)
        if an.get("ok"):
            from collections import deque
            snap = {"ts": now, "mid": an["mid"], "b": [[l["price"], l["qty"]] for l in an["bids"][:20]], "a": [[l["price"], l["qty"]] for l in an["asks"][:20]]}
            self.dom.setdefault(sym, deque(maxlen=120)).append(snap)
            dt = self.dom_trades.setdefault(sym, deque(maxlen=600))
            for t in res["trades"]:
                dt.append([t["ts"], t["price"], t["qty"], t["side"]])
            for ic in self.ice.update(sym, snap, res["trades"], now, 1.0 / rate):
                who = "buyer" if ic["side"] == "bid" else "seller"
                txt = (f"Hidden {who} at {ic['price']:.6g}: {ic['usd']:,.0f} USD traded into a level that never showed more than {ic['visible_max'] * (1.0 / rate):,.0f} USD, "
                       f"{ic['hits']} hits, and it still holds")
                events.add(conn, sym, "iceberg", txt, "info", ref=f"ice:{sym}:{ic['side']}:{int(ic['price'] * 1e6)}:{now // 600}")
                db.add_alert(conn, "medium", "iceberg", sym, f"🧊 {sym}: hidden {who} (iceberg)", txt + ". A clue about big players, not a signal on its own.", ref=f"iceal:{sym}:{ic['side']}:{int(ic['price'] * 1e6)}:{now // 600}")
        for L in res["large"]:
            txt = f"Large {L['side'].upper()} {L['usd']:,.0f} USD at {L['price']:.6g}"
            events.add(conn, sym, "largetrade", txt, "info", ref=f"big:{sym}:{int(L['ts'])}:{L['side']}")
            if core or L["usd"] >= 50000:
                db.add_alert(conn, "medium", "largetrade", sym, f"🐋 {sym}: large {L['side']}", txt + ". One big trade is not a trend, check the volume delta.", ref=f"bigal:{sym}:{int(L['ts'])}:{L['side']}")
        rows = [tuple(r) for r in conn.execute("SELECT ts,open,high,low,close,volume FROM candles WHERE symbol=? AND interval='5m' ORDER BY ts DESC LIMIT 320", (sym,)).fetchall()[::-1]]
        if len(rows) >= 60:
            for s in zones.analyze(rows, now)["sweeps"]:
                if now - s["ts"] > 900:
                    continue
                txt = (f"Lows at {s['level']:.6g} ({s['label']}) swept and reclaimed: buyers stepped in" if s["side"] == "bull" else f"Highs at {s['level']:.6g} ({s['label']}) swept and rejected: sellers stepped in") + (" on a volume spike" if s["volume_spike"] else "")
                key = f"sweep:{sym}:{s['ts']}:{s['side']}"
                if events.add(conn, sym, "sweep", txt, "info", ref=key) and core:
                    db.add_alert(conn, "medium", "sweep", sym, f"{'🧲' if s['side'] == 'bull' else '🪤'} {sym}: {'bullish' if s['side'] == 'bull' else 'bearish'} sweep", txt + ". A sweep is a clue, not a signal: check the setup score.", ref=key)
        return an

    def flow_cycle(self, conn):
        now = int(time.time())
        try:
            telegram.pump(conn)
        except Exception as e:
            db.add_issue(conn, "telegram", e)
        pick, core = self.flow_targets(conn, now)
        for sym in pick:
            if now - self.flow_fail.get(sym, 0) < 900:
                continue
            try:
                self.flow_one(conn, sym, now, sym in core)
            except Exception as e:
                self.flow_fail[sym] = now
                log.info("order flow skipped %s: %s", sym, e)

    # ---- the slower brain: mood, setup board, scanner, summary, guard (every minute) ----------------------------------------
    def insight_cycle(self, conn):
        now = int(time.time())
        self.mood = context.mood(conn, now)
        full = setup.board(conn, self.momentum, 25, now, full=True)
        self.board = sorted(({"symbol": a["symbol"], "price": a["price"], "score": a["score"], "light": a["light"],
                              "why": next((c["text"] for c in sorted(a["checks"], key=lambda c: -c["points"]) if c["state"] == "ok"), ""),
                              "risk": next((c["text"] for c in a["checks"] if c["state"] == "bad"), ""), "plan": a["plan"]} for a in full), key=lambda x: -x["score"])
        try:
            agent.cycle(conn, full, now)                     # NAXIS Trader observes and paper-trades
        except Exception as e:
            db.add_issue(conn, "agent", e)
        st = autopaper.settings(conn)
        if st["on"] and st["source"] in ("setups", "both"):
            for b in self.board:
                if b["light"] == "go":
                    autopaper.on_signal(conn, b["symbol"], b["price"], "setups", now)
        scan.run_alerts(conn, self.momentum, now)
        summary.maybe_send(conn, now)
        risk.check_alert(conn, now)

    def agent_learn_cycle(self, conn):
        agent.bootstrap(conn)        # no-op after the first run; safety net for installs that backfilled before this existed
        agent.learn(conn)

    def maybe_predict(self, conn, res, meta, mid, ob, extra, an=None):
        row = conn.execute("SELECT MAX(ts) FROM predictions WHERE symbol=? AND source='model'", (res["symbol"],)).fetchone()
        if time.time() - (row[0] or 0) < config.PRED_EVERY_SEC:
            return
        from .predictor import predict
        f = res["features"] + list(extra or [])
        why = scanner.reasons(res["features"], ob, (extra or [0.0])[0])
        scanner.record_prediction(conn, res, "model", mid, res["probs"], why)
        scanner.record_prediction(conn, res, "baseline", mid, predict(meta["baseline"], f), ["baseline: past average rates only"])
        if an and an.get("ok"):
            try:                                   # model + order book + momentum, judged separately so you can see if it adds skill
                d5 = tradebook.delta(conn, res["symbol"], 5)
                d5["fake"] = walls.fake_wall_count(conn, res["symbol"], 3)
                fprobs, fnotes = flow.adjust(res["probs"], an, self.momentum.gains(res["symbol"]), d5)
                scanner.record_prediction(conn, res, "flow", mid, fprobs, why + ["flow: " + (", ".join(fnotes) or "order book neutral")])
            except Exception as e:
                db.add_issue(conn, "flow", e)
        thr = meta.get("alert_p_up")
        if thr is not None and res["probs"][0] >= thr:
            live = conn.execute("SELECT price FROM market_latest WHERE symbol=?", (res["symbol"],)).fetchone()
            p = live["price"] if live else res["price"]        # show the CoinDCX price you would actually pay
            db.add_alert(conn, "info", "signal", res["symbol"],
                         f"{res['symbol']}: UP signal ({res['probs'][0] * 100:.0f}% chance of +4% before -2%)",
                         f"Price {currency.price_text(conn, res['symbol'], p)}. Target {currency.price_text(conn, res['symbol'], p * 1.04)}, stop {currency.price_text(conn, res['symbol'], p * 0.98)}. Net if target hit: "
                         f"{config.WIN_NET * 100:+.2f}%, if stop hit: {config.LOSS_NET * 100:+.2f}% (after fees, GST, TDS). "
                         f"Why: " + "; ".join(why), ref=f"sig:{res['symbol']}:{res['candle_ts']}")

    def news_cycle(self, conn):
        new, failed = news.fetch_all(conn)
        news.risk_alerts(conn)
        log.info("news: %s new, %s feeds failed", new, failed)

    def resolve_cycle(self, conn):
        evaluator.resolve_predictions(conn)

    def maintenance_cycle(self, conn):
        now = int(time.time())
        conn.execute("DELETE FROM market_snapshots WHERE ts<?", (now - 30 * 86400,))
        conn.execute("DELETE FROM candles WHERE ts<?", (now - 90 * 86400,))
        conn.execute("DELETE FROM data_issues WHERE ts<?", (now - 14 * 86400,))
        conn.execute("DELETE FROM momentum_signals WHERE ts<?", (now - 30 * 86400,))
        conn.execute("DELETE FROM alerts WHERE kind IN ('momentum','sweep','largetrade','wall','scanner') AND ts<?", (now - 7 * 86400,))
        tradebook.prune(conn, now); walls.prune(conn, now); events.prune(conn, now)
        conn.execute("DELETE FROM agent_obs WHERE ts<?", (now - 21 * 86400,))
        conn.commit()
        if now - float(db.get_setting(conn, "last_backup", 0)) > 86400:
            backup.backup(self.db_path or config.DB_PATH)
            db.set_setting(conn, "last_backup", now)

    # ---- thread runner --------------------------------------------------------------------------
    def _run(self, name, fn, interval, first_delay=0):
        conn = db.connect(self.db_path)
        self.stop.wait(first_delay)
        while not self.stop.is_set():
            t0 = time.time()
            try:
                fn(conn)
                self.status[name] = {"ok": True, "ts": int(time.time()), "error": None, "ms": int((time.time() - t0) * 1000)}
            except Exception as e:
                log.warning("%s failed: %s", name, e)
                self.status[name] = {"ok": False, "ts": int(time.time()), "error": str(e)[:200], "ms": 0}
                try:
                    db.add_issue(conn, name, e)
                except Exception:
                    pass
            wait = interval(conn) if callable(interval) else interval
            self.stop.wait(wait)
        conn.close()

    def guard_cycle(self, conn):
        """Every 5 seconds: price check for the coins you hold, then the stop-loss guard."""
        syms = [r[0] for r in conn.execute("SELECT DISTINCT symbol FROM paper_positions WHERE status='open'")]
        if not syms:
            return
        prices = self.client.prices_for(syms)
        now = int(time.time())
        for s, p in prices.items():
            conn.execute("UPDATE market_latest SET price=?, ts=? WHERE symbol=?", (p, now, s))
        conn.commit()
        paper.guard_check(conn, prices)

    def start(self):
        if self.client is None:
            c = db.connect(self.db_path)
            self.client = market.client_from_settings(c)
            c.close()
        self.client.load_pairs()

        jobs = [("ticker", self.ticker_cycle, config.TICKER_SEC_IDLE, 0),
                ("guard", self.guard_cycle, config.TICKER_SEC_POSITIONS, 3),
                ("tier2", self.tier2_cycle, config.TIER2_SEC, 20),
                ("news", self.news_cycle, config.NEWS_SEC, 5), ("resolve", self.resolve_cycle, config.RESOLVE_SEC, 60),
                ("flow", self.flow_cycle, 10, 25), ("insight", self.insight_cycle, 60, 45), ("agent_learn", self.agent_learn_cycle, 3600, 300),
                ("maintenance", self.maintenance_cycle, 3600, 120)]
        for name, fn, iv, delay in jobs:
            t = threading.Thread(target=self._run, args=(name, fn, iv, delay), name=name, daemon=True)
            t.start()
            self.threads.append(t)

    def shutdown(self):
        self.stop.set()
        for t in self.threads:
            t.join(timeout=5)
