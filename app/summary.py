"""Daily summary alert at a time you choose, so you do not have to keep checking."""
import time
from datetime import datetime

from . import autopaper, context, db, paper, market
from .tax import IST


def build(conn, now=None):
    now = int(now or time.time())
    day0 = datetime.fromtimestamp(now, IST).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    mood = context.mood(conn, now)
    top = conn.execute("SELECT symbol, change_24h FROM market_latest WHERE symbol LIKE '%USDT' AND price>0 AND volume_quote>1000000 ORDER BY change_24h DESC").fetchall()
    gain = ", ".join(f"{r[0].replace('USDT', '')} {r[1]:+.1f}%" for r in top[:3])
    lose = ", ".join(f"{r[0].replace('USDT', '')} {r[1]:+.1f}%" for r in top[-3:][::-1])
    sig = conn.execute("SELECT COUNT(*), SUM(outcome='UP'), SUM(status='resolved') FROM momentum_signals WHERE ts>=?", (day0,)).fetchone()
    rate = market.inr_rate(conn)
    real = sum(p["pnl"] * (1 if p["symbol"].endswith("INR") else rate) for p in paper.positions_view(conn) if p["status"] == "closed" and (p["closed_ts"] or 0) >= day0)
    alarms_hit = conn.execute("SELECT COUNT(*) FROM price_alarms WHERE status='triggered' AND triggered_ts>=?", (day0,)).fetchone()[0]
    a = autopaper.summary(conn)
    lines = [f"Market: {mood['regime']} (BTC 1h {mood['btc_1h']:+.1f}%)." if mood["btc_1h"] is not None else f"Market: {mood['regime']}.",
             f"Top gainers: {gain or '-'}. Top losers: {lose or '-'}.",
             f"Momentum alerts today: {sig[0] or 0}" + (f", {sig[1] or 0} reached +4% first of {sig[2]} judged." if sig[2] else "."),
             f"Closed trades today: {real:+,.0f} rupees. Alarms hit today: {alarms_hit}."]
    if a["settings"]["on"]:
        lines.append(f"Auto paper account: {a['equity']:,.0f} ({a['return_pct']:+.2f}% since start), {a['trades']} trades.")
    return "\n".join(lines)


def maybe_send(conn, now=None):
    t = str(db.get_setting(conn, "summary_time", "") or "")
    if not t:
        return False
    now = int(now or time.time())
    lt = time.localtime(now)
    try:
        due = lt.tm_hour * 60 + lt.tm_min >= int(t[:2]) * 60 + int(t[3:5])
    except ValueError:
        return False
    day = time.strftime("%Y-%m-%d", lt)
    if not due or db.get_setting(conn, "summary_last", "") == day:
        return False
    db.set_setting(conn, "summary_last", day)
    db.add_alert(conn, "info", "summary", None, "📊 Your NAXIS daily summary", build(conn, now), ref="summary:" + day)
    return True
