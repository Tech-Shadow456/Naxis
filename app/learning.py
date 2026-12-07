"""Learning engine: trains candidate models on REAL saved history, compares them with a baseline,
records experiments, and handles human approval and rollback."""
import json
import os
import time

from . import config, db, news as newsmod, predictor
from .indicators import features_at, label_at, FEATURES
from .market import load_arrays


def build_dataset(conn, max_rows=12000, use_news=False, min_candles=120):
    """Turns saved candles into (time, coin, features, label). Features use the past only; labels use the future only.
    Rows where candles are missing in between are skipped (unreliable data)."""
    idx = newsmod.NewsIndex(conn) if use_news else None
    rows = []
    syms = [r[0] for r in conn.execute("SELECT symbol FROM candles WHERE interval='5m' GROUP BY symbol HAVING COUNT(*)>=?",
                                       (min_candles,))]
    H, S = config.HORIZON_CANDLES, config.CANDLE_SEC
    for s in syms:
        a = load_arrays(conn, s, limit=200000)
        c, h, l, v, ts = a["c"], a["h"], a["l"], a["v"], a["ts"]
        if not any(v):
            continue                    # price-only charts (no volume) are not used for training
        for i in range(30, len(c) - H):
            if ts[i + H] - ts[i] != H * S or ts[i] - ts[i - 20] != 20 * S:
                continue
            f = features_at(c, h, l, v, i)
            lab = label_at(c, h, l, i)
            if f is None or lab is None:
                continue
            if idx:
                f = f + [idx.score(newsmod.base_of(s), ts[i])]
            rows.append((ts[i], s, f, lab))
    rows.sort(key=lambda r: r[0])
    if len(rows) > max_rows:
        stride = len(rows) / max_rows
        rows = [rows[int(k * stride)] for k in range(max_rows)]
    return rows


def split_by_time(rows, train_frac=0.7):
    """Oldest 70% trains, newest 30% tests, with a 60-minute gap so no test label leaks into training."""
    cut_ts = rows[int(len(rows) * train_frac)][0]
    train = [r for r in rows if r[0] < cut_ts - config.HORIZON_SEC]
    test = [r for r in rows if r[0] >= cut_ts]
    return train, test


def train_candidate(conn, name="price_features", use_news=False, epochs=30, max_rows=12000):
    rows = build_dataset(conn, max_rows=max_rows, use_news=use_news)
    if len(rows) < 500:
        return {"ok": False, "reason": f"Only {len(rows)} usable rows of real data. Run the backfill first (need 500+)."}
    train, test = split_by_time(rows)
    if len(train) < 300 or len(test) < 100:
        return {"ok": False, "reason": "Not enough data to keep a separate unseen test period."}
    Xtr, ytr = [r[2] for r in train], [r[3] for r in train]
    Xte, yte = [r[2] for r in test], [r[3] for r in test]
    if len(set(ytr)) < 2:
        return {"ok": False, "reason": "Training data has only one kind of outcome."}
    if use_news and sum(1 for x in Xte if abs(x[-1]) > 1e-9) < 200:
        return {"ok": False, "reason": "Not enough news history yet (needs weeks of collected news)."}
    model = predictor.train(Xtr, ytr, epochs=epochs)
    base = predictor.baseline_model(ytr, len(Xtr[0]))
    m = predictor.evaluate(model, Xte, yte)
    bm = predictor.evaluate(base, Xte, yte)
    m["baseline_logloss"] = bm["logloss"]
    m["baseline_brier_up"] = bm["brier_up"]
    m["alert_p_up"] = predictor.pick_alert_threshold(m)
    m.update({"n_train": len(Xtr), "n_test": len(Xte), "use_news": use_news,
              "train_from": train[0][0], "test_from": test[0][0], "test_to": test[-1][0]})
    m["better_than_baseline"] = bool(m["logloss"] < m["baseline_logloss"] - 0.002)
    cur = conn.execute("INSERT INTO model_versions(name,created_ts,kind,metrics,status,note) VALUES(?,?,?,?,?,?)",
                       (name, int(time.time()), "softmax", json.dumps(m), "candidate", ""))
    mid = cur.lastrowid
    os.makedirs(config.MODELS_DIR, exist_ok=True)
    fpath = os.path.join(config.MODELS_DIR, f"model_{mid}.json")
    with open(fpath, "w") as f:
        json.dump({"model": model, "baseline": base, "alert_p_up": m["alert_p_up"], "use_news": use_news,
                   "features": FEATURES + (["news"] if use_news else [])}, f)
    conn.execute("UPDATE model_versions SET file=? WHERE id=?", (fpath, mid))
    conn.commit()
    return {"ok": True, "id": mid, "metrics": m}


def run_experiments(conn, epochs=30):
    """Trains the candidate models, compares each with the baseline, and records the results."""
    results = []
    for name, use_news, desc in (("price_features", False, "8 price/volume indicators"),
                                 ("price_plus_news", True, "same indicators + news sentiment")):
        r = train_candidate(conn, name, use_news, epochs=epochs)
        if r["ok"]:
            m = r["metrics"]
            verdict = ("BETTER than baseline on unseen data" if m["better_than_baseline"] else "NOT better than baseline")
            verdict += ("; alert level found" if m["alert_p_up"] else "; no profitable alert level, so no UP alerts")
            conn.execute("INSERT INTO experiments(ts,name,description,baseline,candidate,verdict,model_id) VALUES(?,?,?,?,?,?,?)",
                         (int(time.time()), name, desc, json.dumps({"logloss": m["baseline_logloss"]}),
                          json.dumps({"logloss": m["logloss"], "alert_p_up": m["alert_p_up"]}), verdict, r["id"]))
        else:
            verdict = "SKIPPED: " + r["reason"]
            conn.execute("INSERT INTO experiments(ts,name,description,baseline,candidate,verdict,model_id) VALUES(?,?,?,?,?,?,?)",
                         (int(time.time()), name, desc, "{}", "{}", verdict, None))
        conn.commit()
        results.append({"name": name, "result": r, "verdict": verdict})
    return results


def _history(conn):
    return json.loads(db.get_setting(conn, "approved_history", "[]"))


def approve(conn, model_id):
    """ONLY a human action (dashboard button with typed confirmation, or the command line)."""
    row = conn.execute("SELECT * FROM model_versions WHERE id=?", (model_id,)).fetchone()
    if not row or row["status"] != "candidate":
        raise ValueError("Only a candidate model can be approved.")
    hist = _history(conn)
    if hist:
        conn.execute("UPDATE model_versions SET status='retired' WHERE id=?", (hist[-1],))
    conn.execute("UPDATE model_versions SET status='approved' WHERE id=?", (model_id,))
    hist.append(model_id)
    db.set_setting(conn, "approved_history", json.dumps(hist))
    db.set_setting(conn, "active_model_id", model_id)


def reject(conn, model_id):
    conn.execute("UPDATE model_versions SET status='rejected' WHERE id=? AND status='candidate'", (model_id,))
    conn.commit()


def rollback(conn):
    """Goes back to the previously approved model (or to no model = baseline only)."""
    hist = _history(conn)
    if not hist:
        raise ValueError("Nothing to roll back.")
    cur = hist.pop()
    conn.execute("UPDATE model_versions SET status='rolled_back' WHERE id=?", (cur,))
    if hist:
        conn.execute("UPDATE model_versions SET status='approved' WHERE id=?", (hist[-1],))
        db.set_setting(conn, "active_model_id", hist[-1])
    else:
        conn.execute("DELETE FROM app_settings WHERE key='active_model_id'")
    db.set_setting(conn, "approved_history", json.dumps(hist))
    conn.commit()


def load_active_model(conn):
    """Returns (model_id, model_dict, meta_dict) or (None, None, {})."""
    mid = db.get_setting(conn, "active_model_id")
    if not mid:
        return None, None, {}
    row = conn.execute("SELECT file FROM model_versions WHERE id=?", (int(mid),)).fetchone()
    if not row or not row["file"] or not os.path.exists(row["file"]):
        return None, None, {}
    with open(row["file"]) as f:
        d = json.load(f)
    return int(mid), d["model"], d


def list_models(conn):
    out = []
    for r in conn.execute("SELECT * FROM model_versions ORDER BY id DESC LIMIT 50"):
        d = dict(r)
        d["metrics"] = json.loads(d["metrics"] or "{}")
        out.append(d)
    return out


def list_experiments(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM experiments ORDER BY id DESC LIMIT 50")]
