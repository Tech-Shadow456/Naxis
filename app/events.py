"""The activity feed: things worth a look (sweeps, large trades, pulled walls, volume spikes, scanner hits). Not all of them notify you."""
import time


def add(conn, symbol, kind, text, level="info", ref=None):
    try:
        cur = conn.execute("INSERT INTO events(ts,symbol,kind,level,text,ref) VALUES(?,?,?,?,?,?)", (int(time.time()), symbol, kind, level, text[:300], ref))
        conn.commit()
        return cur.lastrowid
    except Exception:                 # same ref twice: already recorded
        return None


def recent(conn, limit=80, kinds=None):
    q, args = "SELECT * FROM events", []
    if kinds:
        q += " WHERE kind IN (%s)" % ",".join("?" * len(kinds))
        args += list(kinds)
    return [dict(r) for r in conn.execute(q + " ORDER BY id DESC LIMIT ?", args + [limit])]


def prune(conn, now=None):
    conn.execute("DELETE FROM events WHERE ts<?", (int(now or time.time()) - 7 * 86400,))
    conn.commit()
