"""Connection doctor: tests every data source with real requests and explains what works."""
import json
import time

from . import config, market


def _try(name, fn):
    t = time.time()
    try:
        detail = fn()
        return {"name": name, "ok": True, "detail": detail, "sec": round(time.time() - t, 1)}
    except Exception as e:
        return {"name": name, "ok": False, "detail": str(e)[:200], "sec": round(time.time() - t, 1)}


def run(client=None):
    c = client or market.Client(min_interval=0.3)
    res = []

    def cdx_ticker():
        rows, bad = c._coindcx_tickers()
        return f"{len(rows)} pairs, {bad} invalid"
    res.append(_try("CoinDCX live prices", cdx_ticker))

    def cdx_candles():
        c.load_pairs()
        rows = c._coindcx_candles("BTCUSDT", "5m", 5)
        if not rows:
            raise RuntimeError("answered but no usable candles")
        age = int(time.time() - rows[-1][0])
        if age > 1800:
            raise RuntimeError(f"candles are STALE: newest is {age // 3600} hours old")
        return f"{len(rows)} candles, newest {age}s old"
    res.append(_try("CoinDCX candles", cdx_candles))

    for host in c.BINANCE_HOSTS:
        def b_price(host=host):
            d = c.get_json(host + "/api/v3/ticker/price", {"symbol": "BTCUSDT"}, retries=0)
            return "BTCUSDT " + d["price"]
        res.append(_try("Binance prices @ " + host.split("//")[1], b_price))

    def b_candles():
        rows = c._binance_candles("BTCUSDT", "5m", 5)
        age = int(time.time() - rows[-1][0])
        return f"{len(rows)} candles, newest {age}s old"
    res.append(_try("Binance candles", b_candles))
    res.append(_try("KuCoin candles (small coins)", lambda: f"{len(c._kucoin_candles('BTCUSDT', '5m', 5))} candles"))
    res.append(_try("MEXC candles (small coins)", lambda: f"{len(c._mexc_candles('BTCUSDT', '5m', 5))} candles"))
    res.append(_try("Binance order book", lambda: f"buyers {c._binance_orderbook('BTCUSDT') * 100:.0f}%"))

    from . import news as n
    for name, url in config.NEWS_FEEDS:
        res.append(_try("News: " + name, lambda url=url: f"{len(n.parse_feed(n._http(url)))} headlines"))
    return res


def report(res):
    lines = []
    for r in res:
        lines.append(f"[{'PASS' if r['ok'] else 'FAIL'}] {r['name']}: {r['detail']} ({r['sec']}s)")
    ok = {r["name"]: r["ok"] for r in res}
    b_ok = ok.get("Binance candles") and ok.get("Binance order book")
    news_ok = sum(1 for r in res if r["name"].startswith("News:") and r["ok"])
    lines.append("")
    lines.append(f"News: {news_ok} of {sum(1 for r in res if r['name'].startswith('News:'))} feeds work. "
                 "One working feed is enough; failed feeds are skipped automatically." if news_ok else
                 "News: no feed worked right now. NAXIS still runs fully without news and retries every 10 minutes.")
    if b_ok and ok.get("CoinDCX live prices"):
        lines.append("RECOMMENDED: live prices from CoinDCX + candles from Binance. This is already the default. Run: python3 -m app.cli backfill 30")
    elif b_ok:
        lines.append("CoinDCX prices failed but Binance works. Run:  python3 -m app.cli source prices binance   then   python3 -m app.cli backfill 30")
        lines.append("(Binance has USDT coins only, so INR-only coins will not appear.)")
    elif ok.get("CoinDCX live prices") and ok.get("CoinDCX candles"):
        lines.append("Binance is blocked here but CoinDCX candles are fresh. Run:  python3 -m app.cli source candles coindcx")
    else:
        lines.append("No live candle source works from this PC/network right now. Check your internet, try a different network or "
                     "a VPN (some providers block exchange sites), then run diagnose again. Send this report to Claude if unsure.")
    return "\n".join(lines)
