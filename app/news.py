"""World crypto news: public RSS feeds, coin matching, simple word-based sentiment and event flags."""
import bisect
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from datetime import datetime

from . import config, db

POS = set("surge surges soar soars rally rallies approve approved approval adoption partnership partners launch launches "
          "gain gains gained bullish upgrade inflow inflows record breakout milestone growth backs boost".split())
NEG = set("crash crashes plunge plunges tumble hack hacked exploit exploited drained stolen ban banned prohibit crackdown "
          "lawsuit sues sued fraud scam delist delisting liquidation liquidations bearish outflow outflows fall falls "
          "drops slump selloff probe investigation collapse bankrupt bankruptcy halt halts warning warns fears".split())
FLAG_WORDS = {
    "HACK": {"hack", "hacked", "exploit", "exploited", "drained", "stolen"},
    "BAN": {"ban", "banned", "prohibit", "crackdown"},
    "DELIST": {"delist", "delisting", "delisted"},
    "LEGAL": {"lawsuit", "sues", "sued", "charges", "fraud", "investigation", "probe", "indicted"},
    "ETF": {"etf"},
    "LISTING": {"lists", "listing", "listed"},
}
RISK_FLAGS = {"HACK", "BAN", "DELIST", "LEGAL"}
NAMES = {"bitcoin": "BTC", "ethereum": "ETH", "ether": "ETH", "solana": "SOL", "ripple": "XRP", "dogecoin": "DOGE",
         "cardano": "ADA", "polkadot": "DOT", "avalanche": "AVAX", "chainlink": "LINK", "litecoin": "LTC",
         "tron": "TRX", "shiba": "SHIB", "toncoin": "TON", "polygon": "POL", "stellar": "XLM", "uniswap": "UNI",
         "binance coin": "BNB", "bnb": "BNB", "monero": "XMR", "cosmos": "ATOM", "near protocol": "NEAR"}
MARKET_WORDS = {"sec", "fed", "regulation", "regulators", "inflation", "etf", "treasury", "congress", "stablecoin", "crypto"}


def analyse_text(text):
    """Returns (sentiment -1..1, flags list)."""
    words = re.findall(r"[a-z']+", text.lower())
    pos = sum(w in POS for w in words)
    neg = sum(w in NEG for w in words)
    flags = [f for f, ws in FLAG_WORDS.items() if any(w in ws for w in words)]
    return round((pos - neg) / (pos + neg + 1.0), 3), flags


def match_symbols(text, bases):
    found = set()
    low = text.lower()
    for name, b in NAMES.items():
        if re.search(r"\b" + re.escape(name) + r"\b", low) and b in bases:
            found.add(b)
    for tok in re.findall(r"\b[A-Z]{3,6}\b", text):
        if tok in bases:
            found.add(tok)
    if not found and any(w in MARKET_WORDS for w in re.findall(r"[a-z]+", low)):
        found.add("MARKET")
    return sorted(found)


def _clean(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def _ts(s):
    if not s:
        return int(time.time())
    try:
        return int(parsedate_to_datetime(s).timestamp())
    except Exception:
        try:
            return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
        except Exception:
            return int(time.time())


def parse_feed(xml_text):
    """Reads RSS or Atom text. Returns a list of {title, link, summary, ts}."""
    root = ET.fromstring(xml_text)
    out = []
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag not in ("item", "entry"):
            continue
        d = {}
        for ch in el:
            t = ch.tag.split("}")[-1]
            if t == "title":
                d["title"] = _clean(ch.text)
            elif t == "link":
                d["link"] = (ch.text or ch.attrib.get("href", "")).strip()
            elif t in ("description", "summary") and "summary" not in d:
                d["summary"] = _clean(ch.text)[:300]
            elif t in ("pubDate", "published", "updated", "date") and "ts" not in d:
                d["ts"] = _ts(ch.text)
        if d.get("title") and d.get("link"):
            d.setdefault("summary", "")
            d.setdefault("ts", int(time.time()))
            out.append(d)
    return out


def _http(url, timeout=10):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0 NAXIS/1.0",
        "Accept": "application/rss+xml, application/xml, text/xml, */*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(2_000_000).decode("utf-8", "replace")


def fetch_all(conn, fetch=None, feeds=None):
    """Downloads every feed (failures are skipped, not fatal). Returns (new_items, failed_feeds)."""
    fetch = fetch or _http
    bases = {r["symbol"][:-4] if r["symbol"].endswith("USDT") else r["symbol"][:-3]
             for r in conn.execute("SELECT symbol FROM market_latest")}
    new = failed = 0
    for name, url in (feeds or config.NEWS_FEEDS):
        try:
            items = parse_feed(fetch(url))
        except Exception as e:
            failed += 1
            db.add_issue(conn, "news:" + name, e)
            continue
        for it in items[:60]:
            text = it["title"] + ". " + it["summary"]
            sent, flags = analyse_text(text)
            syms = match_symbols(it["title"] + " " + it["summary"], bases)
            cur = conn.execute("INSERT OR IGNORE INTO news(ts,source,title,link,summary,sentiment,flags,symbols) "
                               "VALUES(?,?,?,?,?,?,?,?)",
                               (it["ts"], name, it["title"], it["link"], it["summary"], sent,
                                ",".join(flags), "," + ",".join(syms) + "," if syms else ""))
            new += cur.rowcount
    conn.commit()
    return new, failed


def base_of(symbol):
    return symbol[:-4] if symbol.endswith("USDT") else symbol[:-3]


def news_for_symbol(conn, symbol, limit=10):
    b = base_of(symbol)
    return [dict(r) for r in conn.execute(
        "SELECT id,ts,source,title,link,sentiment,flags,symbols FROM news WHERE symbols LIKE ? "
        "ORDER BY ts DESC LIMIT ?", ("%," + b + ",%", limit))]


def latest_news(conn, limit=30):
    return [dict(r) for r in conn.execute(
        "SELECT id,ts,source,title,link,sentiment,flags,symbols FROM news ORDER BY ts DESC LIMIT ?", (limit,))]


def news_score(conn, symbol, now=None, hours=3):
    """Average sentiment of recent news about this coin (+ half weight for market-wide news)."""
    now = now or int(time.time())
    since = now - hours * 3600
    b = base_of(symbol)
    rows = conn.execute("SELECT sentiment, symbols FROM news WHERE ts>=? AND ts<=?", (since, now)).fetchall()
    own = [r["sentiment"] for r in rows if ("," + b + ",") in (r["symbols"] or "")]
    mkt = [r["sentiment"] for r in rows if ",MARKET," in (r["symbols"] or "")]
    s = (sum(own) / len(own) if own else 0.0) + 0.5 * (sum(mkt) / len(mkt) if mkt else 0.0)
    return max(-1.0, min(1.0, s))


class NewsIndex:
    """Fast news-score lookups at any past time (used when testing 'does news help?')."""

    def __init__(self, conn):
        self.by = {}
        for r in conn.execute("SELECT ts, sentiment, symbols FROM news ORDER BY ts"):
            for b in [x for x in (r["symbols"] or "").split(",") if x]:
                self.by.setdefault(b, []).append((r["ts"], r["sentiment"]))
        self.total = sum(len(v) for v in self.by.values())

    def _avg(self, key, ts, hours):
        arr = self.by.get(key, [])
        lo = bisect.bisect_left(arr, (ts - hours * 3600, -9))
        hi = bisect.bisect_right(arr, (ts, 9))
        seg = arr[lo:hi]
        return sum(s for _, s in seg) / len(seg) if seg else 0.0

    def score(self, base, ts, hours=3):
        return max(-1.0, min(1.0, self._avg(base, ts, hours) + 0.5 * self._avg("MARKET", ts, hours)))


def risk_alerts(conn, now=None):
    """Warn about bad news (hack, ban, delisting, legal) for coins you hold."""
    now = now or int(time.time())
    made = 0
    for p in conn.execute("SELECT id, symbol FROM paper_positions WHERE status='open'").fetchall():
        b = base_of(p["symbol"])
        for n in conn.execute("SELECT id,title,flags FROM news WHERE ts>=? AND symbols LIKE ?",
                              (now - 3 * 3600, "%," + b + ",%")):
            hit = RISK_FLAGS.intersection((n["flags"] or "").split(","))
            if hit:
                if db.add_alert(conn, "high", "news", p["symbol"], f"News risk ({', '.join(sorted(hit))}) for {p['symbol']}",
                                n["title"], ref=f"news:{n['id']}:{p['id']}"):
                    made += 1
    return made
