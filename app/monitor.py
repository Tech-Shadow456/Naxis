"""Background monitoring in gentle tiers. Starts only when you run the app. Each job is isolated: one failing never stops the others."""
import logging
import os
import threading
import time

from . import alarms, backup, config, currency, db, evaluator, flow, learning, market, momentum, news, paper, orderbook, scanner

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
            alarms.check(conn, {r["symbol"]: r["price"] for r in rows if r["price"] > 0}, now)    # your price alarms, rising or falling
        except Exception as e:
            log.warning("alarms failed: %s", e)
            db.add_issue(conn, "alarms", e)
        paper.guard_check(conn, {r["symbol"]: r["price"] for r in rows})

    def pick_coins(self, conn):
        """Big liquid coins + watchlist + positions every minute; small coins in rotation (a few per minute)."""
        big = tier2_symbols(conn)
        small = [s for s in market.small_symbols(conn, config.SMALL_N, exclude=set(big))]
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
                fprobs, fnotes = flow.adjust(res["probs"], an, self.momentum.gains(res["symbol"]))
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
        conn.execute("DELETE FROM alerts WHERE kind='momentum' AND ts<?", (now - 7 * 86400,))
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
                ("maintenance", self.maintenance_cycle, 3600, 120)]
        for name, fn, iv, delay in jobs:
            t = threading.Thread(target=self._run, args=(name, fn, iv, delay), name=name, daemon=True)
            t.start()
            self.threads.append(t)

    def shutdown(self):
        self.stop.set()
        for t in self.threads:
            t.join(timeout=5)
