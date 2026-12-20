"""Independent checker for the 2026-12-19 calibration (written from PROTOCOL.md only).

  python3 results/calibration-2026-12-19/check.py   -> writes CHECK.json next to this file

Choices the protocol leaves open (stated here):
- tap time = clock-pair mapping of t_mono_ms (nearest pair before, as tools/label_match.py); det time = t_ms.
- greedy match: breaker taps in time order; each takes the unused predicted-breaker detection in
  [tap-4.0 s, tap+1.5 s] nearest to tap-1 s (label_match.py's tie-break).
- band: TP/FN by the tap's time, FP by the detection's time; median of GPS speed samples (km/h) within +-15 s.
  No GPS samples in the window -> band unknown -> counted in ALL only.
- MAIN km = sum over consecutive GPS samples (gap <= 5 s) of speed*dt where the sample's +-15 s median >= 20 km/h.
- FP "on a pothole tap" = an FP whose time lies in [pothole_tap-4.0 s, pothole_tap+1.5 s].
- fit tie-break after "current rule, then larger J": smaller L, then smaller Hc.
"""
from __future__ import annotations

import bisect
import gzip
import itertools
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STORE = ROOT / ".sba-data" / "raw-store"
DRIVES = ["01MA4MR9ZJW8WVYA7GN37P348P", "01MA703T6NBNW06103XQEK87DT",
          "01MA718YETNJ2XJTDP5GCSD9MW", "01MA72TV0KG7Y7EEW5W3YJVQMQ"]
HELD_OUT = "01MA7393QCXHGB53CR73YTXP3P"
PRE, POST, HALF = 4000.0, 1500.0, 15000.0
MAIN_KMH = 20.0
GRID = list(itertools.product([0.6, 0.8, 1.0, 1.2, 1.5], [0.15, 0.2, 0.25, 0.3, 0.35], [0, 1.5, 2, 2.5, 3, 3.5]))
CURRENT = (1.0, 0.25, 0)


def mono_to_epoch(pairs, t):
    ms = [p[1] for p in pairs]
    i = max(0, bisect.bisect_right(ms, t) - 1)
    e, m = pairs[i]
    return e + (t - m)


def load(d):
    assert d != HELD_OUT
    raw, der = STORE / "raw" / d, STORE / "derived" / d
    drive = json.loads((raw / "drive.json").read_text())
    dets = json.loads((der / "detections.json").read_text())
    gps = []
    for f in sorted(raw.glob("chunk-*.json.gz")):
        g = json.loads(gzip.open(f).read())["gps"]
        gps += [(t, v * 3.6) for t, v in zip(g["t_epoch_ms"], g["speed_mps"]) if v is not None]
    gps.sort()
    gt = [g[0] for g in gps]

    def band_speed(t):
        lo, hi = bisect.bisect_left(gt, t - HALF), bisect.bisect_right(gt, t + HALF)
        return statistics.median(g[1] for g in gps[lo:hi]) if hi > lo else None

    main_m = 0.0
    for (t0, v0), (t1, v1) in zip(gps, gps[1:]):
        dt = (t1 - t0) / 1000
        if 0 < dt <= 5:
            s = band_speed(t0)
            if s is not None and s >= MAIN_KMH:
                main_m += (v0 + v1) / 2 / 3.6 * dt
    pairs = drive["clock_pairs"]
    labs = [(mono_to_epoch(pairs, l["t_mono_ms"]), l["type"]) for l in drive["passenger_labels"]]
    brk = sorted(t for t, ty in labs if ty == "breaker")
    pot = sorted(t for t, ty in labs if ty == "pothole")
    ev = [dict(t=x["t_ms"], L=x["features"]["hit_len_m"], H=x["features"]["hf_frac"], J=x["features"]["jolt_peak"],
               s=band_speed(x["t_ms"])) for x in dets]
    return dict(id=d, brk=[(t, band_speed(t)) for t in brk], pot=pot, ev=ev, main_km=main_m / 1000)


def is_breaker(e, p):
    L, Hc, J = p
    return e["L"] >= L and e["H"] is not None and e["H"] < Hc and e["J"] >= J


def score(dr, p):
    preds = sorted((e for e in dr["ev"] if is_breaker(e, p)), key=lambda e: e["t"])
    used = set()
    out = {b: dict(tp=0, fp=0, fn=0, fp_on_pothole=0) for b in ("MAIN", "ALL")}
    for t, s in dr["brk"]:
        c = [(abs(e["t"] - (t - 1000)), j) for j, e in enumerate(preds) if j not in used and t - PRE <= e["t"] <= t + POST]
        k = "tp" if c else "fn"
        if c:
            used.add(min(c)[1])
        out["ALL"][k] += 1
        if s is not None and s >= MAIN_KMH:
            out["MAIN"][k] += 1
    for j, e in enumerate(preds):
        if j in used:
            continue
        onp = any(pt - PRE <= e["t"] <= pt + POST for pt in dr["pot"])
        for b in ("MAIN", "ALL"):
            if b == "MAIN" and not (e["s"] is not None and e["s"] >= MAIN_KMH):
                continue
            out[b]["fp"] += 1
            out[b]["fp_on_pothole"] += onp
    return out


def prf(c):
    tp, fp, fn = c["tp"], c["fp"], c["fn"]
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return dict(tp=tp, fp=fp, fn=fn, fp_on_pothole=c.get("fp_on_pothole", 0),
                precision=round(p, 4), recall=round(r, 4), f1=round(f, 4))


def add(a, b):
    return {k: a.get(k, 0) + b[k] for k in b}


def fit(train):
    best = []
    for p in GRID:
        c = {}
        for dr in train:
            c = add(c, score(dr, p)["MAIN"])
        best.append((prf(c)["f1"], p))
    top = max(f for f, _ in best)
    ties = [p for f, p in best if abs(f - top) < 1e-9]
    if CURRENT in ties:
        return CURRENT, top, len(ties)
    ties.sort(key=lambda p: (-p[2], p[0], p[1]))
    return ties[0], top, len(ties)


def main():
    data = {d: load(d) for d in DRIVES}
    folds, pooled = [], {"MAIN": {}, "ALL": {}}
    for d in DRIVES:
        p, trf1, nt = fit([data[x] for x in DRIVES if x != d])
        sc = score(data[d], p)
        for b in pooled:
            pooled[b] = add(pooled[b], sc[b])
        folds.append(dict(test=d, params=dict(L=p[0], Hc=p[1], J=p[2]), train_main_f1=trf1, n_tied=nt,
                          test_MAIN=prf(sc["MAIN"]), test_ALL=prf(sc["ALL"]),
                          test_main_km=round(data[d]["main_km"], 2)))
    main_km = sum(data[d]["main_km"] for d in DRIVES)
    cur, cur_pool = {}, {"MAIN": {}, "ALL": {}}
    for d in DRIVES:
        sc = score(data[d], CURRENT)
        cur[d] = dict(MAIN=prf(sc["MAIN"]), ALL=prf(sc["ALL"]), main_km=round(data[d]["main_km"], 2))
        for b in cur_pool:
            cur_pool[b] = add(cur_pool[b], sc[b])
    fp_all, f1_all, nt = fit(list(data.values()))
    fin = {"MAIN": {}, "ALL": {}}
    for d in DRIVES:
        sc = score(data[d], fp_all)
        for b in fin:
            fin[b] = add(fin[b], sc[b])
    res = dict(
        protocol="PROTOCOL.md", held_out_not_read=HELD_OUT,
        n_breaker_taps={d: len(data[d]["brk"]) for d in DRIVES},
        n_breaker_taps_main={d: sum(1 for _, s in data[d]["brk"] if s is not None and s >= MAIN_KMH) for d in DRIVES},
        main_km={d: round(data[d]["main_km"], 2) for d in DRIVES}, main_km_total=round(main_km, 2),
        lodo_folds=folds,
        lodo_pooled=dict(MAIN=prf(pooled["MAIN"]), ALL=prf(pooled["ALL"]),
                         MAIN_fp_per_km=round(pooled["MAIN"]["fp"] / main_km, 3)),
        current_rule=dict(params=dict(L=1.0, Hc=0.25, J=0), per_drive=cur,
                          pooled=dict(MAIN=prf(cur_pool["MAIN"]), ALL=prf(cur_pool["ALL"]),
                                      MAIN_fp_per_km=round(cur_pool["MAIN"]["fp"] / main_km, 3))),
        final_fit_all4=dict(params=dict(L=fp_all[0], Hc=fp_all[1], J=fp_all[2]), n_tied=nt,
                            in_sample_MAIN=prf(fin["MAIN"]), in_sample_ALL=prf(fin["ALL"]),
                            MAIN_fp_per_km=round(fin["MAIN"]["fp"] / main_km, 3)),
    )
    out = Path(__file__).with_name("CHECK.json")
    out.write_text(json.dumps(res, indent=1))
    print(json.dumps(dict(folds=[(f["test"][-6:], f["params"], f["test_MAIN"], f["test_ALL"]) for f in folds],
                          pooled=res["lodo_pooled"], current=res["current_rule"]["pooled"],
                          final=res["final_fit_all4"], taps=res["n_breaker_taps_main"], km=res["main_km"]), indent=1))


if __name__ == "__main__":
    main()
