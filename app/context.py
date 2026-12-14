"""Market mood: is Bitcoin pulling the whole market down or up right now? Most coins follow BTC, so a long on an alt in a falling BTC market is weaker."""
import time

from . import indicators as ind


def pct(a, b):
    return (a / b - 1) * 100 if b else 0.0


def mood(conn, now=None):
    rows = conn.execute("SELECT close FROM candles WHERE symbol='BTCUSDT' AND interval='5m' ORDER BY ts DESC LIMIT 60").fetchall()[::-1]
    closes = [r[0] for r in rows]
    b1 = pct(closes[-1], closes[-13]) if len(closes) >= 13 else None
    b4 = pct(closes[-1], closes[-49]) if len(closes) >= 49 else None
    if b1 is None:
        r = conn.execute("SELECT change_24h FROM market_latest WHERE symbol='BTCUSDT'").fetchone()
        b24 = r[0] if r else None
    else:
        b24 = None
    ch = [r[0] for r in conn.execute("SELECT change_24h FROM market_latest WHERE symbol LIKE '%USDT' AND price>0 AND change_24h IS NOT NULL ORDER BY volume_quote DESC LIMIT 40")]
    up = sum(c > 0 for c in ch)
    share = up / len(ch) * 100 if ch else None
    avg = sum(ch) / len(ch) if ch else None
    ref1 = b1 if b1 is not None else (b24 / 6 if b24 is not None else None)
    if ref1 is None:
        regime, text = "unknown", "Not enough Bitcoin data yet."
    elif ref1 <= -1.5 or (b4 is not None and b4 <= -3):
        regime, text = "risk-off", "Bitcoin is falling fast. Longs in other coins are weaker now."
    elif ref1 >= 1.0 and (share or 0) >= 55:
        regime, text = "risk-on", "Bitcoin is rising and most coins follow. Good backdrop for longs."
    elif abs(ref1) < 0.4 and (b4 is None or abs(b4) < 1.2):
        regime, text = "quiet", "Bitcoin is quiet. Moves in other coins are more their own."
    else:
        regime, text = "mixed", "Bitcoin is moving but the market is not fully following."
    return {"regime": regime, "text": text, "btc_1h": b1, "btc_4h": b4, "btc_24h": b24, "breadth_up": share, "avg_24h": avg}
