"""SQLite database: schema, safe connections, settings and alerts helpers."""
import os
import sqlite3
import time

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS market_latest(
  symbol TEXT PRIMARY KEY, ts INTEGER, price REAL, volume_quote REAL, change_24h REAL, bid REAL, ask REAL);
CREATE TABLE IF NOT EXISTS market_snapshots(
  id INTEGER PRIMARY KEY, ts INTEGER, symbol TEXT, price REAL, volume_quote REAL, change_24h REAL);
CREATE INDEX IF NOT EXISTS ix_snap ON market_snapshots(symbol, ts);
CREATE TABLE IF NOT EXISTS candles(
  symbol TEXT, interval TEXT, ts INTEGER, open REAL, high REAL, low REAL, close REAL, volume REAL,
  PRIMARY KEY(symbol, interval, ts));
CREATE TABLE IF NOT EXISTS scores(
  symbol TEXT PRIMARY KEY, ts INTEGER, score REAL, trend TEXT, rsi REAL, ret_1h REAL, vol_ratio REAL,
  ob_ratio REAL, p_up REAL, p_down REAL, p_expired REAL, model_id INTEGER);
CREATE TABLE IF NOT EXISTS news(
  id INTEGER PRIMARY KEY, ts INTEGER, source TEXT, title TEXT, link TEXT UNIQUE, summary TEXT,
  sentiment REAL, flags TEXT, symbols TEXT);
CREATE INDEX IF NOT EXISTS ix_news_ts ON news(ts);
CREATE TABLE IF NOT EXISTS predictions(
  id INTEGER PRIMARY KEY, ts INTEGER, candle_ts INTEGER, symbol TEXT, source TEXT, model_id INTEGER,
  entry_price REAL, p_up REAL, p_down REAL, p_expired REAL, label TEXT, reasons TEXT, status TEXT DEFAULT 'open');
CREATE INDEX IF NOT EXISTS ix_pred_status ON predictions(status, ts);
CREATE TABLE IF NOT EXISTS prediction_outcomes(
  prediction_id INTEGER PRIMARY KEY, resolved_ts INTEGER, outcome TEXT);
CREATE TABLE IF NOT EXISTS paper_positions(
  id INTEGER PRIMARY KEY, symbol TEXT, entry_price REAL, qty REAL, stop_price REAL, target_price REAL,
  opened_ts INTEGER, closed_ts INTEGER, exit_price REAL, status TEXT DEFAULT 'open', peak REAL,
  level TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS paper_trades(
  id INTEGER PRIMARY KEY, position_id INTEGER, ts INTEGER, side TEXT, price REAL, qty REAL, fee REAL, pnl REAL);
CREATE TABLE IF NOT EXISTS model_versions(
  id INTEGER PRIMARY KEY, name TEXT, created_ts INTEGER, kind TEXT, file TEXT, metrics TEXT,
  status TEXT DEFAULT 'candidate', note TEXT);
CREATE TABLE IF NOT EXISTS experiments(
  id INTEGER PRIMARY KEY, ts INTEGER, name TEXT, description TEXT, baseline TEXT, candidate TEXT,
  verdict TEXT, model_id INTEGER);
CREATE TABLE IF NOT EXISTS app_settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY, ts INTEGER, level TEXT, kind TEXT, symbol TEXT, title TEXT, message TEXT,
  acked INTEGER DEFAULT 0, ref TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS ix_alert_ref ON alerts(ref);
CREATE TABLE IF NOT EXISTS chat_messages(id INTEGER PRIMARY KEY, ts INTEGER, role TEXT, content TEXT);
CREATE TABLE IF NOT EXISTS watchlist(symbol TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS data_issues(id INTEGER PRIMARY KEY, ts INTEGER, source TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS momentum_signals(
  id INTEGER PRIMARY KEY, ts INTEGER, symbol TEXT, rule TEXT, gain REAL, entry_price REAL,
  status TEXT DEFAULT 'open', outcome TEXT, resolved_ts INTEGER, risky INTEGER DEFAULT 0, risk_note TEXT);
CREATE TABLE IF NOT EXISTS price_alarms(
  id INTEGER PRIMARY KEY, symbol TEXT, price REAL, direction TEXT, base_price REAL, created_ts INTEGER, note TEXT,
  status TEXT DEFAULT 'active', triggered_ts INTEGER, triggered_price REAL);
CREATE INDEX IF NOT EXISTS ix_alarm_status ON price_alarms(status, symbol);
CREATE TABLE IF NOT EXISTS trade_flow(
  symbol TEXT, minute INTEGER, buy_val REAL, sell_val REAL, buy_qty REAL, sell_qty REAL, n_buy INTEGER, n_sell INTEGER,
  big_buy REAL DEFAULT 0, big_sell REAL DEFAULT 0, PRIMARY KEY(symbol, minute));
CREATE TABLE IF NOT EXISTS wall_events(id INTEGER PRIMARY KEY, ts INTEGER, symbol TEXT, side TEXT, price REAL, value REAL, kind TEXT, life_sec INTEGER);
CREATE INDEX IF NOT EXISTS ix_wall_sym ON wall_events(symbol, ts);
CREATE TABLE IF NOT EXISTS book_snap(symbol TEXT, ts INTEGER, spread REAL, buy_share REAL, pressure REAL, near_buy REAL, near_sell REAL, PRIMARY KEY(symbol, ts));
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, ts INTEGER, symbol TEXT, kind TEXT, level TEXT, text TEXT, ref TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS agent_obs(id INTEGER PRIMARY KEY, ts INTEGER, symbol TEXT, price REAL, feats TEXT, a_out TEXT, a_net REAL, b_out TEXT, b_net REAL);
CREATE INDEX IF NOT EXISTS ix_obs_open ON agent_obs(a_out, b_out);
CREATE INDEX IF NOT EXISTS ix_obs_ts ON agent_obs(ts);
CREATE TABLE IF NOT EXISTS agent_rules(id INTEGER PRIMARY KEY, created_ts INTEGER, cfg TEXT, conds TEXT, n INTEGER, win_rate REAL, avg_net REAL, val_n INTEGER, val_avg REAL, val_win REAL, status TEXT, text TEXT, updated_ts INTEGER);
CREATE TABLE IF NOT EXISTS agent_trades(id INTEGER PRIMARY KEY, ts INTEGER, symbol TEXT, rule_id INTEGER, cfg TEXT, entry REAL, stop REAL, target REAL, qty REAL, status TEXT DEFAULT 'open',
  exit_price REAL, exit_ts INTEGER, pnl REAL, net REAL, expires INTEGER, reason_exit TEXT, mood TEXT, equity_after REAL, signalled INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS agent_signals(id INTEGER PRIMARY KEY, ts INTEGER, symbol TEXT, action TEXT, text TEXT, price REAL, qty_user REAL, stop REAL, target REAL, trade_id INTEGER, followed INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS journal(position_id INTEGER PRIMARY KEY, tag TEXT, note TEXT, rating INTEGER);
CREATE TABLE IF NOT EXISTS scan_filters(id INTEGER PRIMARY KEY, name TEXT, conds TEXT, alert INTEGER DEFAULT 0, created_ts INTEGER);
CREATE TABLE IF NOT EXISTS auto_trades(
  id INTEGER PRIMARY KEY, ts INTEGER, symbol TEXT, source TEXT, entry REAL, stop REAL, target REAL, qty REAL, status TEXT DEFAULT 'open',
  exit_price REAL, exit_ts INTEGER, pnl REAL, expires INTEGER, equity_after REAL);
CREATE INDEX IF NOT EXISTS ix_mom_status ON momentum_signals(status, ts);
"""

TABLES = ["market_latest", "market_snapshots", "candles", "scores", "news", "predictions",
          "prediction_outcomes", "paper_positions", "paper_trades", "model_versions", "experiments",
          "app_settings", "alerts", "chat_messages", "watchlist", "data_issues", "momentum_signals", "price_alarms", "trade_flow", "wall_events", "book_snap", "events", "journal", "scan_filters", "auto_trades", "agent_obs", "agent_rules", "agent_trades", "agent_signals"]


def connect(path=None):
    path = path or config.DB_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def init_db(path=None):
    conn = connect(path)
    conn.executescript(SCHEMA)
    for table, adds in (("momentum_signals", (("risky", "INTEGER DEFAULT 0"), ("risk_note", "TEXT"))),
                        ("paper_positions", (("rate_open", "REAL"), ("rate_close", "REAL"))),
                        ("agent_rules", (("fwd_n", "INTEGER"), ("fwd_avg", "REAL"), ("promoted_ts", "INTEGER"))),
                        ("price_alarms", (("kind", "TEXT DEFAULT 'level'"), ("param", "REAL"), ("since_ts", "INTEGER"), ("peak", "REAL")))):       # upgrade older tables in place
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
        for name, ddl in adds:
            if name not in cols:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
    conn.commit()
    return conn


def get_setting(conn, key, default=None):
    row = conn.execute("SELECT value FROM app_settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn, key, value):
    conn.execute("INSERT INTO app_settings(key,value) VALUES(?,?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))
    conn.commit()


LOUD_KINDS = {"alarm", "stop", "target", "position", "guard", "trader_sell", "trader_status"}     # never silenced by quiet hours or a coin mute


def _local_minutes():
    t = time.localtime()
    return t.tm_hour * 60 + t.tm_min


def in_quiet_hours(conn, minutes=None):
    qs, qe = str(get_setting(conn, "quiet_start", "") or ""), str(get_setting(conn, "quiet_end", "") or "")
    if not qs or not qe:
        return False
    try:
        a = int(qs[:2]) * 60 + int(qs[3:5])
        b = int(qe[:2]) * 60 + int(qe[3:5])
    except ValueError:
        return False
    t = _local_minutes() if minutes is None else minutes
    return (a <= t < b) if a <= b else (t >= a or t < b)


def is_muted(conn, kind, symbol):
    """Quiet hours and the per-coin mute list silence everything except alarms, stop-losses and risk guards (those stay loud)."""
    if kind in LOUD_KINDS:
        return False
    if symbol and symbol in {x.strip().upper() for x in str(get_setting(conn, "muted_coins", "") or "").split(",") if x.strip()}:
        return True
    return in_quiet_hours(conn)


def add_alert(conn, level, kind, symbol, title, message, ref=None, acked=0, keep_if_off=False):
    """Adds an alert. Returns its id, or None if an alert with the same `ref` already exists.
    acked=1 saves it as already read: it stays in the Alerts list but makes no pop-up and no phone notification."""
    from . import notif                                           # your choices in the Notifications page
    nm = notif.mode(conn, kind)
    if nm == "off":
        if not keep_if_off:
            return None
        acked = 1
    elif nm == "silent":
        acked = 1
    elif not acked and symbol and kind not in notif.FOCUS_EXEMPT and notif.focus_on(conn) and symbol not in notif.focus_symbols(conn):
        acked = 1                                                  # focus mode: only coins you hold, watch or set alarms on make noise
    if not acked and is_muted(conn, kind, symbol):
        acked = 1                                                  # saved, but no pop-up and no phone notification
    try:
        cur = conn.execute(
            "INSERT INTO alerts(ts,level,kind,symbol,title,message,ref,acked) VALUES(?,?,?,?,?,?,?,?)",
            (int(time.time()), level, kind, symbol, title, message, ref, 1 if acked else 0))
        conn.commit()
        return cur.lastrowid
    except sqlite3.IntegrityError:
        return None


def add_issue(conn, source, detail):
    conn.execute("INSERT INTO data_issues(ts,source,detail) VALUES(?,?,?)", (int(time.time()), source, str(detail)[:300]))
    conn.commit()


def table_counts(conn):
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}
