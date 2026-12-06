"""The chat assistant. Answers common questions from your own data instantly; uses the Brain (if installed) for the rest."""
import re
import time

from . import brain, config, db, evaluator, news, paper

SYSTEM = ("You are NAXIS, a private, honest personal assistant, friend and coding tutor running on the user's own PC. "
          "Be kind, short and clear. Push back politely if the user is about to make a bad decision. "
          "Never invent prices or predictions; use only the data given. Predictions are probabilities, never certainties.")

HELP = ("I can answer these without the Brain:\n"
        "- top: best-scoring coins now\n- positions: your open positions and live profit/loss\n"
        "- accuracy: how right my predictions have been\n- news: latest headlines\n"
        "- explain SOLUSDT: why a coin scores the way it does\n- status: system health\n"
        "Coding help and free chat need the Brain (local model). See the Settings page.")


def _top(conn):
    rows = conn.execute("SELECT s.symbol,s.score,s.trend,s.p_up,m.price,m.change_24h FROM scores s "
                        "JOIN market_latest m ON m.symbol=s.symbol ORDER BY s.score DESC LIMIT 8").fetchall()
    if not rows:
        return "No scan data yet. Start the app and wait a few minutes."
    return "Top coins by score:\n" + "\n".join(
        f"{r['symbol']}: score {r['score']:.0f}, trend {r['trend']}, price {r['price']:g}, 24h {r['change_24h']:+.1f}%"
        + (f", P(up) {r['p_up'] * 100:.0f}%" if r["p_up"] is not None else "") for r in rows)


def _positions(conn):
    ps = [p for p in paper.positions_view(conn) if p["status"] == "open"]
    if not ps:
        return "No open positions. Add one on the Positions page."
    return "\n".join(f"{p['symbol']}: bought {p['entry_price']:g}, now {p['price']:g}, net {p['pnl']:+.2f} ({p['pnl_pct']:+.2f}%) "
                     f"| stop {p['stop_price']:g} target {p['target_price']:g}" for p in ps)


def _accuracy(conn):
    r = evaluator.accuracy_report(conn, "model")
    b = evaluator.accuracy_report(conn, "baseline")
    if r["n"] == 0:
        return "No judged predictions yet. Predictions need an approved model and at least an hour of time to be judged."
    t = f"Model: {r['n']} judged predictions, exact-label accuracy {r['accuracy'] * 100:.0f}%."
    if r["up_signals"]:
        t += f" Strong UP signals: {r['up_signals']}, right {r['up_precision'] * 100:.0f}% of the time; average net result {r['ev_net'] * 100:+.2f}% per trade after costs."
    if b["n"]:
        t += f"\nBaseline (no skill) accuracy: {b['accuracy'] * 100:.0f}%."
    return t + "\nTreat these as probabilities, not promises."


def _news(conn):
    items = news.latest_news(conn, 6)
    return "\n".join(f"[{i['source']}] {i['title']}" for i in items) or "No news collected yet."


def _explain(conn, symbol):
    r = conn.execute("SELECT * FROM scores WHERE symbol=?", (symbol,)).fetchone()
    if not r:
        return f"I have no scan data for {symbol} yet. Is it a liquid pair I track?"
    t = (f"{symbol}: score {r['score']:.0f}/100, trend {r['trend']}, RSI {r['rsi']:.0f}, last-hour move {r['ret_1h']:+.2f}%, "
         f"volume {r['vol_ratio']:.1f}x average.")
    if r["ob_ratio"] is not None:
        t += f" Buyers are {r['ob_ratio'] * 100:.0f}% of the order book."
    if r["p_up"] is not None:
        t += (f"\nModel odds within 60 min: UP {r['p_up'] * 100:.0f}%, DOWN {r['p_down'] * 100:.0f}%, "
              f"neither {r['p_expired'] * 100:.0f}%. Remember a +4% target needs about a 2.2% move just to break even.")
    else:
        t += "\nNo approved prediction model yet, so no probabilities."
    return t


def _status(conn):
    c = db.table_counts(conn)
    b = brain.status()
    return (f"Coins tracked: {c['market_latest']}, candles saved: {c['candles']}, news items: {c['news']}, "
            f"predictions: {c['predictions']}. Brain: {'running' if b['running'] else 'not installed or not running'}.")


def reply(conn, text):
    text = text.strip()[:2000]
    conn.execute("INSERT INTO chat_messages(ts,role,content) VALUES(?,?,?)", (int(time.time()), "user", text))
    low = text.lower()
    m = re.search(r"\b([a-z0-9]{2,10}(?:usdt|inr))\b", low)
    if low in ("help", "?", "commands"):
        ans = HELP
    elif m and re.search(r"explain|why|predict|about|analy|check|how is", low):
        ans = _explain(conn, m.group(1).upper())
    elif re.search(r"\b(top|best coins|what should i watch)\b", low):
        ans = _top(conn)
    elif re.search(r"position|p/l|pnl|profit|loss|holding", low):
        ans = _positions(conn)
    elif re.search(r"accura|how right|track record|calibrat", low):
        ans = _accuracy(conn)
    elif re.search(r"\bnews\b|headline", low):
        ans = _news(conn)
    elif re.search(r"\bstatus\b|health", low):
        ans = _status(conn)
    else:
        b = brain.status()
        if not b["running"]:
            ans = ("The Brain (local language model) is not running, so I can only answer data questions right now. "
                   "Type 'help' to see them. Free chat and coding help turn on once the Brain is installed (Settings page).")
        else:
            hist = [{"role": r["role"], "content": r["content"]} for r in conn.execute(
                "SELECT role,content FROM chat_messages ORDER BY id DESC LIMIT 7")][::-1]
            ctx = _top(conn) + "\n" + _positions(conn)
            try:
                ans = brain.chat([{"role": "system", "content": SYSTEM + "\nCurrent data:\n" + ctx}] + hist,
                                 model=brain.model_name(conn))
            except Exception as e:
                ans = f"The Brain did not answer ({e}). Try again, or ask a data question (type 'help')."
    conn.execute("INSERT INTO chat_messages(ts,role,content) VALUES(?,?,?)", (int(time.time()), "assistant", ans))
    conn.commit()
    return ans
