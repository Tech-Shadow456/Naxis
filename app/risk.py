"""Safe-play guard: a daily loss limit and a maximum number of open positions, from your Portfolio. Set to 0 to switch either off."""
import time
from datetime import datetime

from . import db, market, paper
from .tax import IST

DEFAULTS = {"max_open": 5, "loss_limit_inr": 0.0}


def settings(conn):
    out = {}
    for k, d in DEFAULTS.items():
        try:
            out[k] = float(db.get_setting(conn, "guard_" + k, d))
        except (TypeError, ValueError):
            out[k] = d
    out["max_open"] = int(out["max_open"])
    return out


def save_settings(conn, body):
    for k in DEFAULTS:
        if k in body:
            v = float(body[k])
            if v < 0 or v > 1e9:
                raise ValueError(f"{k} must be zero or more")
            db.set_setting(conn, "guard_" + k, v)
    return settings(conn)


def status(conn, now=None):
    now = int(now or time.time())
    st = settings(conn)
    rate = market.inr_rate(conn)
    day0 = datetime.fromtimestamp(now, IST).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    pnl, open_n = 0.0, 0
    for p in paper.positions_view(conn):
        f = 1.0 if p["symbol"].endswith("INR") else rate
        if p["status"] == "open":
            open_n += 1
            pnl += min(p["pnl"], 0) * f                                  # open losses count now, open profits do not offset them
        elif (p["closed_ts"] or 0) >= day0:
            pnl += p["pnl"] * f
    reasons = []
    if st["loss_limit_inr"] > 0 and pnl <= -st["loss_limit_inr"]:
        reasons.append(f"Daily loss limit reached: {pnl:,.0f} of -{st['loss_limit_inr']:,.0f} rupees today.")
    if st["max_open"] > 0 and open_n >= st["max_open"]:
        reasons.append(f"You already hold {open_n} open positions (your maximum is {st['max_open']}).")
    return {"settings": st, "open": open_n, "pnl_today_inr": pnl, "blocked": bool(reasons), "reasons": reasons, "day": datetime.fromtimestamp(now, IST).strftime("%Y-%m-%d")}


def check_alert(conn, now=None):
    """Once a day, tell the user loudly when the loss limit is reached."""
    s = status(conn, now)
    if s["blocked"] and s["reasons"] and "loss limit" in s["reasons"][0]:
        db.add_alert(conn, "high", "guard", None, "🛑 Daily loss limit reached", s["reasons"][0] + " Consider stopping for today.", ref="limit:" + s["day"])
    return s
