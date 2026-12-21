"""NAXIS Trader: an autonomous PAPER trader that learns by itself, and after YOU approve it tells you what it would buy and sell.

How it works (no black box, every rule can be read):
1. Observe: every 10 minutes, for each of the top coins, NAXIS saves what it sees (trend, order flow, zones, mood, hour ...) as simple tokens such as 'flow=ok'.
2. Judge: each observation is followed until it reached its target or stop, or time ran out, with fees counted (two exit styles: +4%/-2% in 1 hour, +8%/-4% in 4 hours).
3. Learn: it searches for combinations of up to 3 tokens that won clearly more than chance. A rule must be profitable with high confidence on older data AND still
   profitable on newer data it never used for finding the rule. Most of the time nothing passes: that is an honest answer.
4. Trade on paper: its own virtual wallet follows the rules it trusts, with risk-based sizing, stops and targets.
5. Exam: you set the pass marks (number of trades, days, profit factor, drawdown, edge over random entries, recent profit, more than one market mood).
6. Approve: only if it passes and you press Approve does it start sending BUY / SELL notifications. It never places an order: you follow it by hand.
   If its results fall apart it pauses itself and tells you.
Learning from the past can still find patterns that do not repeat. This reduces that risk, it does not remove it."""
import json
import math
import time
from datetime import datetime

from . import config, context, currency, db, indicators as ind, market, risk, setup, zones
from .tax import IST

CONFIGS = {"a": {"up": 0.04, "down": 0.02, "horizon": 3600, "label": "+4% / -2% within 1 hour"},
           "b": {"up": 0.08, "down": 0.04, "horizon": 14400, "label": "+8% / -4% within 4 hours"}}
OBS_EVERY = 600
MIN_LABELED = 300
MIN_DAYS_DATA = 3          # never mine patterns from less than 3 different days
MIN_COINS = 6              # a pattern must show up in several different coins ...
MIN_DAYS_RULE = 3          # ... and on several different days
FWD_MIN = 20               # a newly found rule must first win on 20 NEW cases (probation) before it may trade
MAX_PER_RULE = 2           # never more than 2 open paper trades from one rule at once (they are usually the same bet)
DEFAULTS = {"on": 1, "wallet": 100000.0, "risk_pct": 1.0, "max_open": 5, "user_budget": 0.0, "user_risk": 1.0,
            "min_trades": 100, "min_days": 14, "min_pf": 1.3, "max_dd": 10.0, "min_edge": 0.3, "min_moods": 2}
LIMITS = {"on": (0, 1), "wallet": (1000, 1e9), "risk_pct": (0.1, 5), "max_open": (1, 12), "user_budget": (0, 1e9), "user_risk": (0.1, 5),
          "min_trades": (10, 2000), "min_days": (1, 365), "min_pf": (1.0, 5), "max_dd": (1, 50), "min_edge": (0, 5), "min_moods": (1, 4)}
WORDS = {"trend": "the 5-minute trend", "htf": "the 1-hour trend", "momentum": "momentum", "book": "the order book", "flow": "real buying vs selling", "volume": "volume",
         "zones": "liquidity zones", "spread": "the spread", "mood": "market mood", "rsi": "RSI", "plan": "the fee-adjusted plan"}
STATE = {"ok": "supports", "warn": "is neutral", "bad": "is against"}


def settings(conn):
    out = {}
    for k, d in DEFAULTS.items():
        try:
            out[k] = float(db.get_setting(conn, "agent_" + k, d))
        except (TypeError, ValueError):
            out[k] = d
    for k in ("on", "max_open", "min_trades", "min_days", "min_moods"):
        out[k] = int(out[k])
    out["approved"] = int(float(db.get_setting(conn, "agent_approved", 0) or 0))
    out["paused"] = int(float(db.get_setting(conn, "agent_paused", 0) or 0))
    out["pause_reason"] = db.get_setting(conn, "agent_pause_reason", "")
    return out


def save_settings(conn, body):
    for k, (lo, hi) in LIMITS.items():
        if k in body:
            v = float(body[k])
            if not lo <= v <= hi:
                raise ValueError(f"{k} must be between {lo:g} and {hi:g}")
            db.set_setting(conn, "agent_" + k, v)
    return settings(conn)


def cfg_net(key, kind):
    c = CONFIGS[key]
    x = (1 + c["up"]) if kind == "up" else (1 - c["down"])
    return x * (1 - config.SELL_COST) / (1 + config.BUY_COST) - 1


def exit_net(entry, price):
    return price * (1 - config.SELL_COST) / (entry * (1 + config.BUY_COST)) - 1


def rate_of(conn, symbol):
    return 1.0 if symbol.endswith("INR") else market.inr_rate(conn)


# ---------------------------------------------------------------- bootstrap from saved history
# Waiting for the live 10-minute observer to build up 300+ judged cases, on its own, takes weeks.
# But NAXIS usually already has 14-30 days of REAL candles on disk from the backfill. This replays that
# saved history as if the observer had been running the whole time, so mining can start in minutes, not months.
# It only reconstructs what candles alone can tell you: trend, the 1-hour trend, momentum, volume, RSI and an
# approximate market mood. The live order book, real trade flow and liquidity-zone checks are left OUT, not
# guessed, because NAXIS never recorded them in the past: a rule can only lean on those once it is trading live.
BOOTSTRAP_DAYS = 14
BOOTSTRAP_STRIDE = max(1, OBS_EVERY // config.CANDLE_SEC)


def _ema_inc(prev, price, n):
    if prev is None:
        return price
    k = 2 / (n + 1)
    return prev + k * (price - prev)


def _mood_regime(b1, b4):
    if b1 is None:
        return "unknown"
    if b1 <= -1.5 or (b4 is not None and b4 <= -3):
        return "risk-off"
    if b1 >= 1.0:
        return "risk-on"
    if abs(b1) < 0.4 and (b4 is None or abs(b4) < 1.2):
        return "quiet"
    return "mixed"


def _btc_mood_by_ts(conn, cutoff_ts):
    """Mood needs BTC's own recent history, computed once and looked up by timestamp for every other coin."""
    a = market.load_arrays(conn, "BTCUSDT", limit=200000)
    c, ts = a["c"], a["ts"]
    out = {}
    for i in range(len(c)):
        if ts[i] < cutoff_ts:
            continue
        b1 = (c[i] / c[i - 12] - 1) * 100 if i >= 12 and c[i - 12] else None
        b4 = (c[i] / c[i - 48] - 1) * 100 if i >= 48 and c[i - 48] else None
        out[ts[i]] = _mood_regime(b1, b4)
    return out


def _bootstrap_symbol(conn, symbol, cutoff_ts, mood_by_ts):
    a = market.load_arrays(conn, symbol, limit=200000)
    c, h, l, v, ts = a["c"], a["h"], a["l"], a["v"], a["ts"]
    n = len(c)
    out = []
    ema9 = ema21 = ema9h = ema21h = None
    avg_gain = avg_loss = None
    last_hour_bucket, last_hour_close, vol_hist = None, None, []
    for i in range(n):
        prev_close = c[i - 1] if i else c[i]
        ema9 = _ema_inc(ema9, c[i], 9)
        diff = c[i] - prev_close
        gain, loss = max(diff, 0.0), max(-diff, 0.0)
        if avg_gain is None:
            avg_gain, avg_loss = gain, loss
        else:
            avg_gain, avg_loss = (avg_gain * 13 + gain) / 14, (avg_loss * 13 + loss) / 14
        rsi = 100.0 if avg_loss == 0 and avg_gain > 0 else None if avg_gain == 0 and avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss) if avg_loss else None
        bucket = ts[i] // 3600
        if last_hour_bucket is not None and bucket != last_hour_bucket:
            ema9h = _ema_inc(ema9h, last_hour_close, 9)
            ema21h = _ema_inc(ema21h, last_hour_close, 21)
        last_hour_bucket, last_hour_close = bucket, c[i]
        vol_hist.append(v[i])
        if len(vol_hist) > 20:
            vol_hist.pop(0)
        if ts[i] < cutoff_ts or i % BOOTSTRAP_STRIDE or i < 21:
            continue
        checks = [{"key": "trend", "state": "ok" if c[i] > ema9 * 1.0005 else "bad" if c[i] < ema9 * 0.9995 else "warn"}]
        if ema9h is not None:
            up = c[i] > ema9h and (ema21h is None or ema9h >= ema21h * 0.998)
            checks.append({"key": "htf", "state": "ok" if up else "bad"})
        g5 = (c[i] / c[i - 1] - 1) * 100 if c[i - 1] else None
        g15 = (c[i] / c[i - 3] - 1) * 100 if i >= 3 and c[i - 3] else None
        if g15 is not None and g15 >= 8:
            checks.append({"key": "momentum", "state": "warn"})
        elif g5 is not None and 0.3 <= g5 <= 4:
            checks.append({"key": "momentum", "state": "ok"})
        elif g5 is not None and g5 < 0:
            checks.append({"key": "momentum", "state": "bad"})
        else:
            checks.append({"key": "momentum", "state": "warn"})
        avgv = sum(vol_hist) / len(vol_hist) if vol_hist else 0
        vr = v[i] / avgv if avgv else None
        checks.append({"key": "volume", "state": "ok" if (vr or 0) >= 1.5 else "warn"})
        checks.append({"key": "rsi", "state": "warn" if rsi is None or rsi > 75 else "ok"})
        mood_regime = mood_by_ts.get(ts[i], "unknown")
        checks.append({"key": "mood", "state": {"risk-on": "ok", "risk-off": "bad"}.get(mood_regime, "warn")})
        rows14 = [(0, 0, h[j], l[j], c[j], 0) for j in range(max(0, i - 14), i + 1)]
        atr_abs = zones.atr(rows14) or c[i] * 0.004
        asn = {"ok": True, "symbol": symbol, "price": c[i], "checks": checks, "mood": {"regime": mood_regime},
               "spread": None, "atr_pct": atr_abs / c[i] * 100 if c[i] else 0.0, "light": "go"}
        feats = json.dumps(tokens(asn, ts[i]))
        row = {"ts": ts[i], "symbol": symbol, "price": c[i]}
        for k, cfg in CONFIGS.items():
            horizon_candles = cfg["horizon"] // config.CANDLE_SEC
            up_p, dn_p = c[i] * (1 + cfg["up"]), c[i] * (1 - cfg["down"])
            out_k = net_k = None
            for j in range(i + 1, min(n, i + 1 + horizon_candles)):
                if l[j] <= dn_p:
                    out_k, net_k = "DOWN", cfg_net(k, "down")
                    break
                if h[j] >= up_p:
                    out_k, net_k = "UP", cfg_net(k, "up")
                    break
            else:
                j = min(n - 1, i + horizon_candles)
                if j > i and ts[j] - ts[i] >= cfg["horizon"] - config.CANDLE_SEC:
                    out_k, net_k = "EXPIRED", exit_net(c[i], c[j])
            row[k + "_out"], row[k + "_net"] = out_k, net_k
        row["feats"] = feats
        if row["a_out"] or row["b_out"]:            # only keep rows we could actually judge
            out.append(row)
    return out


def bootstrap(conn, now=None, force=False):
    """Replays saved candle history into agent_obs so mining has real, judged data from day one instead of
    waiting weeks for it to accumulate live. Runs once (or when --force is asked for); safe to re-run, it is additive."""
    now = int(now or time.time())
    if not force and db.get_setting(conn, "agent_bootstrapped", "0") == "1":
        return {"done": 0, "reason": "already bootstrapped"}
    cutoff_ts = now - BOOTSTRAP_DAYS * 86400
    syms = [r[0] for r in conn.execute("SELECT symbol FROM candles WHERE interval='5m' AND symbol LIKE '%USDT' GROUP BY symbol HAVING COUNT(*)>=?", (50,)).fetchall()]
    if "BTCUSDT" not in syms and conn.execute("SELECT 1 FROM candles WHERE symbol='BTCUSDT' LIMIT 1").fetchone():
        syms.append("BTCUSDT")
    if not syms:
        return {"done": 0, "reason": "no saved candles yet \u2014 run a backfill first"}
    mood_by_ts = _btc_mood_by_ts(conn, cutoff_ts)
    inserted = 0
    for s in syms:
        rows = _bootstrap_symbol(conn, s, cutoff_ts, mood_by_ts)
        for r in rows:
            conn.execute("INSERT INTO agent_obs(ts,symbol,price,feats,a_out,a_net,b_out,b_net) VALUES(?,?,?,?,?,?,?,?)",
                         (r["ts"], r["symbol"], r["price"], r["feats"], r["a_out"], r["a_net"], r["b_out"], r["b_net"]))
            inserted += 1
    db.set_setting(conn, "agent_bootstrapped", "1")
    conn.commit()
    return {"done": inserted, "coins": len(syms)}


# ---------------------------------------------------------------- observing
def tokens(a, now=None):
    now = now or time.time()
    t = [f"{c['key']}={c['state']}" for c in a["checks"]]
    t.append("mood=" + a["mood"]["regime"])
    sp = a.get("spread")
    t.append("spreadb=" + ("unknown" if sp is None else "tight" if sp <= 0.3 else "ok" if sp <= 1.0 else "wide"))
    ap = a.get("atr_pct") or 0
    t.append("vol=" + ("low" if ap < 0.3 else "mid" if ap < 0.8 else "high"))
    hr = datetime.fromtimestamp(now, IST).hour
    t.append("hour=" + ("night" if hr < 6 else "morning" if hr < 12 else "afternoon" if hr < 18 else "evening"))
    t.append("light=" + a["light"])
    return t


def record(conn, assessments, now=None):
    now = int(now or time.time())
    n = 0
    for a in assessments:
        if not a.get("ok"):
            continue
        last = conn.execute("SELECT MAX(ts) FROM agent_obs WHERE symbol=?", (a["symbol"],)).fetchone()[0] or 0
        if now - last < OBS_EVERY:
            continue
        conn.execute("INSERT INTO agent_obs(ts,symbol,price,feats) VALUES(?,?,?,?)", (now, a["symbol"], a["plan"]["entry"], json.dumps(tokens(a, now))))
        n += 1
    if n:
        conn.commit()
    return n


def resolve(conn, prices, now=None):
    """Follows every observation until each exit style is decided."""
    now = int(now or time.time())
    done = 0
    for o in conn.execute("SELECT * FROM agent_obs WHERE a_out IS NULL OR b_out IS NULL").fetchall():
        p = prices.get(o["symbol"])
        if not p:
            continue
        for k, c in CONFIGS.items():
            if o[k + "_out"] is not None:
                continue
            out = net = None
            if p <= o["price"] * (1 - c["down"]):
                out, net = "DOWN", cfg_net(k, "down")
            elif p >= o["price"] * (1 + c["up"]):
                out, net = "UP", cfg_net(k, "up")
            elif now - o["ts"] >= c["horizon"]:
                out, net = "EXPIRED", exit_net(o["price"], p)
            if out:
                conn.execute(f"UPDATE agent_obs SET {k}_out=?, {k}_net=? WHERE id=?", (out, net, o["id"]))
                done += 1
    if done:
        conn.commit()
    return done


# ---------------------------------------------------------------- learning
def _bits(idx_list, n):
    ba = bytearray((n + 7) // 8 + 1)
    for i in idx_list:
        ba[i >> 3] |= 1 << (i & 7)
    return int.from_bytes(ba, "little")


def rule_text(conds):
    parts = []
    for c in conds:
        k, v = c.split("=", 1)
        if k in WORDS:
            parts.append(f"{WORDS[k]} {STATE.get(v, v)}")
        elif k == "mood":
            parts.append(f"the market is {v}")
        elif k == "hour":
            parts.append(f"it is {v} (India time)")
        elif k == "spreadb":
            parts.append(f"the spread is {v}")
        elif k == "vol":
            parts.append(f"candles are {v}-sized")
        elif k == "light":
            parts.append(f"the setup light is {v.upper()}")
        else:
            parts.append(c)
    return " AND ".join(parts)


def thin(rows, step):
    """One observation per coin per time step. Observations of the same coin a few minutes apart follow the SAME price path, so they are not
    independent evidence: counting them separately makes luck look like a pattern."""
    seen, out = set(), []
    for r in rows:
        k = (r[1], r[0] // step)
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def _distinct(mask, groups):
    return sum(1 for g in groups.values() if mask & g)


def mine(conn, cfg_key, now=None, z=3.5, min_sup=30, min_val=10, max_rules=6):
    """Finds token combinations that were profitable on older data AND on newer data, spread over several coins and days.
    Returns [] when nothing is trustworthy (the usual, honest answer)."""
    now = int(now or time.time())
    raw = conn.execute(f"SELECT ts, symbol, feats, {cfg_key}_out, {cfg_key}_net FROM agent_obs WHERE {cfg_key}_out IS NOT NULL AND ts>=? ORDER BY ts", (now - 21 * 86400,)).fetchall()
    rows = thin(raw, CONFIGS[cfg_key]["horizon"])
    n = len(rows)
    if n < MIN_LABELED or len({r[0] // 86400 for r in rows}) < MIN_DAYS_DATA:
        return []
    split = int(n * 0.7)
    parts = {"t": rows[:split], "v": rows[split:]}
    W, L = cfg_net(cfg_key, "up"), cfg_net(cfg_key, "down")
    exp = [r[4] for r in parts["t"] if r[3] == "EXPIRED"]
    X = sum(exp) / len(exp) if exp else 0.0
    idx, UP, DN, N, COINS, DAYS = {}, {}, {}, {}, {}, {}
    for side, rs in parts.items():
        N[side] = len(rs)
        UP[side] = _bits([i for i, r in enumerate(rs) if r[3] == "UP"], len(rs))
        DN[side] = _bits([i for i, r in enumerate(rs) if r[3] == "DOWN"], len(rs))
        tk, cg, dg = {}, {}, {}
        for i, r in enumerate(rs):
            for t in json.loads(r[2]):
                tk.setdefault(t, []).append(i)
            cg.setdefault(r[1], []).append(i)
            dg.setdefault(r[0] // 86400, []).append(i)
        idx[side] = {t: _bits(v, len(rs)) for t, v in tk.items()}
        COINS[side] = {c: _bits(v, len(rs)) for c, v in cg.items()}
        DAYS[side] = {d: _bits(v, len(rs)) for d, v in dg.items()}
    freq = sorted(((idx["t"][t].bit_count(), t) for t in idx["t"]), reverse=True)
    toks = [t for c, t in freq if c >= min_sup][:40]

    def stat(mask, side, lbz):
        m = mask.bit_count()
        if m == 0:
            return 0, 0.0, 0.0, -9
        u, d = (mask & UP[side]).bit_count(), (mask & DN[side]).bit_count()
        e = m - u - d
        mean = (u * W + d * L + e * X) / m
        var = (u * (W - mean) ** 2 + d * (L - mean) ** 2 + e * (X - mean) ** 2) / m
        return m, mean, u / m, mean - lbz * math.sqrt(var / m)

    def combos():
        for i, a in enumerate(toks):
            yield (a,), idx["t"][a]
            for j in range(i + 1, len(toks)):
                m2 = idx["t"][a] & idx["t"][toks[j]]
                if m2.bit_count() < min_sup:
                    continue
                yield (a, toks[j]), m2
                for k in range(j + 1, len(toks)):
                    m3 = m2 & idx["t"][toks[k]]
                    if m3.bit_count() >= min_sup:
                        yield (a, toks[j], toks[k]), m3
    cands = []
    for c, mask in combos():
        m, mean, win, lb = stat(mask, "t", z)
        if m >= min_sup and lb > 0:
            vmask = (1 << (N["v"] + 1)) - 1
            for t in c:
                vmask &= idx["v"].get(t, 0)
            mv, meanv, winv, _ = stat(vmask, "v", 0)
            if mv >= min_val and meanv > 0 and _distinct(mask, COINS["t"]) >= MIN_COINS and _distinct(mask, DAYS["t"]) >= MIN_DAYS_RULE and _distinct(vmask, COINS["v"]) >= 3:
                cands.append({"conds": list(c), "n": m, "win": win, "avg": mean, "lb": lb, "val_n": mv, "val_avg": meanv, "val_win": winv, "mask": mask})
    cands = [r for r in cands if not any(set(q["conds"]) < set(r["conds"]) and r["lb"] <= q["lb"] + 0.003 for q in cands)]      # drop needless refinements
    cands.sort(key=lambda r: -r["lb"])
    chosen = []
    for r in cands:
        if all((r["mask"] & k["mask"]).bit_count() / max(1, (r["mask"] | k["mask"]).bit_count()) < 0.8 for k in chosen):
            chosen.append(r)
        if len(chosen) >= max_rules:
            break
    for r in chosen:
        r.pop("mask")
        r["text"] = rule_text(r["conds"])
    return chosen


def promote(conn, now=None):
    """Probation: a rule found in the past must win on NEW cases (seen after it was found) before it may trade. This is the real test against luck."""
    now = int(now or time.time())
    for r in conn.execute("SELECT * FROM agent_rules WHERE status='probation'").fetchall():
        k, conds = r["cfg"], set(json.loads(r["conds"]))
        rows = conn.execute(f"SELECT ts, symbol, feats, {k}_out, {k}_net FROM agent_obs WHERE {k}_out IS NOT NULL AND ts>? ORDER BY ts", (r["created_ts"],)).fetchall()
        rows = [x for x in thin(rows, CONFIGS[k]["horizon"]) if conds <= set(json.loads(x[2]))]
        nf = len(rows)
        avg = sum(x[4] for x in rows) / nf if nf else None
        status = "probation"
        if nf >= FWD_MIN:
            status = "active" if avg > 0 else "dropped"
        elif now - r["created_ts"] > 14 * 86400:
            status = "dropped"
        conn.execute("UPDATE agent_rules SET fwd_n=?, fwd_avg=?, status=?, promoted_ts=?, updated_ts=? WHERE id=?", (nf, avg, status, now if status == "active" else r["promoted_ts"], now, r["id"]))
    conn.commit()


def learn(conn, now=None):
    """Hourly: re-learn the rules, drop the ones that stopped working, promote probation rules that proved themselves on new cases, then check the exam."""
    now = int(now or time.time())
    out = {}
    for k in CONFIGS:
        found = mine(conn, k, now)
        old = {r["conds"]: r for r in conn.execute("SELECT * FROM agent_rules WHERE status IN ('active','probation') AND cfg=?", (k,)).fetchall()}
        keep = set()
        for r in found:
            key = json.dumps(r["conds"])
            keep.add(key)
            if key in old:
                conn.execute("UPDATE agent_rules SET n=?,win_rate=?,avg_net=?,val_n=?,val_avg=?,val_win=?,updated_ts=? WHERE id=?", (r["n"], r["win"], r["avg"], r["val_n"], r["val_avg"], r["val_win"], now, old[key]["id"]))
            else:
                conn.execute("INSERT INTO agent_rules(created_ts,cfg,conds,n,win_rate,avg_net,val_n,val_avg,val_win,status,text,updated_ts) VALUES(?,?,?,?,?,?,?,?,?,'probation',?,?)",
                             (now, k, key, r["n"], r["win"], r["avg"], r["val_n"], r["val_avg"], r["val_win"], r["text"], now))
        for key, r in old.items():
            if key not in keep:
                conn.execute("UPDATE agent_rules SET status='dropped', updated_ts=? WHERE id=?", (now, r["id"]))
        out[k] = len(found)
    conn.commit()
    promote(conn, now)
    review(conn, now)
    return out


# ---------------------------------------------------------------- paper trading
def equity(conn):
    return settings(conn)["wallet"] + (conn.execute("SELECT COALESCE(SUM(pnl),0) FROM agent_trades WHERE status='closed'").fetchone()[0] or 0.0)


def active_rules(conn):
    return [dict(r, conds=json.loads(r["conds"])) for r in conn.execute("SELECT * FROM agent_rules WHERE status='active' ORDER BY avg_net DESC")]


def stale(conn, now):
    t = conn.execute("SELECT MAX(ts) FROM market_latest").fetchone()[0]
    return not t or now - t > 180


def user_size(conn, symbol, entry, stop, st):
    """How much YOU would buy with your own budget and risk limit."""
    if st["user_budget"] <= 0:
        return None
    budget = st["user_budget"] / rate_of(conn, symbol)
    loss_per = (entry - stop) + entry * config.BUY_COST + stop * config.SELL_COST
    return min(budget * st["user_risk"] / 100 / loss_per, budget * 0.25 / (entry * (1 + config.BUY_COST)))


def add_signal(conn, action, symbol, text, price=None, qty=None, stop=None, target=None, trade_id=None, now=None):
    cur = conn.execute("INSERT INTO agent_signals(ts,symbol,action,text,price,qty_user,stop,target,trade_id) VALUES(?,?,?,?,?,?,?,?,?)",
                       (int(now or time.time()), symbol, action, text, price, qty, stop, target, trade_id))
    conn.commit()
    return cur.lastrowid


def open_trade(conn, symbol, a, rule, now):
    st = settings(conn)
    c = CONFIGS[rule["cfg"]]
    entry = a["plan"]["entry"]
    stop, target = entry * (1 - c["down"]), entry * (1 + c["up"])
    eq, rate = equity(conn), rate_of(conn, symbol)
    loss_per = (entry - stop) + entry * config.BUY_COST + stop * config.SELL_COST
    qty = min(eq * st["risk_pct"] / 100 / rate / loss_per, eq * 0.25 / rate / (entry * (1 + config.BUY_COST)))
    if qty <= 0:
        return None
    mood = a["mood"]["regime"]
    cur = conn.execute("INSERT INTO agent_trades(ts,symbol,rule_id,cfg,entry,stop,target,qty,expires,mood) VALUES(?,?,?,?,?,?,?,?,?,?)", (now, symbol, rule["id"], rule["cfg"], entry, stop, target, qty, now + c["horizon"], mood))
    tid = cur.lastrowid
    conn.commit()
    live = st["approved"] and not st["paused"]
    why = rule["text"]
    if live:
        uq = user_size(conn, symbol, entry, stop, st)
        pt = lambda v: currency.price_text(conn, symbol, v)
        size = (f"With your budget and risk limit buy about {uq:.6g} (around {pt(uq * entry)}). " if uq else "Set your budget in Trader settings to get a size. ")
        txt = (f"Setup spotted on {symbol} near {pt(entry)}. {size}Stop level {pt(stop)} (-{c['down'] * 100:.0f}%), target level {pt(target)} (+{c['up'] * 100:.0f}%), give it up to {c['horizon'] // 3600} hour(s). "
               f"Why: {why}. Fees included. You decide: NAXIS never places orders.")
        sid = add_signal(conn, "BUY", symbol, txt, entry, uq, stop, target, tid, now)
        db.add_alert(conn, "high", "trader_buy", symbol, f"🤖 Setup spotted: {symbol}", txt, ref=f"agent:buy:{tid}")
        conn.execute("UPDATE agent_trades SET signalled=1 WHERE id=?", (tid,))
        conn.commit()
    return tid


def check_trades(conn, prices, now=None):
    now = int(now or time.time())
    st = settings(conn)
    closed = 0
    for t in conn.execute("SELECT * FROM agent_trades WHERE status='open'").fetchall():
        p = prices.get(t["symbol"])
        if not p:
            continue
        reason = exit_p = None
        if p <= t["stop"]:
            reason, exit_p = "stop", t["stop"]
        elif p >= t["target"]:
            reason, exit_p = "target", t["target"]
        elif now >= t["expires"]:
            reason, exit_p = "time", p
        if not reason:
            continue
        net = exit_net(t["entry"], exit_p)
        pnl = t["qty"] * (exit_p * (1 - config.SELL_COST) - t["entry"] * (1 + config.BUY_COST)) * rate_of(conn, t["symbol"])
        conn.execute("UPDATE agent_trades SET status='closed', exit_price=?, exit_ts=?, pnl=?, net=?, reason_exit=? WHERE id=?", (exit_p, now, pnl, net, reason, t["id"]))
        conn.execute("UPDATE agent_trades SET equity_after=? WHERE id=?", (equity(conn), t["id"]))
        closed += 1
        if t["signalled"]:
            pt = lambda v: currency.price_text(conn, t["symbol"], v)
            word = {"target": "target reached", "stop": "stop hit", "time": "time is up"}[reason]
            txt = f"Exit zone reached on {t['symbol']} ({word}) near {pt(exit_p)}. Result about {net * 100:+.2f}% after fees. If you followed the setup, this is where it closes."
            add_signal(conn, "SELL", t["symbol"], txt, exit_p, None, None, None, t["id"], now)
            db.add_alert(conn, "high", "trader_sell", t["symbol"], f"🤖 Exit zone reached: {t['symbol']}", txt, ref=f"agent:sell:{t['id']}")
    if closed:
        conn.commit()
        review(conn, now)
    return closed


def cycle(conn, assessments, now=None):
    """Called every minute with fresh assessments of the top coins: observe, and trade on paper where a trusted rule matches."""
    now = int(now or time.time())
    st = settings(conn)
    record(conn, assessments, now)
    opened = []
    if not st["on"] or stale(conn, now):
        return opened
    rules = active_rules(conn)
    if not rules:
        return opened
    open_n = conn.execute("SELECT COUNT(*) FROM agent_trades WHERE status='open'").fetchone()[0]
    for a in assessments:
        if not a.get("ok") or open_n >= st["max_open"] or a["mood"]["regime"] == "risk-off":
            continue
        if conn.execute("SELECT 1 FROM agent_trades WHERE symbol=? AND (status='open' OR exit_ts>?)", (a["symbol"], now - 3600)).fetchone():
            continue
        toks = set(tokens(a, now))
        for r in rules:
            if set(r["conds"]) <= toks:
                if conn.execute("SELECT COUNT(*) FROM agent_trades WHERE rule_id=? AND status='open'", (r["id"],)).fetchone()[0] >= MAX_PER_RULE:
                    continue
                tid = open_trade(conn, a["symbol"], a, r, now)
                if tid:
                    opened.append(tid)
                    open_n += 1
                break
    return opened


# ---------------------------------------------------------------- the exam
def _metrics(conn, now):
    rows = [dict(r) for r in conn.execute("SELECT * FROM agent_trades WHERE status='closed' ORDER BY exit_ts")]
    st = settings(conn)
    n = len(rows)
    pnls = [r["pnl"] for r in rows]
    gp, gl = sum(x for x in pnls if x > 0), -sum(x for x in pnls if x < 0)
    eq, peak, dd = st["wallet"], st["wallet"], 0.0
    for p in pnls:
        eq += p
        peak = max(peak, eq)
        dd = max(dd, (peak - eq) / peak * 100)
    first = rows[0]["ts"] if rows else None
    base = {}
    for k in CONFIGS:
        r = conn.execute(f"SELECT AVG({k}_net), COUNT({k}_net) FROM agent_obs WHERE {k}_out IS NOT NULL").fetchone()
        base[k] = r[0] if r[1] else None
    edge = None
    if n:
        edge = sum(r["net"] - (base.get(r["cfg"]) or 0.0) for r in rows) / n * 100
    by_mood = {}
    for r in rows:
        by_mood.setdefault(r["mood"], []).append(r["net"])
    moods_ok = sum(1 for v in by_mood.values() if len(v) >= 5 and sum(v) / len(v) > 0)
    last7 = sum(r["pnl"] for r in rows if r["exit_ts"] >= now - 7 * 86400)
    return {"n": n, "days": (now - first) / 86400 if first else 0, "ret": (eq / st["wallet"] - 1) * 100, "pf": gp / gl if gl else (None if not n else 99.0), "dd": dd, "edge": edge, "moods_ok": moods_ok,
            "last7": last7, "win": sum(1 for x in pnls if x > 0) / n if n else None, "equity": eq, "rows": rows, "base": base}


def exam(conn, now=None):
    now = int(now or time.time())
    st, m = settings(conn), _metrics(conn, now)
    crit = [
        {"key": "trades", "label": "Enough paper trades", "value": m["n"], "need": f"at least {st['min_trades']}", "ok": m["n"] >= st["min_trades"]},
        {"key": "days", "label": "Enough time", "value": round(m["days"], 1), "need": f"at least {st['min_days']} days", "ok": m["days"] >= st["min_days"]},
        {"key": "return", "label": "Profit after fees", "value": round(m["ret"], 2), "need": "above 0%", "ok": m["n"] > 0 and m["ret"] > 0},
        {"key": "pf", "label": "Profit factor (profits / losses)", "value": None if m["pf"] is None else round(m["pf"], 2), "need": f"at least {st['min_pf']:g}", "ok": m["pf"] is not None and m["pf"] >= st["min_pf"]},
        {"key": "dd", "label": "Biggest drop from a peak", "value": round(m["dd"], 2), "need": f"at most {st['max_dd']:g}%", "ok": m["n"] > 0 and m["dd"] <= st["max_dd"]},
        {"key": "edge", "label": "Better than random entries", "value": None if m["edge"] is None else round(m["edge"], 2), "need": f"at least +{st['min_edge']:g}% per trade", "ok": m["edge"] is not None and m["edge"] >= st["min_edge"]},
        {"key": "recent", "label": "Profit in the last 7 days", "value": round(m["last7"]), "need": "above 0", "ok": m["last7"] > 0},
        {"key": "moods", "label": "Works in more than one market mood", "value": m["moods_ok"], "need": f"at least {st['min_moods']}", "ok": m["moods_ok"] >= st["min_moods"]},
    ]
    labeled = conn.execute("SELECT COUNT(*) FROM agent_obs WHERE a_out IS NOT NULL").fetchone()[0]
    rules = conn.execute("SELECT COUNT(*) FROM agent_rules WHERE status='active'").fetchone()[0]
    passed = all(c["ok"] for c in crit)
    if st["approved"]:
        state = "paused" if st["paused"] else "live"
    elif labeled < MIN_LABELED and not rules and m["n"] == 0:
        state = "collecting"
    elif passed:
        state = "ready"
    else:
        state = "learning"
    return {"state": state, "passed": passed, "criteria": crit, "labeled": labeled, "rules": rules, "metrics": {k: v for k, v in m.items() if k != "rows"}}


def review(conn, now=None):
    """After every closed trade and every hour: tell the user when it is ready, and pause by itself if live results fall apart."""
    now = int(now or time.time())
    st = settings(conn)
    ex = exam(conn, now)
    if ex["state"] == "ready" and not db.get_setting(conn, "agent_ready_told", 0):
        db.set_setting(conn, "agent_ready_told", 1)
        db.add_alert(conn, "high", "trader_status", None, "🎓 NAXIS Trader passed your exam", "Open Trader to review its results and approve it. It sends no buy or sell signals until you do.", ref="agent:ready")
    if ex["state"] != "ready" and not st["approved"]:
        db.set_setting(conn, "agent_ready_told", 0) if not ex["passed"] else None
    if st["approved"] and not st["paused"]:
        rows = [dict(r) for r in conn.execute("SELECT pnl FROM agent_trades WHERE status='closed' AND signalled=1 ORDER BY exit_ts DESC LIMIT 20")]
        if len(rows) >= 12:
            gp, gl = sum(r["pnl"] for r in rows if r["pnl"] > 0), -sum(r["pnl"] for r in rows if r["pnl"] < 0)
            if gl > 0 and gp / gl < 1.0 or (ex["metrics"]["dd"] > st["max_dd"] * 1.5):
                pause(conn, "Recent results fell apart (profit factor below 1 over its last signals, or drawdown too large).")


def pause(conn, reason):
    db.set_setting(conn, "agent_paused", 1)
    db.set_setting(conn, "agent_pause_reason", reason)
    db.add_alert(conn, "high", "trader_status", None, "⏸ NAXIS Trader paused itself", reason + " No more signals until you press Resume.", ref=f"agent:pause:{int(time.time())}")


def approve(conn):
    ex = exam(conn)
    if not ex["passed"]:
        raise ValueError("It has not passed the exam yet. Approval is only possible after every criterion is met.")
    db.set_setting(conn, "agent_approved", 1)
    db.set_setting(conn, "agent_paused", 0)
    db.set_setting(conn, "agent_approved_ts", int(time.time()))
    add_signal(conn, "INFO", "", "You approved NAXIS Trader. From now on it sends setup and exit awareness alerts. You decide and act by hand.")


def revoke(conn):
    db.set_setting(conn, "agent_approved", 0)
    db.set_setting(conn, "agent_paused", 0)
    db.set_setting(conn, "agent_ready_told", 0)


def resume(conn):
    db.set_setting(conn, "agent_paused", 0)
    db.set_setting(conn, "agent_pause_reason", "")


def summary(conn, now=None):
    now = int(now or time.time())
    ex = exam(conn, now)
    st = settings(conn)
    trades = [dict(r) for r in conn.execute("SELECT * FROM agent_trades ORDER BY id DESC LIMIT 60")]
    curve, c = [[0, st["wallet"]]], st["wallet"]
    for r in sorted((t for t in trades if t["status"] == "closed"), key=lambda t: t["exit_ts"]):
        c += r["pnl"]
        curve.append([r["exit_ts"], c])
    obs = conn.execute("SELECT COUNT(*), SUM(a_out IS NOT NULL), SUM(a_out='UP') FROM agent_obs").fetchone()
    return {"settings": st, "exam": ex, "rules": active_rules(conn), "probation": [dict(r, conds=json.loads(r["conds"])) for r in conn.execute("SELECT * FROM agent_rules WHERE status='probation' ORDER BY id DESC")], "fwd_min": FWD_MIN, "dropped": conn.execute("SELECT COUNT(*) FROM agent_rules WHERE status='dropped'").fetchone()[0],
            "open": [t for t in trades if t["status"] == "open"], "recent": [t for t in trades if t["status"] == "closed"][:30], "curve": curve[-300:],
            "signals": [dict(r) for r in conn.execute("SELECT * FROM agent_signals ORDER BY id DESC LIMIT 40")],
            "obs": {"total": obs[0] or 0, "judged": obs[1] or 0, "up_a": obs[2] or 0},
            "breakeven_a": 100 * -cfg_net("a", "down") / (cfg_net("a", "up") - cfg_net("a", "down")), "configs": CONFIGS, "equity": equity(conn), "stale": stale(conn, now)}


def followed(conn, signal_id):
    """The user says: I bought this. Adds it to Portfolio (tagged) so real results can be compared with the paper trader."""
    from . import journal, paper
    s = conn.execute("SELECT * FROM agent_signals WHERE id=? AND action='BUY'", (int(signal_id),)).fetchone()
    if not s or not s["qty_user"]:
        raise ValueError("Set your budget in Trader settings first so NAXIS knows how much you bought.")
    pid = paper.open_position(conn, s["symbol"], s["price"], s["qty_user"], s["stop"], s["target"], "Followed NAXIS Trader")
    journal.set_entry(conn, pid, "Setup score", "Followed NAXIS Trader signal")
    conn.execute("UPDATE agent_signals SET followed=1 WHERE id=?", (s["id"],))
    conn.commit()
    return pid
