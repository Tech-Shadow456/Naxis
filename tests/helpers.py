"""Shared test helpers. All data here is SYNTHETIC and used only to test that the code works.
It is never presented as real market performance."""
import json
import os
import random
import shutil
import tempfile
import time
import unittest

from app import config, db


def make_candles(n=600, start=100.0, seed=1, end_ts=None, vol=0.004, step=300):
    rnd = random.Random(seed)
    end_ts = end_ts or (int(time.time()) // step) * step - step
    ts0 = end_ts - (n - 1) * step
    p, out = start, []
    for i in range(n):
        o = p
        p = max(0.01, p * (1 + rnd.gauss(0, vol)))
        h = max(o, p) * (1 + abs(rnd.gauss(0, vol / 3)))
        l = min(o, p) * (1 - abs(rnd.gauss(0, vol / 3)))
        out.append((ts0 + i * step, o, h, l, p, 5 + rnd.random() * 10))
    return out


def fake_fetch_factory(candle_n=600, binance_down_hosts=(), coindcx_down=False):
    def fetch(url, timeout=10):
        if any(url.startswith(x) for x in binance_down_hosts):
            raise IOError("HTTP 451 blocked")
        if coindcx_down and "coindcx.com" in url:
            raise IOError("HTTP 503")
        if "/api/v3/ticker/24hr" in url:
            return json.dumps([
                {"symbol": "BTCUSDT", "lastPrice": "100", "bidPrice": "99.9", "askPrice": "100.1", "quoteVolume": "9000000", "priceChangePercent": "1.5"},
                {"symbol": "ETHUSDT", "lastPrice": "50", "bidPrice": "49.9", "askPrice": "50.1", "quoteVolume": "8000000", "priceChangePercent": "-2"},
                {"symbol": "USDCUSDT", "lastPrice": "1", "bidPrice": "1", "askPrice": "1.0001", "quoteVolume": "99000000", "priceChangePercent": "0"},
                {"symbol": "DEADUSDT", "lastPrice": "0", "bidPrice": "0", "askPrice": "0", "quoteVolume": "0", "priceChangePercent": "0"},
                {"symbol": "BTCEUR", "lastPrice": "1"}])
        if "/api/v3/ticker/price" in url:
            return json.dumps([{"symbol": "ETHUSDT", "price": "51.5"}])
        if "/api/v3/klines" in url and "symbol=NOBINUSDT" in url:
            raise IOError("HTTP 400 Bad Request")
        if "/api/v3/depth" in url and "symbol=NOBINUSDT" in url:
            raise IOError("HTTP 400 Bad Request")
        if "/api/v3/klines" in url:
            seed = sum(map(ord, url.split("symbol=")[1].split("&")[0])) % 1000
            lim = int(url.split("limit=")[1].split("&")[0]) if "limit=" in url else candle_n
            return json.dumps([[r[0] * 1000, str(r[1]), str(r[2]), str(r[3]), str(r[4]), str(r[5]), 0, "0", 1, "0", "0", "0"]
                               for r in make_candles(candle_n, seed=seed)[-lim:]])
        if "/api/v3/depth" in url:
            return json.dumps({"bids": [["99.9", "10"], ["99.8", "5"]], "asks": [["100.1", "5"], ["100.2", "5"]]})
        if url.endswith("/exchange/ticker") or "/exchange/ticker" in url:
            return json.dumps([
                {"market": "BTCUSDT", "last_price": "100", "bid": "99.9", "ask": "100.1", "volume": "50000", "change_24_hour": "1.5"},
                {"market": "ETHUSDT", "last_price": "50", "bid": "49.9", "ask": "50.1", "volume": "90000", "change_24_hour": "-2.0"},
                {"market": "SOLINR", "last_price": "8000", "bid": "7990", "ask": "8010", "volume": "5000", "change_24_hour": "0.5"},
                {"market": "USDTINR", "last_price": "85", "bid": "84.9", "ask": "85.1", "volume": "900000", "change_24_hour": "0"},
                {"market": "JUNKUSDT", "last_price": "-1", "bid": "0", "ask": "0", "volume": "5", "change_24_hour": "0"},
                {"market": "WIDEUSDT", "last_price": "10", "bid": "5", "ask": "15", "volume": "99999999", "change_24_hour": "0"},
                {"market": "BTCBTC", "last_price": "1", "volume": "1"},
                {"oops": 1}])
        if "markets_details" in url:
            return json.dumps([{"coindcx_name": "BTCUSDT", "pair": "B-BTC_USDT"}])
        if "/market_data/candles" in url:
            seed = sum(map(ord, url)) % 1000
            return json.dumps([{"time": r[0] * 1000, "open": r[1], "high": r[2], "low": r[3], "close": r[4], "volume": r[5]}
                               for r in make_candles(candle_n, seed=seed)])
        if "/market_data/orderbook" in url:
            return json.dumps({"bids": {"99.9": "10", "99.8": "5"}, "asks": {"100.1": "5", "100.2": "5"}})
        raise IOError("unknown url " + url)
    return fetch


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp, "test.db")
        self._old = (config.BACKUP_DIR, config.MODELS_DIR, config.DB_PATH)
        config.BACKUP_DIR = os.path.join(self.tmp, "backups")
        config.MODELS_DIR = os.path.join(self.tmp, "models")
        config.DB_PATH = self.db_path
        self.conn = db.init_db(self.db_path)

    def tearDown(self):
        self.conn.close()
        config.BACKUP_DIR, config.MODELS_DIR, config.DB_PATH = self._old
        shutil.rmtree(self.tmp, ignore_errors=True)
