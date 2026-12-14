"""CoinDCX public market data: safe downloading, validation and storing. No account, no keys."""
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config, db


class ApiError(Exception):
    pass


class SymbolNotFound(ApiError):
    """The exchange does not list this coin."""


STABLES = {"USDT", "USDC", "FDUSD", "TUSD", "USDP", "DAI", "BUSD", "USDD", "EUR", "GBP", "AEUR", "PYUSD", "USD1"}


TF_SEC = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400, "1d": 86400, "1w": 604800}
KUCOIN_TYPES = {"1m": ("1min", 60), "5m": ("5min", 300), "15m": ("15min", 900), "30m": ("30min", 1800), "1h": ("1hour", 3600),
                "4h": ("4hour", 14400), "1d": ("1day", 86400), "1w": ("1week", 604800)}


class Client:
    """Talks to CoinDCX. `fetch` can be replaced (tests use fake data instead of the internet)."""

    def __init__(self, fetch=None, min_interval=0.2, price_source=None, candle_source=None):
        self._fetch = fetch or self._http
        self.price_source = price_source or os.environ.get("NAXIS_PRICE_SOURCE", "coindcx")
        self.candle_source = candle_source or os.environ.get("NAXIS_CANDLE_SOURCE", "binance")
        self.inr_rate = None
        self.last_prices = {}
        self.last_rejected = []
        self.symbol_feed = {}
        self._bhost = 0
        self.min_interval = min_interval
        self._last = 0.0
        self._lock = threading.Lock()
        self.pairs = {}
        self.rejected = 0

    @staticmethod
    def _http(url, timeout=10):
        req = urllib.request.Request(url, headers={"User-Agent": "NAXIS/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read(8_000_000).decode("utf-8")
        except urllib.error.HTTPError as e:
            raise IOError(f"HTTP {e.code} {e.reason}") from None

    def get_json(self, url, params=None, retries=2):
        if params:
            url = url + "?" + urllib.parse.urlencode(params)
        last = None
        for attempt in range(retries + 1):
            with self._lock:  # rate limit: never faster than min_interval between calls
                wait = self.min_interval - (time.time() - self._last)
                if wait > 0:
                    time.sleep(wait)
                self._last = time.time()
            try:
                return json.loads(self._fetch(url))
            except Exception as e:  # network error, bad JSON, timeout...
                last = e
                time.sleep(0.5 * (attempt + 1))
        raise ApiError(f"{url} failed: {last}")

    def load_pairs(self):
        """Map like BTCUSDT -> B-BTC_USDT. Falls back to a naming rule if the call fails."""
        try:
            data = self.get_json(config.API + "/exchange/v1/markets_details")
            for d in data:
                self.pairs[d["coindcx_name"]] = d["pair"]
        except Exception:
            pass
        return len(self.pairs)

    def pair_of(self, symbol):
        if symbol in self.pairs:
            return self.pairs[symbol]
        if symbol.endswith("INR"):
            return "I-" + symbol[:-3] + "_INR"
        return "B-" + symbol[:-4] + "_USDT"

    def _coindcx_tickers(self):
        """All USDT and INR pairs. Returns (valid_rows, number_of_rejected_rows)."""
        data = self.get_json(config.API + "/exchange/ticker")
        if not isinstance(data, list):
            raise ApiError("ticker: unexpected format")
        out, bad = [], 0
        self.last_rejected = []
        for t in data:
            m = "?"
            try:
                m = str(t["market"])
                if not (m.endswith("USDT") or m.endswith("INR")):
                    continue
                price = float(t.get("last_price") or 0)
                bid, ask = float(t.get("bid") or 0), float(t.get("ask") or 0)
                if price <= 0 and bid > 0 and ask > 0:
                    price = (bid + ask) / 2          # no recent trade, but live quotes exist: still list the coin
                vol = float(t.get("volume") or 0)
                if price < 0 or vol < 0:                  # a coin with no trades and no quotes is still listed (price 0)
                    raise ValueError("bad numbers")
                out.append({"symbol": m, "price": price, "bid": bid, "ask": ask, "volume_quote": vol * price,
                            "change_24h": float(t.get("change_24_hour") or 0)})
            except (KeyError, ValueError, TypeError) as e:
                bad += 1
                if len(self.last_rejected) < 10:
                    self.last_rejected.append(f"{m} ({e})")
        self.rejected += bad
        return out, bad

    def _coindcx_candles(self, symbol, interval="5m", limit=200, use_limit=True):
        params = {"pair": self.pair_of(symbol), "interval": interval}
        if use_limit:
            params["limit"] = limit
        data = self.get_json(config.PUB + "/market_data/candles", params, retries=0)
        if not isinstance(data, list):
            raise ApiError("candles: unexpected format")
        rows, seen = [], set()
        for k in data:
            try:
                ts = int(k["time"])
                ts = ts // 1000 if ts > 10 ** 11 else ts
                o, h, l, c, v = (float(k[x]) for x in ("open", "high", "low", "close", "volume"))
                if min(o, h, l, c) <= 0 or v < 0 or h < max(o, c, l) * 0.9999 or l > min(o, c, h) * 1.0001:
                    raise ValueError("inconsistent candle")
                if ts in seen:
                    continue
                seen.add(ts)
                rows.append((ts, o, h, l, c, v))
            except (KeyError, ValueError, TypeError):
                self.rejected += 1
        rows.sort()
        return rows

    def _coindcx_orderbook(self, symbol, depth=10):
        """Share of buy orders among the top `depth` buy and sell orders (0.5 = balanced)."""
        d = self.get_json(config.PUB + "/market_data/orderbook", {"pair": self.pair_of(symbol)})

        def side(x, desc):
            items = x.items() if isinstance(x, dict) else x
            lv = sorted(((float(p), float(q)) for p, q in items), reverse=desc)[:depth]
            return sum(q for _, q in lv)

        b, a = side(d["bids"], True), side(d["asks"], False)
        return b / (a + b) if a + b > 0 else 0.5

    # ---------------------------------------------------------------- Binance public market data (no key)
    BINANCE_HOSTS = ["https://api.binance.com", "https://data-api.binance.vision", "https://api1.binance.com",
                     "https://api2.binance.com"]

    def _binance_get(self, path, params=None):
        errors = []
        for k in range(len(self.BINANCE_HOSTS)):
            host = self.BINANCE_HOSTS[(self._bhost + k) % len(self.BINANCE_HOSTS)]
            try:
                out = self.get_json(host + path, params, retries=0)
                self._bhost = (self._bhost + k) % len(self.BINANCE_HOSTS)
                return out
            except ApiError as e:
                if "HTTP 400" in str(e):      # the host answered: this coin simply is not listed there
                    raise SymbolNotFound(f"{params.get('symbol') if params else path} is not listed on Binance")
                errors.append(str(e)[:120])
        raise ApiError("Binance unreachable: " + " | ".join(errors))

    def _binance_tickers(self):
        data = self._binance_get("/api/v3/ticker/24hr")
        if not isinstance(data, list):
            raise ApiError("binance ticker: unexpected format")
        out, bad = [], 0
        for t in data:
            try:
                s = str(t["symbol"])
                if not s.endswith("USDT"):
                    continue
                price = float(t["lastPrice"])
                if price <= 0:
                    raise ValueError("bad price")
                out.append({"symbol": s, "price": price, "bid": float(t.get("bidPrice") or 0), "ask": float(t.get("askPrice") or 0),
                            "volume_quote": float(t.get("quoteVolume") or 0), "change_24h": float(t.get("priceChangePercent") or 0)})
            except (KeyError, ValueError, TypeError):
                bad += 1
        self.rejected += bad
        return out, bad

    def _binance_symbol(self, symbol):
        """CoinDCX INR coins are measured on the matching Binance USDT market (same coin, same movements)."""
        return symbol[:-3] + "USDT" if symbol.endswith("INR") else symbol

    def _scale_for(self, symbol):
        if symbol.endswith("INR"):
            if not self.inr_rate:
                raise ApiError("USDT/INR rate unknown yet (the ticker has to run first)")
            return self.inr_rate
        return 1.0

    def _check_row(self, ts, o, h, l, c, v):
        if min(o, h, l, c) <= 0 or v < 0 or h < max(o, c, l) * 0.9999 or l > min(o, c, h) * 1.0001:
            raise ValueError("inconsistent candle")

    def _klines_rows(self, data, symbol):
        """Binance-style klines: [openTime, open, high, low, close, volume, ...] (Binance and MEXC share this format)."""
        if not isinstance(data, list):
            raise ApiError("klines: unexpected format")
        scale = self._scale_for(symbol)
        rows, seen = [], set()
        for k in data:
            try:
                ts = int(k[0]) // 1000
                o, h, l, c, v = (float(x) for x in k[1:6])
                self._check_row(ts, o, h, l, c, v)
                if ts in seen:
                    continue
                seen.add(ts)
                rows.append((ts, o * scale, h * scale, l * scale, c * scale, v))
            except (IndexError, KeyError, ValueError, TypeError):
                self.rejected += 1
        rows.sort()
        return rows

    def _binance_candles(self, symbol, interval="5m", limit=500):
        data = self._binance_get("/api/v3/klines", {"symbol": self._binance_symbol(symbol), "interval": interval,
                                                    "limit": min(limit, 1000)})
        return self._klines_rows(data, symbol)

    def _binance_orderbook(self, symbol, depth=10):
        d = self._binance_get("/api/v3/depth", {"symbol": self._binance_symbol(symbol), "limit": 20})
        b = sum(float(q) for _, q in d["bids"][:depth])
        a = sum(float(q) for _, q in d["asks"][:depth])
        return b / (a + b) if a + b > 0 else 0.5


    # ---------------------------------------------------------------- MEXC (lists many small coins; Binance-style API)
    MEXC_HOST = "https://api.mexc.com"

    def _mexc_get(self, path, params=None):
        try:
            return self.get_json(self.MEXC_HOST + path, params, retries=0)
        except ApiError as e:
            if "HTTP 400" in str(e):
                raise SymbolNotFound(f"{params.get('symbol') if params else path} is not listed on MEXC")
            raise

    def _mexc_candles(self, symbol, interval="5m", limit=500):
        interval = {"1h": "60m", "1w": "1W"}.get(interval, interval)       # MEXC names these differently
        data = self._mexc_get("/api/v3/klines", {"symbol": self._binance_symbol(symbol), "interval": interval,
                                                 "limit": min(limit, 1000)})
        return self._klines_rows(data, symbol)

    def _mexc_orderbook(self, symbol, depth=10):
        d = self._mexc_get("/api/v3/depth", {"symbol": self._binance_symbol(symbol), "limit": 20})
        b = sum(float(q) for _, q in d["bids"][:depth])
        a = sum(float(q) for _, q in d["asks"][:depth])
        return b / (a + b) if a + b > 0 else 0.5

    # ---------------------------------------------------------------- KuCoin (CoinDCX sources many small coins from it)
    KUCOIN_HOST = "https://api.kucoin.com"

    def _kucoin_symbol(self, symbol):
        base = symbol[:-3] if symbol.endswith("INR") else symbol[:-4]
        return base + "-USDT"

    def _kucoin_get(self, path, params):
        d = self.get_json(self.KUCOIN_HOST + path, params, retries=0)
        if not isinstance(d, dict) or str(d.get("code")) != "200000":
            msg = d.get("msg") if isinstance(d, dict) else "unexpected format"
            raise SymbolNotFound(f"KuCoin: {msg}")
        return d["data"]

    def _kucoin_candles(self, symbol, interval="5m", limit=500):
        now = int(time.time())
        ktype, sec = KUCOIN_TYPES.get(interval, KUCOIN_TYPES["5m"])
        data = self._kucoin_get("/api/v1/market/candles", {"type": ktype, "symbol": self._kucoin_symbol(symbol),
                                                           "startAt": now - min(limit, 1500) * sec - sec, "endAt": now + sec})
        scale = self._scale_for(symbol)
        rows, seen = [], set()
        for k in data:          # KuCoin order: [time, open, CLOSE, HIGH, LOW, volume, turnover], newest first
            try:
                ts = int(k[0])
                o, c, h, l, v = (float(x) for x in k[1:6])
                self._check_row(ts, o, h, l, c, v)
                if ts in seen:
                    continue
                seen.add(ts)
                rows.append((ts, o * scale, h * scale, l * scale, c * scale, v))
            except (IndexError, KeyError, ValueError, TypeError):
                self.rejected += 1
        rows.sort()
        return rows

    def _kucoin_orderbook(self, symbol, depth=10):
        d = self._kucoin_get("/api/v1/market/orderbook/level2_20", {"symbol": self._kucoin_symbol(symbol)})
        b = sum(float(x[1]) for x in d["bids"][:depth])
        a = sum(float(x[1]) for x in d["asks"][:depth])
        return b / (a + b) if a + b > 0 else 0.5

    # ---------------------------------------------------------------- public methods used by the rest of NAXIS
    def tickers(self):
        """Live prices for all coins. CoinDCX by default (exact for your account); falls back to Binance if it fails."""
        order = ["coindcx", "binance"] if self.price_source == "coindcx" else ["binance", "coindcx"]
        last = None
        for src in order:
            try:
                rows, bad = self._coindcx_tickers() if src == "coindcx" else self._binance_tickers()
                self.last_price_source = src
                self.last_prices = {r["symbol"]: r["price"] for r in rows}
                for r in rows:
                    if r["symbol"] == "USDTINR":
                        self.inr_rate = r["price"]
                return rows, bad
            except Exception as e:
                last = e
        raise ApiError(f"no live price source worked: {last}")

    def prices_for(self, symbols):
        """Cheap price check for the coins you hold (used by the stop-loss guard every few seconds)."""
        if self.price_source == "binance" and symbols and all(s.endswith("USDT") for s in symbols):
            d = self._binance_get("/api/v3/ticker/price", {"symbols": json.dumps(list(symbols), separators=(",", ":"))})
            return {x["symbol"]: float(x["price"]) for x in d}
        rows, _ = self.tickers()
        want = set(symbols)
        return {r["symbol"]: r["price"] for r in rows if r["symbol"] in want}

    def candles(self, symbol, interval="5m", limit=200):
        return self._binance_candles(symbol, interval, limit) if self.candle_source == "binance" \
            else self._coindcx_candles(symbol, interval, limit)

    FEED_ORDER = ["binance", "kucoin", "mexc", "coindcx"]

    def _feed_candles(self, feed, symbol, interval, limit):
        if feed == "binance":
            return self._binance_candles(symbol, interval, limit)
        if feed == "kucoin":
            return self._kucoin_candles(symbol, interval, limit)
        if feed == "mexc":
            return self._mexc_candles(symbol, interval, limit)
        try:
            return self._coindcx_candles(symbol, interval, limit)
        except ApiError:
            return self._coindcx_candles(symbol, interval, limit, use_limit=False)

    def candles_any(self, symbol, interval="5m", limit=200):
        """Candles from the first feed that has the coin: Binance, KuCoin, MEXC, then CoinDCX (your preferred feed goes first).
        Only fresh candles are accepted, and the price must match CoinDCX (so a different coin with the same name is rejected).
        Returns (rows, feed_name). Raises ApiError with a plain explanation if no feed has the coin."""
        order = [self.candle_source] + [f for f in self.FEED_ORDER if f != self.candle_source]
        problems = []
        for feed in order:
            try:
                rows = self._feed_candles(feed, symbol, interval, limit)
                if not rows:
                    raise ApiError("no usable candles")
                age = time.time() - rows[-1][0]
                if age > 1800:
                    raise ApiError(f"candles are stale (newest is {int(age // 3600)}h old)")
                ref = self.last_prices.get(symbol)
                if feed != "coindcx" and ref and abs(rows[-1][4] / ref - 1) > config.PRICE_MATCH_TOL:
                    raise ApiError("price does not match CoinDCX: probably a different coin with the same name")
                self.symbol_feed[symbol] = feed
                return rows, feed
            except Exception as e:      # a feed that misbehaves in any way is simply skipped
                problems.append(f"{feed}: {str(e)[:80]}")
        raise ApiError("; ".join(problems))

    def candles_tf(self, symbol, tf, limit=300):
        """Candles for any chart time frame (1m, 5m, 15m, 30m, 1h, 4h, 1d, 1w). Returns (rows, feed_name). Same safety checks as candles_any,
        but a daily or weekly candle is allowed to be older, because it opened that long ago."""
        if tf not in TF_SEC:
            raise ApiError("unknown time frame")
        if tf == "5m":
            return self.candles_any(symbol, "5m", limit)
        first = self.symbol_feed.get(symbol) or self.candle_source
        order = [first] + [f for f in self.FEED_ORDER if f != first]
        problems = []
        for feed in order:
            try:
                rows = self._feed_candles(feed, symbol, tf, limit)
                if not rows:
                    raise ApiError("no usable candles")
                age = time.time() - rows[-1][0]
                if age > TF_SEC[tf] + 1800:
                    raise ApiError("candles are stale")
                ref = self.last_prices.get(symbol)
                if feed != "coindcx" and ref and abs(rows[-1][4] / ref - 1) > config.PRICE_MATCH_TOL:
                    raise ApiError("price does not match CoinDCX")
                return rows, feed
            except Exception as e:
                problems.append(f"{feed}: {str(e)[:60]}")
        raise ApiError("; ".join(problems))

    def orderbook_for(self, symbol, feed=None):
        feed = feed or self.symbol_feed.get(symbol) or self.candle_source
        if feed == "kucoin":
            return self._kucoin_orderbook(symbol)
        if feed == "mexc":
            return self._mexc_orderbook(symbol)
        if feed == "binance":
            return self._binance_orderbook(symbol)
        return self._coindcx_orderbook(symbol)

    def book_for(self, symbol, feed=None, depth=25):
        """The whole order book (not only a ratio): {"bids": [[price, qty]...], "asks": [[price, qty]...]}, best price first."""
        from .orderbook import normalize
        feed = feed or self.symbol_feed.get(symbol) or self.candle_source
        if feed == "kucoin":
            d = self._kucoin_get("/api/v1/market/orderbook/level2_20", {"symbol": self._kucoin_symbol(symbol)})
        elif feed == "mexc":
            d = self._mexc_get("/api/v3/depth", {"symbol": self._binance_symbol(symbol), "limit": 50})
        elif feed == "binance":
            d = self._binance_get("/api/v3/depth", {"symbol": self._binance_symbol(symbol), "limit": 50})
        else:
            d = self.get_json(config.PUB + "/market_data/orderbook", {"pair": self.pair_of(symbol)})
        return normalize(d["bids"], d["asks"], depth)

    def trades_for(self, symbol, feed=None, limit=100):
        """Recent trades that really happened: [{id, ts, price, qty, side}], side = who started it ('buy' = a buyer hit the sellers)."""
        feed = feed or self.symbol_feed.get(symbol) or self.candle_source
        out = []
        if feed == "kucoin":
            for t in self._kucoin_get("/api/v1/market/histories", {"symbol": self._kucoin_symbol(symbol)}) or []:
                ts = float(t["time"]) / 1e9
                out.append({"id": str(t.get("sequence", t["time"])), "ts": ts, "price": float(t["price"]), "qty": float(t["size"]), "side": "buy" if t["side"] == "buy" else "sell"})
        elif feed in ("binance", "mexc"):
            get = self._binance_get if feed == "binance" else self._mexc_get
            for t in get("/api/v3/trades", {"symbol": self._binance_symbol(symbol), "limit": limit}) or []:
                out.append({"id": str(t["id"]), "ts": float(t["time"]) / 1000.0, "price": float(t["price"]), "qty": float(t["qty"]), "side": "sell" if t.get("isBuyerMaker") else "buy"})
        else:
            for t in self.get_json(config.PUB + "/market_data/trade_history", {"pair": self.pair_of(symbol), "limit": limit}) or []:
                ts = float(t["T"]) / 1000.0
                out.append({"id": f"{t['T']}:{t['p']}:{t['q']}", "ts": ts, "price": float(t["p"]), "qty": float(t["q"]), "side": "sell" if t.get("m") else "buy"})
        out = [t for t in out if t["price"] > 0 and t["qty"] > 0]
        return sorted(out, key=lambda t: t["ts"])

    def orderbook_ratio(self, symbol, depth=10):
        return self._binance_orderbook(symbol, depth) if self.candle_source == "binance" \
            else self._coindcx_orderbook(symbol, depth)


def store_tickers(conn, rows, now=None, snapshot=False):
    now = now or int(time.time())
    conn.executemany(
        "INSERT INTO market_latest(symbol,ts,price,volume_quote,change_24h,bid,ask) VALUES(?,?,?,?,?,?,?) "
        "ON CONFLICT(symbol) DO UPDATE SET ts=excluded.ts, price=excluded.price, volume_quote=excluded.volume_quote, "
        "change_24h=excluded.change_24h, bid=excluded.bid, ask=excluded.ask",
        [(r["symbol"], now, r["price"], r["volume_quote"], r["change_24h"], r["bid"], r["ask"]) for r in rows])
    if snapshot:
        conn.executemany("INSERT INTO market_snapshots(ts,symbol,price,volume_quote,change_24h) VALUES(?,?,?,?,?)",
                         [(now, r["symbol"], r["price"], r["volume_quote"], r["change_24h"]) for r in rows])
    conn.commit()


def store_candles(conn, symbol, rows, interval="5m"):
    conn.executemany("INSERT OR REPLACE INTO candles(symbol,interval,ts,open,high,low,close,volume) VALUES(?,?,?,?,?,?,?,?)",
                     [(symbol, interval) + tuple(r) for r in rows])
    conn.commit()


def inr_rate(conn):
    row = conn.execute("SELECT price FROM market_latest WHERE symbol='USDTINR'").fetchone()
    return row["price"] if row and row["price"] > 1 else config.DEFAULT_INR_RATE


def liquid_symbols(conn, top_n=None, now=None):
    """Most liquid pairs with a tight spread, so you never get trapped in a coin you cannot sell."""
    now = now or time.time()
    rate = inr_rate(conn)
    out = []
    for r in conn.execute("SELECT symbol, volume_quote, bid, ask FROM market_latest WHERE ts >= ?", (now - 600,)):
        inr = r["symbol"].endswith("INR")
        base = r["symbol"][:-3] if inr else r["symbol"][:-4]
        if base in STABLES:
            continue
        vol_usdt = r["volume_quote"] / rate if inr else r["volume_quote"]
        if vol_usdt < config.MIN_VOLUME_USDT or r["bid"] <= 0 or r["ask"] <= 0:
            continue
        if (r["ask"] - r["bid"]) / r["ask"] > config.MAX_SPREAD:
            continue
        out.append((vol_usdt, r["symbol"]))
    out.sort(reverse=True)
    syms = [s for _, s in out]
    return syms[:top_n] if top_n else syms


def small_symbols(conn, n=None, exclude=(), now=None):
    """Thin-market coins worth scanning: enough volume to trade, spread under 2.5%, one pair per coin."""
    now = now or time.time()
    rate = inr_rate(conn)
    best = {}
    for r in conn.execute("SELECT symbol, volume_quote, bid, ask FROM market_latest WHERE ts >= ?", (now - 600,)):
        inr = r["symbol"].endswith("INR")
        base = r["symbol"][:-3] if inr else r["symbol"][:-4]
        vol = r["volume_quote"] / rate if inr else r["volume_quote"]
        if base in STABLES or r["symbol"] in exclude or vol < config.SMALL_MIN_VOLUME_USDT or r["bid"] <= 0 or r["ask"] <= 0:
            continue
        if (r["ask"] - r["bid"]) / r["ask"] > config.SMALL_MAX_SPREAD:
            continue
        if base not in best or vol > best[base][0]:
            best[base] = (vol, r["symbol"])
    out = [s for _, s in sorted(best.values(), reverse=True)]
    return out[:n] if n else out


def load_arrays(conn, symbol, limit=500, interval="5m"):
    rows = conn.execute("SELECT ts,open,high,low,close,volume FROM candles WHERE symbol=? AND interval=? "
                        "ORDER BY ts DESC LIMIT ?", (symbol, interval, limit)).fetchall()
    rows.reverse()
    return {"ts": [r[0] for r in rows], "o": [r[1] for r in rows], "h": [r[2] for r in rows],
            "l": [r[3] for r in rows], "c": [r[4] for r in rows], "v": [r[5] for r in rows]}


def client_from_settings(conn, fetch=None, min_interval=0.2):
    from . import db
    return Client(fetch=fetch, min_interval=min_interval,
                  price_source=os.environ.get("NAXIS_PRICE_SOURCE") or db.get_setting(conn, "price_source", "coindcx"),
                  candle_source=os.environ.get("NAXIS_CANDLE_SOURCE") or db.get_setting(conn, "candle_source", "binance"))


# ---------------------------------------------------------------- charts built from live prices
# Some coins exist only on CoinDCX and no exchange offers candles for them. NAXIS builds 5-minute candles
# from the live prices it sees. They start empty and fill in while NAXIS runs. They have no volume.
def live_set(conn):
    try:
        return set(json.loads(db.get_setting(conn, "live_symbols", "[]")))
    except Exception:
        return set()


def add_live(conn, symbol):
    s = live_set(conn)
    if symbol not in s and len(s) < 150:
        s.add(symbol)
        db.set_setting(conn, "live_symbols", json.dumps(sorted(s)))


def remove_live(conn, symbol):
    s = live_set(conn)
    if symbol in s:
        s.discard(symbol)
        db.set_setting(conn, "live_symbols", json.dumps(sorted(s)))


def update_live_candles(conn, rows, symbols, now=None, state=None):
    """rows: [{'symbol','price'}]. Updates the forming 5-minute candle of each symbol in `symbols`."""
    now = int(now or time.time())
    bucket = now // 300 * 300
    state = state if state is not None else {}
    n = 0
    for r in rows:
        s = r["symbol"]
        if s not in symbols:
            continue
        p = r["price"]
        if p <= 0:
            continue
        cur = state.get(s)
        if cur is None or cur[0] != bucket:
            ex = conn.execute("SELECT open,high,low FROM candles WHERE symbol=? AND interval='5m' AND ts=?", (s, bucket)).fetchone()
            cur = [bucket, ex[0], ex[1], ex[2], p] if ex else [bucket, p, p, p, p]
        cur[2] = max(cur[2], p)
        cur[3] = min(cur[3], p)
        cur[4] = p
        state[s] = cur
        conn.execute("INSERT OR REPLACE INTO candles(symbol,interval,ts,open,high,low,close,volume) VALUES(?,?,?,?,?,?,?,0)",
                     (s, "5m", bucket, cur[1], cur[2], cur[3], cur[4]))
        n += 1
    conn.commit()
    return n
