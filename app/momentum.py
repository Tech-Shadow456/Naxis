"""Momentum alerts: your bot's rules, built into NAXIS.

Every ticker cycle (about every 15 s) it looks at each coin's price now and 1, 5, 10 and 15 minutes ago and alerts when a rule matches:
  fast spike (1 min), 5-minute gain, 10-minute gain, 15-minute gain, or a gradual climb (three 5-minute steps in a row).
Your choices: no cooldown and no hiding of coins by default (both can be switched on from the Momentum page: 0 = off).
Instead of hiding a coin that looks fake, NAXIS still alerts but adds a special RISKY warning that says why (low volume, wide spread,
old last price, or the whole rise coming from one price update).
Only the strongest matching rule per coin is sent each check, and every alert is judged later with the same +4% before -2%
test used for predictions, so you can see which rule really works.
"""
import time
from collections import deque

from . import autopaper, config, currency, db, market

# key, label, window in seconds, settings key
RULES = [("spike", "1 min", 60, "spike_1m"), ("m5", "5 min", 300, "gain_5m"),
         ("m10", "10 min", 600, "gain_10m"), ("m15", "15 min", 900, "gain_15m")]
RULE_NAMES = {"spike": "Fast spike (1 min)", "m5": "5-minute gain", "m10": "10-minute gain",
              "m15": "15-minute gain", "climb": "Gradual climb"}
TOLERANCE_SEC = 60        # an old price only counts if a sample exists within this many seconds of the wanted time
MAX_PER_CYCLE = 10        # if the whole market pumps at once, send only the strongest few


def settings(conn):
    """Current thresholds: defaults overridden by saved values."""
    out = {}
    for k, d in config.MOMENTUM_DEFAULTS.items():
        try:
            out[k] = type(d)(float(db.get_setting(conn, "mom_" + k, d)))
        except (TypeError, ValueError):
            out[k] = d
    return out


def price_ago(h, now, sec):
    """Newest sample at or before now-sec, but only if it is close to that time (else we have a gap and say None)."""
    target = now - sec
    for ts, p in reversed(h):
        if ts <= target:
            return p if target - ts <= TOLERANCE_SEC else None
    return None


def pct(new, old):
    return (new - old) / old * 100.0


def fmt_price(p):
    return f"{p:.8g}" if p < 1 else f"{p:,.4f}".rstrip("0").rstrip(".")


class Detector:
    def __init__(self):
        self.hist = {}          # symbol -> deque of (timestamp, price)
        self.ob_cache = {}      # symbol -> share of buyers in the order book (0..1), refreshed by the scanner
        self.sent = {}          # (symbol, rule) -> time of last alert; (symbol, None) -> last alert of any rule

    # ---- history -------------------------------------------------------------------------
    def record(self, rows, now):
        for r in rows:
            p = r["price"]
            if p <= 0:
                continue
            h = self.hist.setdefault(r["symbol"], deque())
            if h and h[-1][0] == now:
                h[-1] = (now, p)
            else:
                h.append((now, p))
            while h and h[0][0] < now - config.MOMENTUM_LOOKBACK_SEC:
                h.popleft()

    def gains(self, sym, now=None):
        """Percent moves over the last 5, 10 and 15 minutes (None where the history has a gap). Used by the flow prediction."""
        h = self.hist.get(sym)
        if not h:
            return None
        try:
            hh = deque(h)
        except RuntimeError:
            return None
        now = int(now or h[-1][0])
        price = hh[-1][1]
        out = {}
        for k, sec in (("g5", 300), ("g10", 600), ("g15", 900)):
            p0 = price_ago(hh, now, sec)
            out[k] = pct(price, p0) if p0 else None
        return out

    # ---- cooldown (one place that both checks and remembers) ---------------------------------
    def last_sent(self, conn, symbol, rule=None):
        key = (symbol, rule)
        if key not in self.sent:
            if rule:
                row = conn.execute("SELECT MAX(ts) FROM alerts WHERE kind='momentum' AND symbol=? AND ref LIKE ?",
                                   (symbol, f"mom:{rule}:%")).fetchone()
            else:
                row = conn.execute("SELECT MAX(ts) FROM alerts WHERE kind='momentum' AND symbol=?", (symbol,)).fetchone()
            self.sent[key] = row[0] or 0
        return self.sent[key]

    def blocked(self, conn, symbol, rule, now, cfg):
        if cfg["cooldown_min"] <= 0:
            return False
        if now - self.last_sent(conn, symbol, rule) < cfg["cooldown_min"] * 60:
            return True
        return now - self.last_sent(conn, symbol, None) < config.MOMENTUM_COIN_GAP_SEC

    # ---- rules -------------------------------------------------------------------------------
    def matches(self, sym, price, now, cfg):
        h = self.hist.get(sym)
        if not h or len(h) < 2:
            return []
        out = []
        for key, label, sec, sk in RULES:
            p0 = price_ago(h, now, sec)
            if p0:
                g = pct(price, p0)
                if g >= cfg[sk]:
                    out.append({"rule": key, "label": label, "gain": g, "ratio": g / cfg[sk]})
        p15, p10, p5 = price_ago(h, now, 900), price_ago(h, now, 600), price_ago(h, now, 300)
        if p15 and p10 and p5:
            steps = [pct(p10, p15), pct(p5, p10), pct(price, p5)]
            if min(steps) >= cfg["climb_step"]:
                out.append({"rule": "climb", "label": "15 min (3 steps up)", "gain": pct(price, p15),
                            "ratio": min(steps) / cfg["climb_step"]})
        return out

    def skip_reason(self, r, rate, cfg):
        """Optional filters (off by default): why this coin's move should be ignored, or None."""
        if cfg["min_volume_usdt"] > 0:
            vol = r.get("volume_quote") or 0.0
            if (vol / rate if r["symbol"].endswith("INR") else vol) < cfg["min_volume_usdt"]:
                return "low volume"
        if cfg["max_spread_pct"] > 0:
            bid, ask, price = r.get("bid") or 0.0, r.get("ask") or 0.0, r["price"]
            if bid <= 0 or ask <= 0:
                return "no buy/sell quotes"
            if (ask - bid) / ask * 100 > cfg["max_spread_pct"]:
                return "wide spread"
            if price < bid * 0.99 or price > ask * 1.01:
                return "stale last price"
        return None

    def risk_reasons(self, r, m, rate, cfg, conn=None):
        """Plain-language reasons this move may be fake or hard to trade. Empty list = looks normal."""
        if not cfg["risk_on"]:
            return []
        out, sym, price = [], r["symbol"], r["price"]
        vol = (r.get("volume_quote") or 0.0) / (rate if sym.endswith("INR") else 1.0)
        if vol < cfg["risk_volume_usdt"]:
            out.append(f"very low trading: only about {currency.usd_text(conn, vol) if conn is not None else "$" + format(vol, ",.0f")} traded in 24h, so a few small trades can move the price")
        bid, ask = r.get("bid") or 0.0, r.get("ask") or 0.0
        if bid <= 0 or ask <= 0:
            out.append("no buy/sell quotes, so you may not be able to trade at this price")
        else:
            sp = (ask - bid) / ask * 100
            if sp > cfg["risk_spread_pct"]:
                out.append(f"wide buy/sell gap of {sp:.1f}%: you could lose that much just entering and leaving")
            if price < bid * 0.99 or price > ask * 1.01:
                out.append("the last trade price is far from the current buy/sell prices, so the rise may be an old or odd trade")
        sc = self.ob_cache.get(sym)
        if sc is not None and sc <= 0.30:
            out.append(f"sellers dominate the order book (only {sc * 100:.0f}% of waiting orders are buyers)")
        h = self.hist.get(sym)
        if h and len(h) >= 2 and vol < cfg["risk_volume_usdt"] * 10 and m["gain"] > 0:
            prev = h[-2][1]
            if prev > 0 and pct(price, prev) >= 0.6 * m["gain"]:
                out.append("most of the rise came in a single price update, which often means one trade on a thin coin")
        return out

    # ---- main entry: call once per ticker cycle ------------------------------------------------
    def feed(self, conn, rows, now=None):
        """Returns the list of alerts created this cycle (each a dict)."""
        now = int(now or time.time())
        self.record(rows, now)
        self.settle(conn, {r["symbol"]: r["price"] for r in rows}, now)
        cfg = settings(conn)
        if not cfg["on"]:
            return []
        rate = market.inr_rate(conn)
        cands = []
        for r in rows:
            sym = r["symbol"]
            if r["price"] <= 0 or sym == "USDTINR" or (sym.endswith("INR") and not cfg["inr"]):
                continue
            hits = [m for m in self.matches(sym, r["price"], now, cfg) if not self.blocked(conn, sym, m["rule"], now, cfg)]
            if not hits:
                continue
            why = self.skip_reason(r, rate, cfg)      # optional hiding, off by default
            if why:
                continue
            best = max(hits, key=lambda m: m["ratio"])
            best["risks"] = self.risk_reasons(r, best, rate, cfg, conn)
            cands.append((best["ratio"], r, best))
        cands.sort(key=lambda c: -c[0])
        fired = []
        for _, r, m in cands[:MAX_PER_CYCLE]:
            fired.append(self.fire(conn, r, m, rate, now))
        return [f for f in fired if f]

    def fire(self, conn, r, m, rate, now):
        sym, price = r["symbol"], r["price"]
        vol = (r.get("volume_quote") or 0.0) / (rate if sym.endswith("INR") else 1.0)
        bid, ask = r.get("bid") or 0.0, r.get("ask") or 0.0
        spread_txt = f", spread {(ask - bid) / ask * 100:.2f}%" if bid > 0 and ask > 0 else ""
        risks = m.get("risks") or []
        if m["rule"] == "climb":
            title = f"🚀 {sym} climbing: +{m['gain']:.1f}% in 15 min"
        else:
            title = f"⚡ {sym} +{m['gain']:.1f}% in {m['label']}"
        warn = ""
        if risks:
            title = "⚠️ RISKY " + title
            warn = "⚠️ RISK WARNING, this coin may be fake or hard to trade: " + "; ".join(risks) + ". "
        ob = self.ob_cache.get(sym)
        ob_txt = f" Order book: buyers {ob * 100:.0f}% / sellers {100 - ob * 100:.0f}%." if ob is not None else ""
        msg = (f"{warn}{RULE_NAMES[m['rule']]}.{ob_txt} Price {currency.price_text(conn, sym, price)}. Volume about {currency.usd_text(conn, vol)} a day{spread_txt}. "
               f"It has already moved: to profit you need about another +{config.BREAKEVEN_MOVE * 100:.1f}% just to cover fees and TDS. "
               f"NAXIS will check later whether it reached +4% before -2%. Not advice.")
        level = "high" if risks or m["ratio"] >= 2 or m["rule"] in ("m10", "m15") else "medium"
        muted = not settings(conn)["notify"]     # muted: saved and judged, but already marked read (no pop-up, no phone notification)
        aid = db.add_alert(conn, level, "momentum", sym, title, msg, ref=f"mom:{m['rule']}:{sym}:{now}", acked=1 if muted else 0, keep_if_off=True)
        if aid is None:
            return None
        self.sent[(sym, m["rule"])] = now
        self.sent[(sym, None)] = now
        conn.execute("INSERT INTO momentum_signals(ts,symbol,rule,gain,entry_price,risky,risk_note) VALUES(?,?,?,?,?,?,?)",
                     (now, sym, m["rule"], m["gain"], price, 1 if risks else 0, "; ".join(risks) or None))
        conn.commit()
        try:
            autopaper.on_signal(conn, sym, price, "momentum", now, risky=bool(risks))
        except Exception as e:                                   # the auto account must never break alerts
            db.add_issue(conn, "autopaper", e)
        return {"symbol": sym, "rule": m["rule"], "gain": m["gain"], "price": price, "alert_id": aid, "risky": bool(risks)}

    # ---- judging: did it reach +4% before -2% within 60 minutes? ----------------------------------
    def settle(self, conn, prices, now):
        done = 0
        for s in conn.execute("SELECT id,symbol,entry_price,ts FROM momentum_signals WHERE status='open'").fetchall():
            p = prices.get(s["symbol"])
            out = None
            if p:
                if p <= s["entry_price"] * (1 - config.DOWN_PCT):
                    out = "DOWN"
                elif p >= s["entry_price"] * (1 + config.UP_PCT):
                    out = "UP"
            if out is None and now - s["ts"] >= config.HORIZON_SEC:
                out = "EXPIRED"
            if out:
                conn.execute("UPDATE momentum_signals SET status='resolved', outcome=?, resolved_ts=? WHERE id=?",
                             (out, now, s["id"]))
                done += 1
        if done:
            conn.commit()
        return done


def stats(conn):
    """Per-rule results of judged alerts: how often each rule reached +4% first, and the average net result after costs."""
    net = {"UP": config.WIN_NET, "DOWN": config.LOSS_NET, "EXPIRED": config.EXPIRED_NET}
    out = []
    for key in ["spike", "m5", "m10", "m15", "climb"]:
        rows = conn.execute("SELECT outcome FROM momentum_signals WHERE rule=? AND status='resolved'", (key,)).fetchall()
        pend = conn.execute("SELECT COUNT(*) FROM momentum_signals WHERE rule=? AND status='open'", (key,)).fetchone()[0]
        n = len(rows)
        up = sum(r[0] == "UP" for r in rows)
        out.append({"rule": key, "name": RULE_NAMES[key], "judged": n, "pending": pend, "up": up,
                    "down": sum(r[0] == "DOWN" for r in rows), "expired": sum(r[0] == "EXPIRED" for r in rows),
                    "win_rate": up / n if n else None,
                    "avg_net": sum(net[r[0]] for r in rows) / n if n else None})
    return out


def risk_stats(conn):
    """Do risky-looking alerts really fail more often? Compares judged risky and normal alerts."""
    net = {"UP": config.WIN_NET, "DOWN": config.LOSS_NET, "EXPIRED": config.EXPIRED_NET}
    out = {}
    for name, flag in (("risky", 1), ("normal", 0)):
        rows = conn.execute("SELECT outcome FROM momentum_signals WHERE status='resolved' AND COALESCE(risky,0)=?", (flag,)).fetchall()
        n = len(rows)
        up = sum(r[0] == "UP" for r in rows)
        out[name] = {"judged": n, "up": up, "down": sum(r[0] == "DOWN" for r in rows),
                     "win_rate": up / n if n else None, "avg_net": sum(net[r[0]] for r in rows) / n if n else None}
    return out
