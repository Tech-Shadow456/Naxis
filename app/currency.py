"""Display currency: show USDT prices as INR (or back). Display only: it multiplies by the USDT/INR price NAXIS already collects
from CoinDCX (the USDTINR market). No other price source is used."""
from . import db, market


def mode(conn):
    return "INR" if str(db.get_setting(conn, "display_currency", "USD")).upper() == "INR" else "USD"


def rate(conn):
    return market.inr_rate(conn)


def group(v, digits=2):
    return f"{v:,.{digits}f}"


def price_text(conn, symbol, p):
    """A price for a message. INR mode turns a USDT price into rupees; INR pairs are already rupees."""
    if symbol.endswith("INR") or mode(conn) == "INR":
        v = p if symbol.endswith("INR") else p * rate(conn)
        return "₹" + (group(v) if v >= 100 else f"{v:.6g}" if v < 1 else f"{v:.4f}".rstrip("0").rstrip("."))
    return f"{p:.8g}" if p < 1 else f"{p:,.4f}".rstrip("0").rstrip(".")


def usd_text(conn, usd):
    """An amount that is in dollars (for example daily volume)."""
    return "₹" + group(usd * rate(conn), 0) if mode(conn) == "INR" else "$" + group(usd, 0)
