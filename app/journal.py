"""Trade journal: tag and note your trades, then see which kind of trade really works for you."""
from . import paper

TAGS = ["Momentum", "Sweep / reversal", "Breakout", "Dip buy", "News", "Setup score", "Other"]


def set_entry(conn, position_id, tag, note, rating=None):
    if tag and tag not in TAGS:
        raise ValueError("Unknown tag")
    conn.execute("INSERT INTO journal(position_id,tag,note,rating) VALUES(?,?,?,?) ON CONFLICT(position_id) DO UPDATE SET tag=excluded.tag, note=excluded.note, rating=excluded.rating",
                 (int(position_id), tag or None, (note or "")[:300], rating))
    conn.commit()


def entries(conn):
    return {r["position_id"]: dict(r) for r in conn.execute("SELECT * FROM journal")}


def stats(conn):
    ent = entries(conn)
    by = {}
    for p in paper.positions_view(conn):
        if p["status"] != "closed":
            continue
        tag = (ent.get(p["id"]) or {}).get("tag") or "Untagged"
        b = by.setdefault(tag, {"tag": tag, "n": 0, "wins": 0, "sum_pct": 0.0})
        b["n"] += 1
        b["wins"] += p["pnl"] > 0
        b["sum_pct"] += p["pnl_pct"]
    out = [{"tag": b["tag"], "n": b["n"], "win_rate": b["wins"] / b["n"], "avg_pct": b["sum_pct"] / b["n"]} for b in by.values()]
    return {"tags": TAGS, "entries": ent, "by_tag": sorted(out, key=lambda x: -x["n"])}
