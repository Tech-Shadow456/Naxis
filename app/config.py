"""All NAXIS settings in one place. Plain Python, no extra packages needed."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def path(*parts):
    return os.path.join(ROOT, *parts)


# On a PC everything lives inside the NAXIS folder. On the phone the app sets NAXIS_HOME to its private storage.
HOME = os.environ.get("NAXIS_HOME", ROOT)
DATA_DIR = os.path.join(HOME, "data")
MODELS_DIR = os.path.join(HOME, "models")
BACKUP_DIR = os.path.join(HOME, "backups")
LOG_DIR = os.path.join(HOME, "logs")
STATIC_DIR = os.environ.get("NAXIS_STATIC", path("static"))
DB_PATH = os.environ.get("NAXIS_DB", os.path.join(DATA_DIR, "naxis.db"))

# CoinDCX public (no account, no keys) endpoints
API = "https://api.coindcx.com"
PUB = "https://public.coindcx.com"

# Dashboard is only reachable from this PC
HOST = "127.0.0.1"
PORT = int(os.environ.get("NAXIS_PORT", "8000"))

# CoinDCX costs: buy 0.5% fee + 18% GST on fee; sell the same + 1% TDS
BUY_COST = 0.005 * 1.18
SELL_COST = 0.005 * 1.18 + 0.01


def net_return(move):
    """Net result of a trade whose price moved by `move` (0.04 = +4%), after fees, GST, TDS. Before 30% tax."""
    return (1 + move) * (1 - SELL_COST) / (1 + BUY_COST) - 1


# Prediction question: within 60 minutes does price hit +4% first (UP), -2% first (DOWN), or neither (EXPIRED)?
UP_PCT = 0.04
DOWN_PCT = 0.02
CANDLE_SEC = 300
HORIZON_CANDLES = 12
HORIZON_SEC = CANDLE_SEC * HORIZON_CANDLES
WIN_NET = net_return(UP_PCT)
LOSS_NET = net_return(-DOWN_PCT)
EXPIRED_NET = net_return(0.0)

# Monitoring tiers (kept gentle for a 4 GB PC)
TOP_N = 30
MIN_VOLUME_USDT = 200000.0
MAX_SPREAD = 0.004
DEFAULT_INR_RATE = 85.0
# Small coins (thin markets): scanned in rotation so the PC and phone stay light
SMALL_MIN_VOLUME_USDT = 20000.0
SMALL_MAX_SPREAD = 0.025
SMALL_N = int(os.environ.get("NAXIS_SMALL_N", "40"))
SMALL_PER_CYCLE = 10
PRICE_MATCH_TOL = 0.15      # a candle feed whose price is >15% away from CoinDCX is probably a different coin with the same name
TICKER_SEC_IDLE = 15
TICKER_SEC_POSITIONS = 5
TIER2_SEC = 60
NEWS_SEC = 600
RESOLVE_SEC = 300
PRED_EVERY_SEC = 900
SNAPSHOT_EVERY_SEC = 300

# Optional local language model (Ollama). Never downloaded automatically.
BRAIN_URL = os.environ.get("NAXIS_BRAIN_URL", "http://127.0.0.1:11434")
BRAIN_MODEL = os.environ.get("NAXIS_BRAIN_MODEL", "qwen2.5:0.5b")

NEWS_FEEDS = [
    ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
    ("Cointelegraph", "https://cointelegraph.com/rss"),
    ("Decrypt", "https://decrypt.co/feed"),
    ("Bitcoin Magazine", "https://bitcoinmagazine.com/.rss/full/"),
    ("CryptoSlate", "https://cryptoslate.com/feed/"),
    ("The Block", "https://www.theblock.co/rss.xml"),
    ("Bitcoin.com News", "https://news.bitcoin.com/feed/"),
]
