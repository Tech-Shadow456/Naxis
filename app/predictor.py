"""Small statistical model (softmax regression, pure Python). Three outcomes: UP, DOWN, EXPIRED."""
import math
import random

from . import config

CLASSES = ["UP", "DOWN", "EXPIRED"]
NET = {"UP": config.WIN_NET, "DOWN": config.LOSS_NET, "EXPIRED": config.EXPIRED_NET}


def softmax(z):
    m = max(z)
    e = [math.exp(x - m) for x in z]
    s = sum(e)
    return [x / s for x in e]


def baseline_model(y, n_features):
    """The 'do nothing clever' model: always predicts how often each outcome happened in the past."""
    n = max(1, len(y))
    pri = [max(y.count(c), 1) / n for c in CLASSES]
    s = sum(pri)
    return {"kind": "baseline", "mean": [0.0] * n_features, "std": [1.0] * n_features,
            "W": [[0.0] * n_features for _ in CLASSES], "b": [math.log(p / s) for p in pri]}


def predict(model, x):
    z = []
    for k in range(3):
        w = model["W"][k]
        z.append(model["b"][k] + sum(((x[j] - model["mean"][j]) / model["std"][j]) * w[j] for j in range(len(x))))
    return softmax(z)


def train(X, y, epochs=40, lr=0.05, l2=1e-3, batch=128, seed=1):
    """Mini-batch gradient descent. X = list of feature lists, y = list of 'UP'/'DOWN'/'EXPIRED'."""
    n, F = len(X), len(X[0])
    mean = [sum(r[j] for r in X) / n for j in range(F)]
    std = [max(math.sqrt(sum((r[j] - mean[j]) ** 2 for r in X) / n), 1e-9) for j in range(F)]
    Xs = [[(r[j] - mean[j]) / std[j] for j in range(F)] for r in X]
    yi = [CLASSES.index(c) for c in y]
    m = baseline_model(y, F)
    W, b = m["W"], m["b"]
    rng = random.Random(seed)
    idx = list(range(n))
    for ep in range(epochs):
        rng.shuffle(idx)
        step = lr / (1.0 + 0.05 * ep)
        for s in range(0, n, batch):
            part = idx[s:s + batch]
            gW = [[0.0] * F for _ in range(3)]
            gb = [0.0] * 3
            for i in part:
                x = Xs[i]
                z = [b[k] + sum(x[j] * W[k][j] for j in range(F)) for k in range(3)]
                p = softmax(z)
                for k in range(3):
                    d = p[k] - (1.0 if k == yi[i] else 0.0)
                    gb[k] += d
                    row = gW[k]
                    for j in range(F):
                        row[j] += d * x[j]
            inv = 1.0 / len(part)
            for k in range(3):
                b[k] -= step * gb[k] * inv
                for j in range(F):
                    W[k][j] -= step * (gW[k][j] * inv + l2 * W[k][j])
    return {"kind": "softmax", "mean": mean, "std": std, "W": W, "b": b}


def evaluate(model, X, y):
    """Honest scores on data the model never saw. Includes what following its UP signals would have earned."""
    n = len(X)
    probs = [predict(model, x) for x in X]
    ll = -sum(math.log(max(p[CLASSES.index(t)], 1e-9)) for p, t in zip(probs, y)) / n
    brier = sum((p[0] - (1.0 if t == "UP" else 0.0)) ** 2 for p, t in zip(probs, y)) / n
    out = {"n": n, "logloss": ll, "brier_up": brier, "up_rate": y.count("UP") / n,
           "down_rate": y.count("DOWN") / n, "expired_rate": y.count("EXPIRED") / n, "thresholds": []}
    for thr in (0.10, 0.15, 0.20, 0.25, 0.30, 0.40, 0.50, 0.60, 0.70):
        sel = [t for p, t in zip(probs, y) if p[0] >= thr]
        if sel:
            ev = sum(NET[t] for t in sel) / len(sel)
            out["thresholds"].append({"thr": thr, "n": len(sel), "up_precision": sel.count("UP") / len(sel), "ev_net": ev})
    cal = []
    for lo in (0.0, 0.05, 0.10, 0.20, 0.30, 0.50):
        hi = {0.0: 0.05, 0.05: 0.10, 0.10: 0.20, 0.20: 0.30, 0.30: 0.50, 0.50: 1.01}[lo]
        sel = [t for p, t in zip(probs, y) if lo <= p[0] < hi]
        if sel:
            cal.append({"lo": lo, "hi": min(hi, 1.0), "n": len(sel), "predicted": sum(p[0] for p in probs if lo <= p[0] < hi) / len(sel),
                        "actual": sel.count("UP") / len(sel)})
    out["calibration"] = cal
    return out


def pick_alert_threshold(metrics, min_n=30):
    """Lowest P(UP) level where following signals made money after costs on unseen data. None = not reliable."""
    for t in metrics["thresholds"]:
        if t["n"] >= min_n and t["ev_net"] > 0:
            return t["thr"]
    return None
