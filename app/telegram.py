"""Optional Telegram messages for important alerts (create a bot with @BotFather, put its token and your chat id in Settings). Off unless both are filled in.
The token stays in your own database, never in the code."""
import json
import urllib.parse
import urllib.request

from . import db, secrets_store

DEFAULT_KINDS = "alarm,guard,summary,sweep,largetrade,wall,scanner,trader_buy,trader_sell,trader_status"


def _token(conn):
    return secrets_store.decrypt(db.get_setting(conn, "tg_token", ""))


def configured(conn):
    return bool(_token(conn) and db.get_setting(conn, "tg_chat", ""))


def send(conn, text, post=None):
    token, chat = _token(conn), db.get_setting(conn, "tg_chat", "")
    data = urllib.parse.urlencode({"chat_id": chat, "text": text[:3500]}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    if post:
        return post(req)
    with urllib.request.urlopen(req, timeout=8) as r:
        return json.loads(r.read().decode()).get("ok", False)


def pump(conn, post=None):
    """Sends new, un-muted alerts of the chosen kinds. The first run only marks what already exists, so nothing old is sent."""
    if not configured(conn):
        return 0
    last = db.get_setting(conn, "tg_last_id", None)
    top = conn.execute("SELECT COALESCE(MAX(id),0) FROM alerts").fetchone()[0]
    if last is None:
        db.set_setting(conn, "tg_last_id", top)
        return 0
    kinds = [k.strip() for k in str(db.get_setting(conn, "tg_kinds", DEFAULT_KINDS)).split(",") if k.strip()]
    sent = 0
    for a in conn.execute("SELECT * FROM alerts WHERE id>? AND acked=0 ORDER BY id LIMIT 20", (int(last),)).fetchall():
        if a["kind"] in kinds:
            try:
                send(conn, f"{a['title']}\n{a['message']}", post)
                sent += 1
            except Exception as e:
                db.set_setting(conn, "tg_error", str(e)[:120])
                return sent                      # try again next time, do not skip the alert
        db.set_setting(conn, "tg_last_id", a["id"])
    if sent:
        db.set_setting(conn, "tg_error", "")
    return sent
