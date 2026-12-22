"""Command line for NAXIS.   python -m app.cli help"""
import logging
import logging.handlers
import os
import sys

from . import backup, config, db, diagnose, hwcheck, learning, market, news

HELP = """NAXIS commands (run from the NAXIS folder):
  python -m app.cli init                create the database
  python -m app.cli hardware            check if this PC can run the Brain
  python -m app.cli diagnose            test every live data source and say which one to use
  python -m app.cli source              show data sources;  source prices|candles coindcx|binance  to change
  python -m app.cli coin SYMBOL         explain why a coin has (or lacks) a chart, e.g. coin QUSDT
  python -m app.cli coin SYMBOL         show everything NAXIS knows about one coin (for example QUSDT)
  python -m app.cli backfill [N]        download real recent candles for the N most liquid coins (default 50) + every other liquid-enough small coin
  python -m app.cli news                download news once
  python -m app.cli train               train candidate models and compare them with the baseline (takes minutes)
  python -m app.cli models              list models and experiments
  python -m app.cli approve ID          approve a candidate model (human decision)
  python -m app.cli reject ID
  python -m app.cli rollback            go back to the previously approved model
  python -m app.cli backup              save a backup now
  python -m app.cli restore FILE        restore a backup (stop NAXIS first)
  python -m app.cli benchmark [model]   measure Brain speed (needs Ollama running)
  python -m app.cli run [--no-monitor]  start NAXIS and open http://127.0.0.1:8000
"""


def setup_logging():
    os.makedirs(config.LOG_DIR, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(os.path.join(config.LOG_DIR, "naxis.log"), maxBytes=1_000_000, backupCount=3)
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    lg = logging.getLogger("naxis")
    lg.setLevel(logging.INFO)
    lg.addHandler(h)


def cmd_backfill(n):
    import time
    conn = db.init_db()
    c = market.client_from_settings(conn)
    print(f"Live prices from {c.price_source}, candles from {c.candle_source}.")
    c.load_pairs()
    rows, bad = c.tickers()
    market.store_tickers(conn, rows)
    syms = market.liquid_symbols(conn, n)
    syms += market.small_symbols(conn, exclude=set(syms))      # every other liquid-enough coin too (Binance, KuCoin, MEXC feeds), not a capped subset
    print(f"{len(rows)} pairs found via {c.last_price_source} ({bad} invalid skipped). "
          f"Downloading candles for {len(syms)} coins (liquid + small).")
    ok, last_err = 0, None
    for i, s in enumerate(syms, 1):
        got = None
        for lim in (1000, 500, 200):
            try:
                got, feed = c.candles_any(s, "5m", lim)
                break
            except Exception as e:
                last_err = e
        if got:
            age = int(time.time() - got[-1][0])
            if age > 1800:
                print(f"  {i}/{len(syms)} {s}: SKIPPED, newest candle is {age // 3600}h old (stale feed)")
                continue
            market.store_candles(conn, s, got)
            ok += 1
            print(f"  {i}/{len(syms)} {s}: {len(got)} candles from {feed}, newest {age}s old")
        else:
            print(f"  {i}/{len(syms)} {s}: no feed has it ({str(last_err)[:90]}); NAXIS will build its chart from live prices")
            market.add_live(conn, s)
    if ok == 0:
        print("\nNothing saved. Run:  python3 -m app.cli diagnose   and send the output to Claude.")
    else:
        print(f"Done. {ok} coins saved. Next: python3 -m app.cli train")
        from . import agent
        r = agent.bootstrap(conn)
        if r.get("done"):
            print(f"NAXIS Trader: replayed this saved history into {r['done']} judged observations across {r['coins']} coins, "
                  f"so it can start looking for rules now instead of waiting weeks. Run:  python3 -m app.cli run")


def show_train(res):
    for r in res:
        print(f"\n=== {r['name']} ===\n{r['verdict']}")
        if r["result"]["ok"]:
            m = r["result"]["metrics"]
            print(f"model id {r['result']['id']}: trained on {m['n_train']} rows, tested on {m['n_test']} newer unseen rows")
            print(f"log-loss {m['logloss']:.4f} vs baseline {m['baseline_logloss']:.4f} (lower is better)")
            for t in m["thresholds"]:
                print(f"  if P(UP) >= {t['thr']:.2f}: {t['n']:5d} signals, right {t['up_precision'] * 100:4.0f}%, "
                      f"average net result {t['ev_net'] * 100:+.2f}% per trade")
            print("alert level:", m["alert_p_up"] if m["alert_p_up"] else "none (not profitable after costs, so no UP alerts)")
        else:
            print(r["result"]["reason"])


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    cmd = a[0] if a else "help"
    if cmd in ("help", "-h", "--help"):
        print(HELP)
    elif cmd == "init":
        db.init_db()
        print("Database ready at", config.DB_PATH)
    elif cmd == "hardware":
        print(hwcheck.report())
    elif cmd == "diagnose":
        print("Testing live connections (about 30 seconds) ...")
        print(diagnose.report(diagnose.run()))
    elif cmd == "coin" and len(a) > 1:
        print(diagnose.coin_report(market.Client(min_interval=0.3), a[1]))
    elif cmd == "source":
        conn = db.init_db()
        if len(a) == 3 and a[1] in ("prices", "candles") and a[2] in ("coindcx", "binance"):
            if a[1] == "candles" and db.get_setting(conn, "candle_source", "binance") != a[2]:
                conn.execute("DELETE FROM candles")      # never mix two feeds in one history
                conn.execute("DELETE FROM scores")
                conn.commit()
                print("Old candles removed so two feeds are never mixed. Run backfill again.")
            db.set_setting(conn, a[1] + "_source", a[2])
        print("prices from:", db.get_setting(conn, "price_source", "coindcx"), "| candles from:", db.get_setting(conn, "candle_source", "binance"))
    elif cmd == "backfill":
        cmd_backfill(int(a[1]) if len(a) > 1 else config.TOP_N)
    elif cmd == "news":
        conn = db.init_db()
        print("new items: %s, failed feeds: %s" % news.fetch_all(conn))
    elif cmd == "train":
        conn = db.init_db()
        print("Training on real saved history. This can take several minutes on an old PC ...")
        show_train(learning.run_experiments(conn))
        print("\nTo use a model: python -m app.cli models   then   python -m app.cli approve ID")
    elif cmd == "models":
        conn = db.init_db()
        for m in learning.list_models(conn):
            mm = m["metrics"]
            print(f"#{m['id']} {m['name']} [{m['status']}] logloss {mm.get('logloss', 0):.4f} "
                  f"baseline {mm.get('baseline_logloss', 0):.4f} alert level {mm.get('alert_p_up')}")
        print("Active model id:", db.get_setting(conn, "active_model_id", "none"))
    elif cmd in ("approve", "reject"):
        conn = db.init_db()
        (learning.approve if cmd == "approve" else learning.reject)(conn, int(a[1]))
        print(cmd, "done")
    elif cmd == "rollback":
        learning.rollback(db.init_db())
        print("rolled back")
    elif cmd == "backup":
        print("Saved", backup.backup(config.DB_PATH))
    elif cmd == "restore":
        print("Restored. Safety copy of the old database:", backup.restore(a[1]))
    elif cmd == "benchmark":
        from . import brain
        print(brain.benchmark(a[1] if len(a) > 1 else None))
    elif cmd == "run":
        from .monitor import Monitor
        from .server import make_server
        setup_logging()
        db.init_db()
        mon = None if "--no-monitor" in a else Monitor()   # data sources come from saved settings
        srv = make_server(monitor=mon)
        if mon:
            mon.start()
        print(f"NAXIS is running. Open http://{config.HOST}:{config.PORT} in Firefox. Press Ctrl+C to stop.")
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            print("\nStopping ...")
        finally:
            if mon:
                mon.shutdown()
            srv.server_close()
    else:
        print(HELP)


if __name__ == "__main__":
    main()
