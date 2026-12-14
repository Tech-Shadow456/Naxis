"""Calibration: when NAXIS says '70% chance of +4% first', does it really happen about 70% of the time? Needs many judged predictions to mean anything."""


def calibration(conn, source="model", bins=10):
    rows = conn.execute("SELECT p.p_up, o.outcome FROM predictions p JOIN prediction_outcomes o ON o.prediction_id=p.id WHERE p.source=? AND p.p_up IS NOT NULL", (source,)).fetchall()
    out = [{"lo": i / bins, "hi": (i + 1) / bins, "n": 0, "pred": 0.0, "up": 0} for i in range(bins)]
    brier = 0.0
    for p, o in rows:
        b = out[min(bins - 1, int(p * bins))]
        b["n"] += 1
        b["pred"] += p
        hit = 1 if o == "UP" else 0
        b["up"] += hit
        brier += (p - hit) ** 2
    for b in out:
        b["pred"] = b["pred"] / b["n"] if b["n"] else None
        b["actual"] = b["up"] / b["n"] if b["n"] else None
    n = len(rows)
    base = sum(b["up"] for b in out) / n if n else None
    verdict = "Not enough judged predictions yet (need about 100)." if n < 100 else "Enough data to read the chart: bars near the diagonal mean the percentages can be trusted."
    return {"source": source, "n": n, "bins": out, "brier": brier / n if n else None, "base_rate": base, "verdict": verdict}
