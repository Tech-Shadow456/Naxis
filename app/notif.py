"""Notification centre: for every kind of alert you choose Loud, Silent (saved in the feed, no pop-up, no sound) or Off.
Focus mode: only coins you hold, watch or set alarms on make noise; everything else becomes silent."""
from . import db

KINDS = [
    ("Price and risk", [("alarm", "Price alarms", "Alerts you set on a price"), ("guard", "Risk guard", "Stop-loss, target and daily loss limit warnings on your positions")]),
    ("NAXIS Trader", [("trader_buy", "Trader BUY signals", "What the trader would buy (after you approve it)"), ("trader_sell", "Trader SELL signals", "When to close a signal trade"),
                      ("trader_status", "Trader status", "Passed its exam, paused itself")]),
    ("Market signals", [("momentum", "Momentum alerts", "Coins rising fast (your 2% in 5 minutes style rules)"), ("signal", "Prediction signals", "Coins the model likes"),
                        ("scanner", "Scanner matches", "A coin starts matching a saved filter"), ("news", "News alerts", "Important news about coins you follow")]),
    ("Order flow", [("sweep", "Liquidity sweeps", "Price swept a zone and came back"), ("wall", "Fake walls", "A big wall was pulled away"), ("largetrade", "Large trades", "One unusually big buy or sell"),
                    ("iceberg", "Iceberg orders", "A hidden big buyer or seller is absorbing trades")]),
    ("Reports", [("summary", "Daily summary", "One short report at your chosen time")]),
]
ALL = [k for _, items in KINDS for k, _, _ in items]
FOCUS_EXEMPT = {"alarm", "guard", "summary", "trader_buy", "trader_sell", "trader_status", "test"}
MODES = ("on", "silent", "off")


def mode(conn, kind):
    m = str(db.get_setting(conn, "notif_" + kind, "on"))
    return m if m in MODES else "on"


def focus_symbols(conn):
    s = {r[0] for r in conn.execute("SELECT DISTINCT symbol FROM paper_positions WHERE status='open'")}
    s |= {r[0] for r in conn.execute("SELECT symbol FROM watchlist")}
    s |= {r[0] for r in conn.execute("SELECT DISTINCT symbol FROM price_alarms WHERE status='active'")}
    s |= {x.strip().upper() for x in str(db.get_setting(conn, "notif_pins", "") or "").split(",") if x.strip()}
    return s


def focus_on(conn):
    return str(db.get_setting(conn, "notif_focus", "0")) == "1"


def sound_modes(conn):
    return {"app": db.get_setting(conn, "notif_sound_app", "off"), "phone": db.get_setting(conn, "notif_sound_phone", "soft"), "start": db.get_setting(conn, "notif_sound_start", "off")}


def view(conn):
    return {"groups": [{"name": g, "items": [{"kind": k, "label": l, "desc": d, "mode": mode(conn, k)} for k, l, d in items]} for g, items in KINDS],
            "focus": focus_on(conn), "focus_symbols": sorted(focus_symbols(conn)), "pins": str(db.get_setting(conn, "notif_pins", "") or ""), "sound": sound_modes(conn)}


def save(conn, body):
    for k, v in (body.get("modes") or {}).items():
        if k not in ALL:
            raise ValueError("Unknown notification type")
        if v not in MODES:
            raise ValueError("Mode must be on, silent or off")
        db.set_setting(conn, "notif_" + k, v)
    if "focus" in body:
        db.set_setting(conn, "notif_focus", "1" if body["focus"] else "0")
    if "pins" in body:
        db.set_setting(conn, "notif_pins", str(body["pins"])[:300])
    for key, allowed in (("sound_app", ("off", "soft")), ("sound_phone", ("soft", "vibrate", "silent")), ("sound_start", ("off", "soft"))):
        if key in body:
            if body[key] not in allowed:
                raise ValueError(f"{key} must be one of {', '.join(allowed)}")
            db.set_setting(conn, "notif_" + key, body[key])
    return view(conn)
