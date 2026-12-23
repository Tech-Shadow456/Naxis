"""The dashboard server. Plain Python, listens on this PC only (127.0.0.1)."""
import json
import mimetypes
import os
import threading
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import agent, alarms, notif, autopaper, backtest, calib, context, events, journal, license, risk, scan, secrets_store, setup, summary as summary_mod, telegram, tradebook, walls, zones, tax, assistant, backup, brain, config, currency, db, evaluator, gemini, learning, market, momentum, news, orderbook, paper, scanner
from .indicators import rsi as rsi_fn, sma, ema_series, vwap_series, atr_series, macd_series, boll_series


def rsi_series(c):
    return [None if i < 14 else rsi_fn(c[:i + 1]) for i in range(len(c))]


def sma_series(c, n):
    return [None if i < n - 1 else sum(c[i - n + 1:i + 1]) / n for i in range(len(c))]


def rss_mb():
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS"):
                    return round(int(line.split()[1]) / 1024, 1)
    except Exception:
        pass
    return None


# ---------------------------------------------------------------- GET handlers
def api_health(conn, qs, app):
    last = conn.execute("SELECT MAX(ts) FROM market_latest").fetchone()[0]
    mid, _, meta = learning.load_active_model(conn)
    return {"counts": db.table_counts(conn), "jobs": app.monitor.status if app.monitor else {},
            "monitor_running": bool(app.monitor), "data_age_sec": (int(time.time()) - last) if last else None,
            "rejected_rows": app.monitor.client.rejected if app.monitor else 0,
            "issues": [dict(r) for r in conn.execute("SELECT ts,source,detail FROM data_issues ORDER BY id DESC LIMIT 10")],
            "db_mb": round(os.path.getsize(app.db_path) / 1e6, 2) if os.path.exists(app.db_path) else 0,
            "memory_mb": rss_mb(), "brain": brain.status(), "active_model": mid, "alert_p_up": meta.get("alert_p_up"),
            "train": app.train, "time": int(time.time())}


def spark_of(det, sym):
    h = det.hist.get(sym)
    if not h or len(h) < 4:
        return None
    try:
        pts = [p for _, p in list(h)]
    except RuntimeError:                       # the price thread changed it while we copied: skip this coin this time
        return None
    return pts[::-1][::4][::-1][-21:]


def aggregate(rows, sec):
    """Builds bigger candles (for example 1 hour) out of smaller saved ones."""
    out = {}
    for ts, o, h, l, c, v in rows:
        b = ts // sec * sec
        if b not in out:
            out[b] = [b, o, h, l, c, v]
        else:
            x = out[b]
            x[2], x[3], x[4], x[5] = max(x[2], h), min(x[3], l), c, x[5] + v
    return [tuple(out[k]) for k in sorted(out)]


def chart_block(rows, tf="5m"):
    """Candles plus every indicator the chart can show, lined up with the candles."""
    closes = [r[4] for r in rows]
    ts_, hs, ls, vs = [r[0] for r in rows], [r[2] for r in rows], [r[3] for r in rows], [r[5] for r in rows]
    macd_l, macd_s, macd_h = macd_series(closes)
    bb_up, bb_lo = boll_series(closes)
    n = len(rows)
    ind = {"ema9": ema_series(closes, 9), "ema21": ema_series(closes, 21), "ema50": ema_series(closes, 50),
           "vwap": vwap_series(ts_, hs, ls, closes, vs) if rows and tf not in ("1d", "1w") else [None] * n,
           "atr": atr_series(hs, ls, closes) if rows else [], "macd": macd_l, "macd_signal": macd_s, "macd_hist": macd_h,
           "bb_up": bb_up, "bb_lo": bb_lo, "has_volume": any(v > 0 for v in vs)}
    return {"candles": [list(r) for r in rows], "rsi": rsi_series(closes), "ind": ind}


def api_chart(conn, qs, app):
    sym = (qs.get("symbol", [""])[0]).upper()
    tf = (qs.get("tf", ["5m"])[0] or "5m").lower()
    if tf not in market.TF_SEC:
        return {"error": "unknown time frame"}
    sec, note, feed, rows = market.TF_SEC[tf], None, None, None
    mon = getattr(app, "monitor", None)
    if tf == "5m":
        note = ensure_candles(conn, app, sym)
        rows = conn.execute("SELECT ts,open,high,low,close,volume FROM candles WHERE symbol=? AND interval='5m' "
                            "ORDER BY ts DESC LIMIT 300", (sym,)).fetchall()[::-1]
    else:
        cache = app.__dict__.setdefault("chart_cache", {})
        hit = cache.get((sym, tf))
        ttl = 15 if sec <= 900 else 60 if sec <= 14400 else 300
        if hit and time.time() - hit[0] < ttl:
            rows, feed = hit[1], hit[2]
        else:
            err = None
            if mon and getattr(mon, "client", None):
                try:
                    rows, feed = mon.client.candles_tf(sym, tf, 200 if tf == "1w" else 300)
                    cache[(sym, tf)] = (time.time(), rows, feed)
                except Exception as e:
                    err = str(e)[:100]
            if rows is None:
                base = conn.execute("SELECT ts,open,high,low,close,volume FROM candles WHERE symbol=? AND interval='5m' "
                                    "ORDER BY ts DESC LIMIT 4000", (sym,)).fetchall()[::-1]
                if tf != "1m" and base:
                    rows = aggregate([tuple(r) for r in base], sec)[-300:]
                    note = "Built from your saved 5-minute candles" + (f" (exchange said: {err})" if err else "")
                else:
                    return {"tf": tf, "candles": [], "rsi": [], "ind": chart_block([], tf)["ind"], "feed": None,
                            "note": f"No {tf} candles are available for this coin right now" + (f" ({err})" if err else "") + ".",
                            "interval_sec": sec}
    out = chart_block(rows, tf)
    out.update({"tf": tf, "note": note, "feed": feed, "interval_sec": sec})
    return out


def api_alarms(conn, qs, app):
    return alarms.listing(conn, (qs.get("symbol", [""])[0]) or None)


def post_alarm_add(conn, body, app):
    return alarms.add(conn, str(body.get("symbol", "")), body.get("price") or 1, str(body.get("direction", "auto")), str(body.get("note", "")),
                      str(body.get("kind", "level")), body.get("param"))


def post_alarm_clear(conn, body, app):
    alarms.clear_history(conn)
    return {"ok": True}


def post_alarm_delete(conn, body, app):
    alarms.remove(conn, body.get("id"))
    return {"ok": True}


def api_tax(conn, qs, app):
    return tax.report(conn, (qs.get("fy", [""])[0]) or None)


def post_tax_settings(conn, body, app):
    return {"settings": tax.save_settings(conn, body)}


def _det(app):
    return getattr(getattr(app, "monitor", None), "momentum", None)


def api_zones(conn, qs, app):
    sym = (qs.get("symbol", [""])[0]).upper()
    rows = [tuple(r) for r in conn.execute("SELECT ts,open,high,low,close,volume FROM candles WHERE symbol=? AND interval='5m' ORDER BY ts DESC LIMIT 400", (sym,)).fetchall()[::-1]]
    if len(rows) < 40:
        return {"zones": [], "sweeps": [], "note": "Not enough candles yet for liquidity zones."}
    return zones.analyze(rows, int(time.time()))


def api_flow(conn, qs, app):
    sym = (qs.get("symbol", [""])[0]).upper()
    mon, now, note = getattr(app, "monitor", None), int(time.time()), None
    if mon and getattr(mon, "client", None):
        mon.extra_watch[sym] = now + 900                                   # keep watching this coin while you look at it
        have = conn.execute("SELECT MAX(minute) FROM trade_flow WHERE symbol=?", (sym,)).fetchone()[0]
        if not have or now - have > 120:
            try:
                mon.flow_one(conn, sym, now, True)
            except Exception as e:
                note = f"Trade data is not available for this coin right now ({str(e)[:80]})."
    elif not mon:
        note = "Order flow needs NAXIS running with its live connection."
    ev = lambda kind, n: [dict(r) for r in conn.execute("SELECT ts,text,ref FROM events WHERE symbol=? AND kind=? ORDER BY id DESC LIMIT ?", (sym, kind, n))]
    book = (getattr(mon, "live_book", {}) or {}).get(sym) if mon else None
    an = book[1] if book and book[1].get("ok") else None
    return {"symbol": sym, "note": note, "d5": tradebook.delta(conn, sym, 5, now), "d15": tradebook.delta(conn, sym, 15, now), "d60": tradebook.delta(conn, sym, 60, now),
            "cvd": tradebook.cvd_series(conn, sym, 120, now), "candle_delta": tradebook.candle_delta(conn, sym, 300, 48, now), "large": ev("largetrade", 12), "wall_events": ev("wall", 12),
            "fake_walls_3h": walls.fake_wall_count(conn, sym, 3, now),
            "book": {"verdict": an["verdict"], "buy_share": an["buy_share"], "liquidity": an["liquidity"], "spread": an["spread_pct"], "age": now - book[0]} if an else None}


def api_setup(conn, qs, app):
    return setup.assess(conn, (qs.get("symbol", [""])[0]).upper(), _det(app))


def api_setups(conn, qs, app):
    mon = getattr(app, "monitor", None)
    board = getattr(mon, "board", None) if mon else None
    return {"rows": board or setup.board(conn, _det(app), 20), "mood": context.mood(conn)}


def api_context(conn, qs, app):
    return context.mood(conn)


def api_guard(conn, qs, app):
    return risk.status(conn)


def post_guard(conn, body, app):
    risk.save_settings(conn, body)
    return risk.status(conn)


def api_journal(conn, qs, app):
    return journal.stats(conn)


def post_journal(conn, body, app):
    journal.set_entry(conn, body["id"], str(body.get("tag", "")), str(body.get("note", "")), body.get("rating"))
    return {"ok": True}


def api_calibration(conn, qs, app):
    return calib.calibration(conn, (qs.get("source", ["model"])[0]) or "model")


def api_scan(conn, qs, app):
    import json as _json
    try:
        conds = _json.loads((qs.get("conds", ["[]"])[0]) or "[]")
    except ValueError:
        raise ValueError("Could not read the filter")
    return {"rows": scan.matches(conn, conds, _det(app)), "fields": scan.FIELDS}


def api_filters(conn, qs, app):
    return {"rows": scan.listing(conn), "fields": scan.FIELDS}


def post_filter_add(conn, body, app):
    return {"id": scan.save(conn, str(body.get("name", "")), body.get("conds") or [], bool(body.get("alert")))}


def post_filter_delete(conn, body, app):
    scan.delete(conn, body["id"])
    return {"ok": True}


def post_filter_alert(conn, body, app):
    scan.toggle_alert(conn, body["id"], bool(body.get("on")))
    return {"ok": True}


def api_backtest(conn, qs, app):
    g = lambda k, d: (qs.get(k, [d])[0]) or d
    return backtest.run(conn, g("strategy", "momentum"), {"gain": float(g("gain", 2)), "window": int(g("window", 5))}, int(g("coins", 30)))


def api_auto(conn, qs, app):
    return autopaper.summary(conn)


def post_auto(conn, body, app):
    autopaper.save_settings(conn, body)
    return autopaper.summary(conn)


def api_events(conn, qs, app):
    kinds = [k for k in (qs.get("kinds", [""])[0]).split(",") if k]
    return {"rows": events.recent(conn, 80, kinds or None)}


PREF_KEYS = {"quiet_start": "time", "quiet_end": "time", "muted_coins": "text", "summary_time": "time", "tg_token": "text", "tg_chat": "text", "tg_kinds": "text"}


def api_prefs(conn, qs, app):
    out = {k: db.get_setting(conn, k, "") for k in PREF_KEYS if k != "tg_token"}
    out["tg_has_token"] = bool(db.get_setting(conn, "tg_token", ""))
    out["tg_error"] = db.get_setting(conn, "tg_error", "")
    out["quiet_now"] = db.in_quiet_hours(conn)
    return out


def post_prefs(conn, body, app):
    import re as _re
    for k, kind in PREF_KEYS.items():
        if k not in body:
            continue
        v = str(body[k]).strip()
        if kind == "time" and v and not _re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
            raise ValueError(f"{k} must look like 22:30")
        if k == "tg_token" and not v:
            continue                                                       # an empty token box means: keep the saved one
        db.set_setting(conn, k, secrets_store.encrypt(v[:200]) if k == "tg_token" else v[:200])
    return api_prefs(conn, {}, app)


def post_tg_test(conn, body, app):
    if not telegram.configured(conn):
        raise ValueError("Fill in the Telegram token and chat id first.")
    try:
        telegram.send(conn, "✅ NAXIS test message: Telegram is connected.")
    except Exception as e:
        raise ValueError("Telegram did not accept it: " + str(e)[:100])
    return {"ok": True}


def api_compare(conn, qs, app):
    syms = [x.strip().upper() for x in (qs.get("symbols", [""])[0]).split(",") if x.strip()][:4]
    def closes(sym):
        return {r[0]: r[1] for r in conn.execute("SELECT ts,close FROM candles WHERE symbol=? AND interval='5m' ORDER BY ts DESC LIMIT 288", (sym,))}
    btc = closes("BTCUSDT")
    out = []
    for s in syms:
        c = closes(s)
        ts = sorted(c)
        if len(ts) < 20:
            out.append({"symbol": s, "series": [], "corr_btc": None, "note": "Not enough candles"})
            continue
        base = c[ts[0]]
        series = [[t, (c[t] / base - 1) * 100] for t in ts]
        common = [t for t in ts if t in btc]
        a = [c[common[i]] / c[common[i - 1]] - 1 for i in range(1, len(common))]
        b = [btc[common[i]] / btc[common[i - 1]] - 1 for i in range(1, len(common))]
        corr = None
        if len(a) >= 20:
            ma, mb = sum(a) / len(a), sum(b) / len(b)
            va, vb = sum((x - ma) ** 2 for x in a), sum((x - mb) ** 2 for x in b)
            corr = sum((x - ma) * (y - mb) for x, y in zip(a, b)) / ((va * vb) ** 0.5) if va > 0 and vb > 0 else None
        out.append({"symbol": s, "series": series, "corr_btc": corr, "change": series[-1][1]})
    return {"rows": out}


def api_agent(conn, qs, app):
    return agent.summary(conn)


def post_agent_settings(conn, body, app):
    agent.save_settings(conn, body)
    return agent.summary(conn)


def post_agent_approve(conn, body, app):
    agent.approve(conn)
    return agent.summary(conn)


def post_agent_revoke(conn, body, app):
    agent.revoke(conn)
    return agent.summary(conn)


def post_agent_resume(conn, body, app):
    agent.resume(conn)
    return agent.summary(conn)


def post_agent_followed(conn, body, app):
    return {"id": agent.followed(conn, body["id"])}


def api_notif(conn, qs, app):
    return notif.view(conn)


def post_notif(conn, body, app):
    return notif.save(conn, body)


def post_notif_test(conn, body, app):
    db.add_alert(conn, "medium", "test", None, "🔔 NAXIS test notification", "If you see this and heard what you chose, notifications work.", ref=f"test:{int(time.time())}")
    return {"ok": True}


def api_dom(conn, qs, app):
    sym = (qs.get("symbol", [""])[0]).upper()
    mon, now, note = getattr(app, "monitor", None), int(time.time()), None
    if mon and getattr(mon, "client", None):
        mon.extra_watch[sym] = now + 900
        snaps = getattr(mon, "dom", {}).get(sym)
        if not snaps or now - snaps[-1]["ts"] > 60:
            try:
                mon.flow_one(conn, sym, now, True)
            except Exception as e:
                note = f"Order book depth is not available for this coin right now ({str(e)[:80]})."
    elif not mon:
        note = "DeepDOM needs NAXIS running with its live connection."
    snaps = list(getattr(mon, "dom", {}).get(sym, [])) if mon else []
    trades = list(getattr(mon, "dom_trades", {}).get(sym, []))[-300:] if mon else []
    ice = mon.ice.current(sym) if mon and hasattr(mon, "ice") else []
    tick = 0.0
    if snaps:
        from .iceberg import tick_of
        tick = min(tick_of(snaps[-1]["b"]), tick_of(snaps[-1]["a"]))
    profile = {}
    for ts, p, q, side in trades:
        k = round(p / tick) * tick if tick else p
        x = profile.setdefault(k, [0.0, 0.0])
        x[0 if side == "buy" else 1] += p * q
    step = max(1, len(snaps) // 90)
    return {"symbol": sym, "note": note, "snaps": snaps[::step][-90:], "trades": trades, "icebergs": ice, "tick": tick, "profile": sorted(([k, v[0], v[1]] for k, v in profile.items()))}


def api_rate(conn, qs, app):
    return {"rate": currency.rate(conn), "mode": currency.mode(conn), "buy_cost": config.BUY_COST, "sell_cost": config.SELL_COST, "source": "USDT/INR price from CoinDCX market data"}


def post_license_activate(conn, body, app):
    return license.activate(conn, str(body.get("key", "")))


def post_license_deactivate(conn, body, app):
    return license.deactivate(conn)


def post_currency(conn, body, app):
    m = str(body.get("mode", "")).upper()
    if m not in ("USD", "INR"):
        raise ValueError("mode must be USD or INR")
    db.set_setting(conn, "display_currency", m)
    return {"ok": True, "mode": m, "rate": currency.rate(conn)}


def api_orderbook(conn, qs, app):
    sym = (qs.get("symbol", [""])[0]).upper()
    mon = app.monitor
    if not mon or not mon.client or not sym:
        return {"error": "The order book needs NAXIS running with a live connection."}
    cache = app.__dict__.setdefault("book_cache", {})
    hit = cache.get(sym)
    if hit and time.time() - hit[0] < 3:
        return hit[1]
    try:
        book = mon.client.book_for(sym)
    except Exception as e:
        return {"error": f"No exchange order book is available for {sym} right now ({str(e)[:80]})."}
    an = orderbook.analyze(book, market.inr_rate(conn) if sym.endswith("INR") else 1.0)
    an["symbol"], an["feed"], an["ts"] = sym, mon.client.symbol_feed.get(sym) or mon.client.candle_source, int(time.time())
    cache[sym] = (time.time(), an)
    return an


def api_market(conn, qs, app):
    q = (qs.get("q", [""])[0] or "").upper()
    rows = conn.execute(
        "SELECT m.symbol,m.price,m.change_24h,m.volume_quote,m.bid,m.ask,s.score,s.trend,s.rsi,s.ret_1h,s.p_up,s.p_down,"
        "s.ob_ratio FROM market_latest m LEFT JOIN scores s ON s.symbol=m.symbol ORDER BY m.volume_quote DESC").fetchall()
    det = getattr(getattr(app, "monitor", None), "momentum", None)
    out = []
    for r in rows:
        if q not in r["symbol"]:
            continue
        d = dict(r)
        d["spark"] = spark_of(det, r["symbol"]) if det else None      # last ~20 minutes of price, free from the momentum watcher
        out.append(d)
    return {"rows": out, "total": len(out)}          # every coin: low-volume coins must never be cut off


LIVE_NOTE = ("No exchange offers candles for this coin, so NAXIS builds the chart from live prices. "
             "It starts now and fills in while NAXIS is running. There is no volume and no prediction for it.")


def ensure_candles(conn, app, sym):
    """Opening any coin loads its candles on demand (at most once a minute per coin)."""
    mon = app.monitor
    if not mon or not mon.client or not sym:
        return None
    n, newest = conn.execute("SELECT COUNT(*), MAX(ts) FROM candles WHERE symbol=? AND interval='5m'", (sym,)).fetchone()
    live = sym in market.live_set(conn)
    if n >= 100 and time.time() - (newest or 0) < 600 and not live:
        return None
    if time.time() - app.fetch_try.get(sym, 0) < (600 if live else 60):
        return app.fetch_note.get(sym)
    app.fetch_try[sym] = time.time()
    try:
        rows, feed = mon.client.candles_any(sym, "5m", 200)
        market.store_candles(conn, sym, rows)
        market.remove_live(conn, sym)
        try:
            ob = mon.client.orderbook_for(sym, feed)
        except Exception:
            ob = None
        mid, model, meta = learning.load_active_model(conn)
        scanner.analyze_symbol(conn, sym, ob, model, mid,
                               extra=[news.news_score(conn, sym)] if meta.get("use_news") else None)
        app.fetch_note[sym] = None
    except Exception:
        market.add_live(conn, sym)
        row = conn.execute("SELECT price FROM market_latest WHERE symbol=?", (sym,)).fetchone()
        if row:
            market.update_live_candles(conn, [{"symbol": sym, "price": row["price"]}], {sym}, state=mon.live_state)
        app.fetch_note[sym] = LIVE_NOTE if row else f"{sym} is not in the live price list right now."
    return app.fetch_note.get(sym)


def api_coin(conn, qs, app):
    sym = (qs.get("symbol", [""])[0]).upper()
    note = ensure_candles(conn, app, sym)
    cs = conn.execute("SELECT ts,open,high,low,close,volume FROM candles WHERE symbol=? AND interval='5m' "
                      "ORDER BY ts DESC LIMIT 300", (sym,)).fetchall()[::-1]
    closes = [r[4] for r in cs]
    ts_, hs, ls, vs = [r[0] for r in cs], [r[2] for r in cs], [r[3] for r in cs], [r[5] for r in cs]
    macd_l, macd_s, macd_h = macd_series(closes)
    bb_up, bb_lo = boll_series(closes)
    ind = {"ema9": ema_series(closes, 9), "ema21": ema_series(closes, 21), "ema50": ema_series(closes, 50),
           "vwap": vwap_series(ts_, hs, ls, closes, vs) if cs else [], "atr": atr_series(hs, ls, closes) if cs else [],
           "macd": macd_l, "macd_signal": macd_s, "macd_hist": macd_h, "bb_up": bb_up, "bb_lo": bb_lo,
           "has_volume": any(v > 0 for v in vs)}
    m = conn.execute("SELECT * FROM market_latest WHERE symbol=?", (sym,)).fetchone()
    sc = conn.execute("SELECT * FROM scores WHERE symbol=?", (sym,)).fetchone()
    preds = [dict(r) for r in conn.execute("SELECT * FROM predictions WHERE symbol=? ORDER BY id DESC LIMIT 6", (sym,))]
    for p in preds:
        o = conn.execute("SELECT outcome FROM prediction_outcomes WHERE prediction_id=?", (p["id"],)).fetchone()
        p["outcome"] = o[0] if o else None
    pos = [dict(r) for r in conn.execute("SELECT * FROM paper_positions WHERE symbol=? AND status='open'", (sym,))]
    return {"symbol": sym, "candle_note": note, "live_chart": sym in market.live_set(conn), "market": dict(m) if m else None, "score": dict(sc) if sc else None,
            "candles": [list(r) for r in cs], "sma9": sma_series(closes, 9), "sma21": sma_series(closes, 21),
            "rsi": rsi_series(closes), "ind": ind, "predictions": preds, "news": news.news_for_symbol(conn, sym, 8),
            "positions": pos, "watching": bool(conn.execute("SELECT 1 FROM watchlist WHERE symbol=?", (sym,)).fetchone())}


def api_positions(conn, qs, app):
    return {"rows": paper.positions_view(conn)}


def api_predictions(conn, qs, app):
    rows = [dict(r) for r in conn.execute(
        "SELECT p.id,p.ts,p.symbol,p.source,p.entry_price,p.p_up,p.p_down,p.p_expired,p.label,p.reasons,o.outcome "
        "FROM predictions p LEFT JOIN prediction_outcomes o ON o.prediction_id=p.id ORDER BY p.id DESC LIMIT 150")]
    return {"rows": rows}


def api_accuracy(conn, qs, app):
    return {"model": evaluator.accuracy_report(conn, "model"), "baseline": evaluator.accuracy_report(conn, "baseline"),
            "brain": evaluator.accuracy_report(conn, "brain"), "flow": evaluator.accuracy_report(conn, "flow"),
            "breakeven": {"win": config.WIN_NET, "loss": config.LOSS_NET, "expired": config.EXPIRED_NET}}


def api_news(conn, qs, app):
    return {"rows": news.latest_news(conn, 60)}


def api_alerts(conn, qs, app):
    where = "WHERE acked=0" if qs.get("unacked", ["0"])[0] == "1" else ""
    return {"rows": [dict(r) for r in conn.execute(f"SELECT * FROM alerts {where} ORDER BY id DESC LIMIT 60")], "sound": notif.sound_modes(conn)["phone"]}


def api_learning(conn, qs, app):
    return {"models": learning.list_models(conn), "experiments": learning.list_experiments(conn),
            "active": db.get_setting(conn, "active_model_id"), "train": app.train, "backfill": getattr(app, "backfill", {})}


def api_settings(conn, qs, app):
    return {"brain_model": brain.model_name(conn), "watchlist": [r[0] for r in conn.execute("SELECT symbol FROM watchlist")],
            "backups": sorted(os.listdir(config.BACKUP_DIR))[-10:] if os.path.isdir(config.BACKUP_DIR) else [],
            "brain": brain.status()}


def api_license(conn, qs, app):
    return license.status(conn)


def post_license_heartbeat(conn, body, app):
    return license.heartbeat(conn)


def api_gemini(conn, qs, app):
    return {"has_key": gemini.has_key(conn), "model": gemini.model_name(conn)}


def api_momentum(conn, qs, app):
    rows = [dict(r) for r in conn.execute(
        "SELECT id,ts,symbol,rule,gain,entry_price,status,outcome,risky,risk_note FROM momentum_signals ORDER BY id DESC LIMIT 60")]
    return {"settings": momentum.settings(conn), "stats": momentum.stats(conn), "risk_stats": momentum.risk_stats(conn), "recent": rows,
            "breakeven": config.BREAKEVEN_MOVE * 100}


def api_chat(conn, qs, app):
    rows = conn.execute("SELECT role,content,ts FROM chat_messages ORDER BY id DESC LIMIT 30").fetchall()[::-1]
    return {"rows": [dict(r) for r in rows]}


def api_home(conn, qs, app):
    liquid = conn.execute("SELECT symbol,price,change_24h FROM market_latest WHERE volume_quote>1000000 "
                          "ORDER BY change_24h DESC").fetchall()
    pv = [p for p in paper.positions_view(conn) if p["status"] == "open"]
    now = int(time.time())
    ch = [r[0] for r in conn.execute("SELECT change_24h FROM market_latest WHERE price>0 AND change_24h IS NOT NULL")]
    pulse = {"up": sum(c > 0.05 for c in ch), "down": sum(c < -0.05 for c in ch), "flat": sum(-0.05 <= c <= 0.05 for c in ch),
             "usdt_volume": conn.execute("SELECT COALESCE(SUM(volume_quote),0) FROM market_latest WHERE symbol LIKE '%USDT'").fetchone()[0],
             "momentum_1h": conn.execute("SELECT COUNT(*) FROM momentum_signals WHERE ts>?", (now - 3600,)).fetchone()[0],
             "risky_1h": conn.execute("SELECT COUNT(*) FROM momentum_signals WHERE ts>? AND risky=1", (now - 3600,)).fetchone()[0]}
    heat = [dict(r) for r in conn.execute("SELECT symbol,change_24h FROM market_latest WHERE symbol LIKE '%USDT' AND price>0 "
                                          "ORDER BY volume_quote DESC LIMIT 40")]
    recent = [dict(r) for r in conn.execute("SELECT ts,symbol,rule,gain,risky,outcome FROM momentum_signals ORDER BY id DESC LIMIT 8")]
    return {"mood": context.mood(conn, now), "pulse": pulse, "heat": heat, "momentum_recent": recent, "gainers": [dict(r) for r in liquid[:5]], "losers": [dict(r) for r in liquid[::-1][:5]],
            "positions": pv, "pnl_total": sum(p["pnl"] for p in pv),
            "alerts": api_alerts(conn, {"unacked": ["1"]}, app)["rows"][:5], "news": news.latest_news(conn, 6),
            "accuracy": api_accuracy(conn, qs, app)["model"], "coins": conn.execute("SELECT COUNT(*) FROM market_latest").fetchone()[0]}


GET = {"/api/health": api_health, "/api/market": api_market, "/api/coin": api_coin, "/api/positions": api_positions,
       "/api/predictions": api_predictions, "/api/accuracy": api_accuracy, "/api/news": api_news,
       "/api/alerts": api_alerts, "/api/learning": api_learning, "/api/settings": api_settings,
       "/api/chat": api_chat, "/api/home": api_home, "/api/momentum": api_momentum, "/api/orderbook": api_orderbook, "/api/chart": api_chart, "/api/rate": api_rate, "/api/alarms": api_alarms, "/api/tax": api_tax,
       "/api/zones": api_zones, "/api/flow": api_flow, "/api/setup": api_setup, "/api/setups": api_setups, "/api/context": api_context, "/api/guard": api_guard,
       "/api/journal": api_journal, "/api/calibration": api_calibration, "/api/scan": api_scan, "/api/filters": api_filters, "/api/backtest": api_backtest,
       "/api/auto": api_auto, "/api/events": api_events, "/api/prefs": api_prefs, "/api/compare": api_compare, "/api/agent": api_agent, "/api/notif": api_notif, "/api/dom": api_dom,
       "/api/license": api_license, "/api/gemini": api_gemini}


# ---------------------------------------------------------------- POST handlers
def _price_of(conn, symbol):
    r = conn.execute("SELECT price FROM market_latest WHERE symbol=?", (symbol,)).fetchone()
    return r[0] if r else None


def post_chat(conn, body, app):
    return {"reply": assistant.reply(conn, str(body.get("text", "")))}


def parse_when(v):
    """A date typed by the user: unix seconds, or an ISO text such as 2026-12-09T14:30 (local time of the device)."""
    if v in (None, ""):
        return None
    s = str(v).strip()
    if s.isdigit():
        return int(s)
    from datetime import datetime
    try:
        return int(datetime.fromisoformat(s).timestamp())
    except ValueError:
        raise ValueError("Could not read that date")


def post_pos_add(conn, body, app):
    pid = paper.open_position(conn, str(body["symbol"]), float(body["price"]), float(body["qty"]),
                              float(body["stop"]) if body.get("stop") else None,
                              float(body["target"]) if body.get("target") else None, str(body.get("note", ""))[:200],
                              parse_when(body.get("bought")))
    return {"id": pid}


def post_pos_delete(conn, body, app):
    paper.delete_position(conn, int(body["id"]))
    return {"ok": True}


def post_pos_close(conn, body, app):
    pid = int(body["id"])
    p = conn.execute("SELECT symbol FROM paper_positions WHERE id=?", (pid,)).fetchone()
    price = float(body["price"]) if body.get("price") else (_price_of(conn, p["symbol"]) if p else None)
    if not price:
        raise ValueError("No price available; type the sell price")
    pnl, pct = paper.close_position(conn, pid, price, parse_when(body.get("sold")))
    return {"pnl": pnl, "pct": pct}


def post_watch(conn, body, app):
    sym = str(body["symbol"]).upper()
    if body.get("on", True):
        conn.execute("INSERT OR IGNORE INTO watchlist(symbol) VALUES(?)", (sym,))
    else:
        conn.execute("DELETE FROM watchlist WHERE symbol=?", (sym,))
    conn.commit()
    return {"ok": True}


def post_ack(conn, body, app):
    if body.get("id") == "all":
        conn.execute("UPDATE alerts SET acked=1")
    else:
        conn.execute("UPDATE alerts SET acked=1 WHERE id=?", (int(body["id"]),))
    conn.commit()
    return {"ok": True}


def post_train(conn, body, app):
    if app.train.get("running"):
        return {"started": False, "reason": "Training is already running."}

    def job():
        c = db.connect(app.db_path)
        try:
            res = learning.run_experiments(c, epochs=int(body.get("epochs", 30)))
            app.train = {"running": False, "finished": int(time.time()), "summary": [
                {"name": r["name"], "verdict": r["verdict"]} for r in res]}
        except Exception as e:
            app.train = {"running": False, "finished": int(time.time()), "error": str(e)}
        finally:
            c.close()

    app.train = {"running": True, "started": int(time.time())}
    threading.Thread(target=job, daemon=True).start()
    return {"started": True}


def post_backfill(conn, body, app):
    """Downloads recent candles for the most liquid coins (same as the 'backfill' command) from a button, with no terminal."""
    mon = getattr(app, "monitor", None)
    if not mon or not getattr(mon, "client", None):
        raise ValueError("NAXIS needs its live connection running to download history.")
    if getattr(app, "backfill", {}).get("running"):
        return {"started": False, "reason": "The history download is already running."}
    n = max(5, min(400, int(body.get("n", config.TOP_N))))
    app.backfill = {"running": True, "done": 0, "total": 0, "saved": 0, "started": int(time.time())}

    def job():
        c = db.connect(app.db_path)
        try:
            syms = market.liquid_symbols(c, n)
            syms += market.small_symbols(c, exclude=set(syms))      # every other liquid-enough coin too, not a capped subset
            app.backfill["total"] = len(syms)
            for sym in syms:
                got = None
                for lim in (1000, 500, 200):
                    try:
                        got, _feed = mon.client.candles_any(sym, "5m", lim)
                        break
                    except Exception:
                        pass
                if got and time.time() - got[-1][0] <= 1800:
                    market.store_candles(c, sym, got)
                    app.backfill["saved"] += 1
                elif not got:
                    market.add_live(c, sym)
                app.backfill["done"] += 1
            app.backfill.update(running=False, finished=int(time.time()))
        except Exception as e:
            app.backfill.update(running=False, error=str(e)[:150], finished=int(time.time()))
        finally:
            c.close()
    threading.Thread(target=job, daemon=True).start()
    return {"started": True}


def post_approve(conn, body, app):
    if body.get("confirm") != "APPROVE":
        raise ValueError('Type APPROVE to confirm.')
    learning.approve(conn, int(body["id"]))
    return {"ok": True}


def post_reject(conn, body, app):
    learning.reject(conn, int(body["id"]))
    return {"ok": True}


def post_rollback(conn, body, app):
    if body.get("confirm") != "ROLLBACK":
        raise ValueError('Type ROLLBACK to confirm.')
    learning.rollback(conn)
    return {"ok": True}


def post_backup(conn, body, app):
    return {"file": os.path.basename(backup.backup(app.db_path))}


def post_settings(conn, body, app):
    if body.get("brain_model"):
        db.set_setting(conn, "brain_model", str(body["brain_model"])[:60])
    return {"ok": True}


MOM_LIMITS = {"on": (0, 1), "notify": (0, 1), "spike_1m": (0.1, 50), "gain_5m": (0.1, 100), "gain_10m": (0.1, 100), "gain_15m": (0.1, 100),
              "climb_step": (0.1, 50), "cooldown_min": (0, 240), "min_volume_usdt": (0, 1e9), "max_spread_pct": (0, 20), "inr": (0, 1),
              "risk_on": (0, 1), "risk_volume_usdt": (0, 1e9), "risk_spread_pct": (0.1, 20)}


def post_momentum_settings(conn, body, app):
    saved = {}
    for k, (lo, hi) in MOM_LIMITS.items():
        if k in body:
            try:
                v = float(body[k])
            except (TypeError, ValueError):
                raise ValueError(f"{k} must be a number")
            if not lo <= v <= hi:
                raise ValueError(f"{k} must be between {lo:g} and {hi:g}")
            db.set_setting(conn, "mom_" + k, v)
            saved[k] = v
    return {"ok": True, "saved": saved, "settings": momentum.settings(conn)}


def post_brain_opinion(conn, body, app):
    from . import scanner
    sym = str(body["symbol"]).upper()
    r = conn.execute("SELECT * FROM scores WHERE symbol=?", (sym,)).fetchone()
    cand = conn.execute("SELECT ts,close FROM candles WHERE symbol=? AND interval='5m' ORDER BY ts DESC LIMIT 1 OFFSET 1",
                        (sym,)).fetchone()
    if not r or not cand:
        raise ValueError("No scan data for that coin yet.")
    if not brain.status()["running"]:
        raise ValueError("The Brain is not running (see Settings).")
    prompt = (f"Coin {sym}. RSI {r['rsi']:.0f}, last hour {r['ret_1h']:+.2f}%, volume {r['vol_ratio']:.1f}x average, "
              f"trend {r['trend']}. In the next 60 minutes will it rise 4% first (UP), fall 2% first (DOWN) or neither (EXPIRED)? "
              f"Answer with exactly one of UP, DOWN, EXPIRED, then one short reason.")
    text = brain.chat([{"role": "system", "content": assistant.SYSTEM}, {"role": "user", "content": prompt}],
                      model=brain.model_name(conn))
    first = next((w for w in text.upper().replace(",", " ").replace(".", " ").split() if w in ("UP", "DOWN", "EXPIRED")), "EXPIRED")
    probs = {"UP": [0.6, 0.2, 0.2], "DOWN": [0.2, 0.6, 0.2], "EXPIRED": [0.2, 0.2, 0.6]}[first]
    res = {"symbol": sym, "candle_ts": cand["ts"], "price": cand["close"]}
    scanner.record_prediction(conn, res, "brain", None, probs, ["Brain opinion: " + text[:200]])
    return {"opinion": first, "text": text}


def post_gemini_key(conn, body, app):
    k = str(body.get("key", "")).strip()
    if k:
        gemini.set_api_key(conn, k)                            # an empty key box means: keep the saved one
    if "model" in body and str(body["model"]).strip():
        db.set_setting(conn, "gemini_model", str(body["model"]).strip()[:80])
    return {"ok": True, "has_key": gemini.has_key(conn), "model": gemini.model_name(conn)}


def post_gemini_opinion(conn, body, app):
    sym = str(body["symbol"]).upper()
    r = conn.execute("SELECT * FROM scores WHERE symbol=?", (sym,)).fetchone()
    cand = conn.execute("SELECT ts,close FROM candles WHERE symbol=? AND interval='5m' ORDER BY ts DESC LIMIT 1 OFFSET 1",
                        (sym,)).fetchone()
    if not r or not cand:
        raise ValueError("No scan data for that coin yet.")
    flow_row = conn.execute("SELECT buy_val, sell_val FROM trade_flow WHERE symbol=? AND minute>=? ORDER BY minute DESC",
                            (sym, int(time.time()) - 900)).fetchall()
    buy, sell = sum(x["buy_val"] for x in flow_row), sum(x["sell_val"] for x in flow_row)
    flow_txt = f"{buy:.0f} bought vs {sell:.0f} sold (last 15 min)" if (buy or sell) else "not watched recently, unknown"
    headlines = [n["title"] for n in news.news_for_symbol(conn, sym, limit=3) if int(time.time()) - n["ts"] < 86400]
    snap = {"trend": r["trend"], "rsi": round(r["rsi"], 1) if r["rsi"] is not None else None,
            "vol_ratio": round(r["vol_ratio"], 2) if r["vol_ratio"] is not None else None,
            "ret_1h": round(r["ret_1h"], 2) if r["ret_1h"] is not None else None,
            "ob_ratio": round(r["ob_ratio"], 2) if r["ob_ratio"] is not None else None,
            "flow": flow_txt, "news": "; ".join(headlines) if headlines else None}
    label, probs, text = gemini.opinion(conn, sym, snap)
    res = {"symbol": sym, "candle_ts": cand["ts"], "price": cand["close"]}
    scanner.record_prediction(conn, res, "gemini", gemini.model_name(conn), probs, ["Gemini: " + text[:300]])
    return {"opinion": label, "text": text, "snapshot": snap}


POST = {"/api/chat": post_chat, "/api/positions/add": post_pos_add, "/api/positions/close": post_pos_close,
        "/api/watch": post_watch, "/api/alerts/ack": post_ack, "/api/learning/train": post_train, "/api/learning/backfill": post_backfill,
        "/api/learning/approve": post_approve, "/api/learning/reject": post_reject,
        "/api/learning/rollback": post_rollback, "/api/backup": post_backup, "/api/settings": post_settings,
        "/api/brain/opinion": post_brain_opinion, "/api/momentum/settings": post_momentum_settings, "/api/currency": post_currency, "/api/alarms/add": post_alarm_add, "/api/alarms/delete": post_alarm_delete, "/api/alarms/clear": post_alarm_clear, "/api/tax/settings": post_tax_settings, "/api/guard/settings": post_guard, "/api/journal/set": post_journal, "/api/filters/add": post_filter_add,
        "/api/filters/delete": post_filter_delete, "/api/filters/alert": post_filter_alert, "/api/auto/settings": post_auto, "/api/prefs": post_prefs, "/api/telegram/test": post_tg_test, "/api/agent/settings": post_agent_settings, "/api/notif": post_notif, "/api/notif/test": post_notif_test, "/api/agent/approve": post_agent_approve,
        "/api/agent/revoke": post_agent_revoke, "/api/agent/resume": post_agent_resume, "/api/agent/followed": post_agent_followed, "/api/positions/delete": post_pos_delete,
        "/api/license/activate": post_license_activate, "/api/license/deactivate": post_license_deactivate, "/api/license/heartbeat": post_license_heartbeat,
        "/api/gemini/key": post_gemini_key, "/api/gemini/opinion": post_gemini_opinion}


def _safe_500(conn, path, e):
    """An unexpected (not deliberately-raised) error. The real exception, which can contain file paths, SQL,
    or internal details, goes only into Recent problems in Settings (already local-only). The person using the
    app and anything that can see the HTTP response gets a short, safe message plus an id to find it by."""
    eid = uuid.uuid4().hex[:8]
    try:
        db.add_issue(conn, "server", f"[{eid}] {path}: {e}")
    except Exception:
        pass
    return f"Something went wrong handling this (id {eid}). See Settings \u2192 Recent problems for the detail."


class Handler(BaseHTTPRequestHandler):
    server_version = "NAXIS"

    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        data = json.dumps(obj, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _host_ok(self):
        return self.headers.get("Host", "").split(":")[0] in ("127.0.0.1", "localhost")

    def do_GET(self):
        if not self._host_ok():
            return self._json(403, {"error": "forbidden"})
        u = urllib.parse.urlparse(self.path)
        if u.path in GET:
            conn = db.connect(self.server.db_path)
            try:
                return self._json(200, GET[u.path](conn, urllib.parse.parse_qs(u.query), self.server))
            except Exception as e:
                return self._json(500, {"error": _safe_500(conn, u.path, e)})
            finally:
                conn.close()
        rel = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
        full = os.path.normpath(os.path.join(config.STATIC_DIR, rel))
        if not full.startswith(config.STATIC_DIR + os.sep) or not os.path.isfile(full):
            return self._json(404, {"error": "not found"})
        with open(full, "rb") as fh:
            data = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(full)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if not self._host_ok() or self.headers.get("X-NAXIS") != "1":
            return self._json(403, {"error": "forbidden"})
        u = urllib.parse.urlparse(self.path)
        if u.path not in POST:
            return self._json(404, {"error": "not found"})
        try:
            n = min(int(self.headers.get("Content-Length", 0)), 100_000)
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self._json(400, {"error": "bad request"})
        conn = db.connect(self.server.db_path)
        try:
            return self._json(200, POST[u.path](conn, body, self.server))
        except (ValueError, KeyError) as e:
            return self._json(400, {"error": str(e)})          # a deliberate, written-for-the-user message: safe to show as-is
        except Exception as e:
            return self._json(500, {"error": _safe_500(conn, u.path, e)})
        finally:
            conn.close()


def make_server(db_path=None, monitor=None, host=None, port=None):
    srv = ThreadingHTTPServer((host or config.HOST, config.PORT if port is None else port), Handler)
    srv.db_path = db_path or config.DB_PATH
    srv.monitor = monitor
    srv.train = {}
    srv.fetch_try = {}
    srv.fetch_note = {}
    return srv
