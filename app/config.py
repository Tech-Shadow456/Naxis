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

# Break-even: how far a coin must still rise after you buy just to cover fees, GST and TDS (about 2.2%)
BREAKEVEN_MOVE = (1 + BUY_COST) / (1 - SELL_COST) - 1

# Momentum alerts (your bot's rules). Every value can be changed on the Momentum page.
MOMENTUM_DEFAULTS = {
    "on": 1,                 # 1 = momentum detection on, 0 = off
    "notify": 1,             # 1 = momentum alerts make pop-ups and phone notifications, 0 = MUTED (still saved and judged, silently)
    "spike_1m": 2.5,         # % gain in 1 minute
    "gain_5m": 2.0,          # % gain in 5 minutes
    "gain_10m": 5.0,         # % gain in 10 minutes
    "gain_15m": 8.0,         # % gain in 15 minutes
    "climb_step": 1.0,       # gradual climb: each of 3 steps of 5 minutes must gain at least this %
    "cooldown_min": 0,       # 0 = no cooldown (an alert on every check while the rule matches). Set e.g. 15 to limit repeats
    "min_volume_usdt": 0.0,  # 0 = off. Set e.g. 20000 to skip coins trading less than this per day
    "max_spread_pct": 0.0,   # 0 = off. Set e.g. 2.5 to skip coins with a wide buy/sell gap or an old last price
    "inr": 0,                # 1 = also alert on INR pairs (they duplicate the USDT ones)
    "risk_on": 1,            # 1 = alerts for risky-looking coins carry a special WARNING with the reasons (the alert is still sent)
    "risk_volume_usdt": 20000.0,  # warn when the coin trades less than this per day
    "risk_spread_pct": 2.5,  # warn when the buy/sell gap is wider than this %
}
MOMENTUM_COIN_GAP_SEC = 300  # used only when the cooldown above is on: gap between two alerts for the same coin
MOMENTUM_LOOKBACK_SEC = 20 * 60

# Monitoring tiers. The "big" tier gets full candles, order book and predictions every TIER2_SEC seconds.
# EVERY OTHER COIN liquid enough to actually trade (passing the small-coin filters below) is covered too, in
# rotation, SMALL_PER_CYCLE of them each time tier2 runs -- there is no longer a hard cap on how many thin-market
# coins get scanned, only on how many are touched per cycle, so the PC and the exchange's rate limits stay safe.
# A bigger pool just means a longer wait before a given coin's turn comes back around.
TOP_N = int(os.environ.get("NAXIS_TOP_N", "50"))
MIN_VOLUME_USDT = 200000.0
MAX_SPREAD = 0.004
DEFAULT_INR_RATE = 85.0
# Small coins (thin markets): every one of them gets scanned eventually, a batch at a time, so the PC and the
# exchange's public API never get hit all at once.
SMALL_MIN_VOLUME_USDT = 20000.0
SMALL_MAX_SPREAD = 0.025
SMALL_PER_CYCLE = int(os.environ.get("NAXIS_SMALL_PER_CYCLE", "20"))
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
# Gemini (free tier): a second opinion, scored like everything else. The person brings their own key; NAXIS
# never pays for or ships one. If Google renames/retires this model, change it here or in Settings -- no code change needed.
GEMINI_MODEL = os.environ.get("NAXIS_GEMINI_MODEL", "gemini-2.0-flash")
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
