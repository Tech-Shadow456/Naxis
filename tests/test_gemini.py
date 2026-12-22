import json
import time
from unittest.mock import MagicMock, patch

from app import gemini, secrets_store
from tests.helpers import Base


def _fake_response(text):
    body = json.dumps({"candidates": [{"content": {"parts": [{"text": text}]}}]}).encode()
    cm = MagicMock()
    cm.read.return_value = body
    ctx = MagicMock()
    ctx.__enter__.return_value = cm
    return ctx


class GeminiTests(Base):
    def test_no_key_configured_gives_a_clear_error_not_a_crash(self):
        with self.assertRaises(ValueError) as cm:
            gemini.opinion(self.conn, "SOLUSDT", {})
        self.assertIn("API key", str(cm.exception))

    def test_key_is_encrypted_at_rest_never_stored_plain(self):
        gemini.set_api_key(self.conn, "AIzaSyTEST1234567890")
        from app import db
        stored = db.get_setting(self.conn, "gemini_api_key", "")
        self.assertNotIn("AIzaSyTEST1234567890", stored)
        self.assertTrue(stored.startswith(secrets_store.PREFIX))
        self.assertEqual(gemini.api_key(self.conn), "AIzaSyTEST1234567890")       # decrypts correctly for actual use

    def test_parses_up_down_expired_from_the_model_reply(self):
        gemini.set_api_key(self.conn, "k")
        cases = [("UP - strong real buying and an uptrend", "UP"),
                 ("DOWN - RSI is overbought and selling dominates", "DOWN"),
                 ("EXPIRED - nothing decisive in either direction", "EXPIRED"),
                 ("up, volume confirms it", "UP")]
        for text, want in cases:
            with patch("urllib.request.urlopen", return_value=_fake_response(text)):
                label, probs, raw = gemini.opinion(self.conn, "SOLUSDT", {"trend": "up"})
            self.assertEqual(label, want)
            self.assertAlmostEqual(sum(probs), 1.0, places=2)
            self.assertEqual(raw, text)

    def test_unreadable_reply_is_a_value_error_not_a_crash(self):
        gemini.set_api_key(self.conn, "k")
        cm = MagicMock(); cm.read.return_value = b"{}"
        ctx = MagicMock(); ctx.__enter__.return_value = cm
        with patch("urllib.request.urlopen", return_value=ctx):
            with self.assertRaises(ValueError):
                gemini.opinion(self.conn, "SOLUSDT", {})


class GeminiServerTests(Base):
    def setUp(self):
        super().setUp()
        from app import scanner
        self.conn.execute("INSERT INTO scores(symbol,ts,score,trend,rsi,ret_1h,vol_ratio,ob_ratio) VALUES"
                          "('SOLUSDT',?,70,'up',55,1.2,1.8,0.6)", (int(time.time()),))
        now = int(time.time())
        self.conn.execute("INSERT INTO candles(symbol,interval,ts,open,high,low,close,volume) VALUES"
                          "('SOLUSDT','5m',?,1,1,1,1,1),('SOLUSDT','5m',?,1,1,1,1,1)", (now - 300, now))
        self.conn.commit()

    def test_opinion_endpoint_records_a_scored_prediction_under_its_own_source(self):
        from app import gemini as gem, server
        gem.set_api_key(self.conn, "k")
        with patch("urllib.request.urlopen", return_value=_fake_response("UP - real flow and trend agree")):
            r = server.post_gemini_opinion(self.conn, {"symbol": "solusdt"}, None)
        self.assertEqual(r["opinion"], "UP")
        row = self.conn.execute("SELECT * FROM predictions WHERE source='gemini'").fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["label"], "UP")
        self.assertEqual(row["symbol"], "SOLUSDT")

    def test_settings_never_expose_the_raw_key(self):
        from app import gemini as gem, server
        gem.set_api_key(self.conn, "super-secret-key")
        out = server.api_gemini(self.conn, {}, None)
        self.assertEqual(out, {"has_key": True, "model": gem.model_name(self.conn)})
        self.assertNotIn("super-secret-key", json.dumps(out))


class GeminiKeyEndpointTests(Base):
    def test_saving_with_an_empty_key_box_keeps_the_existing_key(self):
        from app import gemini as gem, server
        gem.set_api_key(self.conn, "first-real-key")
        server.post_gemini_key(self.conn, {"key": "", "model": "gemini-2.5-flash"}, None)
        self.assertEqual(gem.api_key(self.conn), "first-real-key")
        self.assertEqual(gem.model_name(self.conn), "gemini-2.5-flash")

    def test_saving_a_new_key_replaces_the_old_one(self):
        from app import gemini as gem, server
        gem.set_api_key(self.conn, "old-key")
        server.post_gemini_key(self.conn, {"key": "new-key"}, None)
        self.assertEqual(gem.api_key(self.conn), "new-key")
