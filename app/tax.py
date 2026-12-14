"""India crypto tax estimate from your Portfolio history (closed positions).

Rules as checked in 2026 (Income-tax Act sections 115BBH / 194S, carried into the 2025 Act from 1 April 2026; Budget 2026-27 left them unchanged):
- Income from selling a virtual digital asset is taxed at a flat 30% (plus 4% cess). Only the price you paid is deductible: no fees, no GST.
- A loss on one sale cannot be set off against gains from other sales or other income, and cannot be carried forward. So each sale is computed on its own
  and only gains are added up.
- 1% TDS is deducted by the exchange on the sale value (once your yearly total passes the threshold). It counts as tax already paid.
This is an estimate, not tax advice. Rates are editable in the app. Financial year runs 1 April to 31 March (India time)."""
from datetime import datetime, timedelta, timezone

from . import db, market

IST = timezone(timedelta(hours=5, minutes=30))
DEFAULTS = {"rate": 30.0, "cess": 4.0, "tds": 1.0}


def settings(conn):
    out = {}
    for k, d in DEFAULTS.items():
        try:
            out[k] = float(db.get_setting(conn, "tax_" + k, d))
        except (TypeError, ValueError):
            out[k] = d
    return out


def save_settings(conn, body):
    for k in DEFAULTS:
        if k in body:
            v = float(body[k])
            if not 0 <= v <= 100:
                raise ValueError(f"{k} must be between 0 and 100")
            db.set_setting(conn, "tax_" + k, v)
    return settings(conn)


def fy_of(ts):
    d = datetime.fromtimestamp(ts, IST)
    y = d.year if d.month >= 4 else d.year - 1
    return f"{y}-{str(y + 1)[2:]}"


def report(conn, fy=None):
    st = settings(conn)
    now_rate = market.inr_rate(conn)
    rows = []
    for p in conn.execute("SELECT * FROM paper_positions WHERE status='closed' ORDER BY closed_ts").fetchall():
        inr = p["symbol"].endswith("INR")
        est = False
        ro = 1.0 if inr else (p["rate_open"] or None)
        rc = 1.0 if inr else (p["rate_close"] or None)
        if ro is None or rc is None:
            est, ro, rc = True, ro or now_rate, rc or now_rate
        buy, sell = p["entry_price"] * p["qty"] * ro, p["exit_price"] * p["qty"] * rc
        gain = sell - buy
        taxable = max(gain, 0.0)
        rows.append({"id": p["id"], "symbol": p["symbol"], "fy": fy_of(p["closed_ts"]), "opened_ts": p["opened_ts"], "closed_ts": p["closed_ts"], "qty": p["qty"],
                     "buy_inr": buy, "sell_inr": sell, "gain_inr": gain, "tax_inr": taxable * st["rate"] / 100 * (1 + st["cess"] / 100),
                     "tds_inr": sell * st["tds"] / 100, "estimated": est})
    years = sorted({r["fy"] for r in rows}, reverse=True)
    fy = fy if fy in years else (years[0] if years else fy_of(datetime.now(IST).timestamp()))
    mine = [r for r in rows if r["fy"] == fy]
    gains = sum(r["gain_inr"] for r in mine if r["gain_inr"] > 0)
    losses = sum(r["gain_inr"] for r in mine if r["gain_inr"] < 0)
    tax = sum(r["tax_inr"] for r in mine)
    tds = sum(r["tds_inr"] for r in mine)
    return {"settings": st, "years": years, "fy": fy, "rows": mine, "rate_now": now_rate,
            "summary": {"trades": len(mine), "gains": gains, "losses": losses, "taxable": gains, "tax": tax, "tds": tds, "net": tax - tds,
                        "sales": sum(r["sell_inr"] for r in mine), "estimated": any(r["estimated"] for r in mine)}}
