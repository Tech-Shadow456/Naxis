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
CREATE INDEX IF NOT EXISTS ix_mom_status ON momentum_signals(status, ts);
"""

TABLES = ["market_latest", "market_snapshots", "candles", "scores", "news", "predictions",
          "prediction_outcomes", "paper_positions", "paper_trades", "model_versions", "experiments",
          "app_settings", "alerts", "chat_messages", "watchlist", "data_issues", "momentum_signals", "price_alarms"]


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
    cols = [r[1] for r in conn.execute("PRAGMA table_info(momentum_signals)")]
    for name, ddl in (("risky", "INTEGER DEFAULT 0"), ("risk_note", "TEXT")):   # upgrade an older table in place
        if name not in cols:
            conn.execute(f"ALTER TABLE momentum_signals ADD COLUMN {name} {ddl}")
    conn.commit()
    return conn


def get_setting(conn, key, default=None):
    row = conn.execute("SELECT value FROM app_settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn, key, value):
    conn.execute("INSERT INTO app_settings(key,value) VALUES(?,?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))
    conn.commit()


def add_alert(conn, level, kind, symbol, title, message, ref=None, acked=0):
    """Adds an alert. Returns its id, or None if an alert with the same `ref` already exists.
    acked=1 saves it as already read: it stays in the Alerts list but makes no pop-up and no phone notification."""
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
