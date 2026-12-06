import time
import unittest
from tests.helpers import Base
from app import news, paper

RSS = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Bitcoin surges as ETF approval nears</title><link>http://a/1</link><description>&lt;p&gt;Big rally&lt;/p&gt;</description>
<pubDate>Mon, 01 Jan 2024 10:00:00 GMT</pubDate></item>
<item><title>Exchange hacked, SOL drained and stolen</title><link>http://a/2</link><description>funds lost</description></item>
</channel></rss>"""
ATOM = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Regulators crackdown on crypto</title>
<link href="http://b/1"/><summary>SEC sues</summary><updated>2024-01-02T10:00:00Z</updated></entry></feed>"""


class TestNews(Base):
    def test_parse_rss_and_atom(self):
        r = news.parse_feed(RSS)
        self.assertEqual(len(r), 2)
        self.assertEqual(r[0]["summary"], "Big rally")
        self.assertEqual(r[0]["ts"], 1704103200)
        a = news.parse_feed(ATOM)
        self.assertEqual(a[0]["link"], "http://b/1")

    def test_sentiment_and_flags(self):
        s, f = news.analyse_text("Exchange hacked, funds stolen, price plunges")
        self.assertLess(s, 0)
        self.assertIn("HACK", f)
        s2, f2 = news.analyse_text("Bitcoin surges on ETF approval")
        self.assertGreater(s2, 0)
        self.assertIn("ETF", f2)

    def test_matching(self):
        bases = {"BTC", "SOL", "ETH"}
        self.assertEqual(news.match_symbols("Bitcoin and SOL rally", bases), ["BTC", "SOL"])
        self.assertEqual(news.match_symbols("The SEC acts", bases), ["MARKET"])
        self.assertEqual(news.match_symbols("Nothing here", bases), [])

    def test_fetch_all_dedupes_and_survives_failure(self):
        self.conn.execute("INSERT INTO market_latest(symbol,ts,price) VALUES('SOLUSDT',1,1),('BTCUSDT',1,1)")
        self.conn.commit()

        def fetch(url, timeout=10):
            if "bad" in url:
                raise IOError("down")
            return RSS
        feeds = [("A", "http://ok"), ("B", "http://bad")]
        new, failed = news.fetch_all(self.conn, fetch, feeds)
        self.assertEqual((new, failed), (2, 1))
        new2, _ = news.fetch_all(self.conn, fetch, feeds)
        self.assertEqual(new2, 0)

    def test_score_and_risk_alert_once(self):
        self.conn.execute("INSERT INTO market_latest(symbol,ts,price) VALUES('SOLUSDT',1,1)")
        self.conn.commit()
        news.fetch_all(self.conn, lambda u, timeout=10: RSS.replace("2024", "2099"), [("A", "http://ok")])
        self.conn.execute("UPDATE news SET ts=?", (int(time.time()),))
        self.conn.commit()
        self.assertLess(news.news_score(self.conn, "SOLUSDT"), 0)
        paper.open_position(self.conn, "SOLUSDT", 100, 1)
        self.assertEqual(news.risk_alerts(self.conn), 1)
        self.assertEqual(news.risk_alerts(self.conn), 0)

    def test_news_index_matches_live_score(self):
        self.conn.execute("INSERT INTO news(ts,source,title,link,sentiment,flags,symbols) VALUES(1000,'x','t','l',0.5,'',',SOL,')")
        self.conn.commit()
        idx = news.NewsIndex(self.conn)
        self.assertAlmostEqual(idx.score("SOL", 2000), 0.5)
        self.assertEqual(idx.score("SOL", 99999999), 0.0)


if __name__ == "__main__":
    unittest.main()
