"""Leave-one-drive-out calibration of the offline breaker rule + scoring of the fixed live detector (2026-12-19).

  python3 -I results/calibration-2026-12-19/calibrate.py      (writes results.json + tables.md next to this file)

Protocol: PROTOCOL.md (fixed before fitting). Implementation choices (fixed before any fold result was seen):
- One clock: drive mono ms. Taps use t_mono_ms; offline detections' epoch t_ms -> mono via the nearest clock pair
  before (inverse of tools/label_match.py mono_to_epoch); GPS uses t_recv_mono_ms; live replay events use t_mono_ms.
- Matching (score_live.py convention): breaker AND pothole taps, in time order, each take one-to-one the unused
  POSITIVE event (rule-called breaker / live pop) in [tap-4 s, tap+1.5 s] nearest to tap-1 s. Matched once over the
  whole drive, bands assigned afterwards.
- TP = breaker tap matched; FN = breaker tap not matched; FP = positive not matched to a breaker tap, split into
  on-pothole-tap / on-no-tap.
- Band: TP/FN by tap time, FP by event time; median GPS km/h over +-15 s; MAIN >= 20. No GPS in +-15 s -> UNKNOWN
  (counts in ALL only; number reported).
- Null hit_len_m or hf_frac -> not a breaker.
- F1 = 2TP/(2TP+FP+FN), 0 when TP = 0; compared exactly as fractions. Ties: current rule, then larger J, then larger
  L, then smaller Hc (most conservative). Tied-set size reported per fold.
- MAIN km = sum over consecutive GPS samples (gap <= 5 s) of speed * dt where the +-15 s median band is MAIN.
- Live: replays of the fixed live.ts as recorded (vehicle car), in live-replay/<id>.car.json.
"""
from __future__ import annotations

import bisect
import gzip
import json
import statistics
from fractions import Fraction
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
STORE = HERE.parents[1] / ".sba-data" / "raw-store"
DRIVES = [("01MA4MR9ZJW8WVYA7GN37P348P", "bus 20.6 min (recorded as car)"),
          ("01MA703T6NBNW06103XQEK87DT", "car 16:43"),
          ("01MA718YETNJ2XJTDP5GCSD9MW", "car 17:03"),
          ("01MA72TV0KG7Y7EEW5W3YJVQMQ", "car 17:31")]
HELD_OUT = "01MA7393QCXHGB53CR73YTXP3P"
assert HELD_OUT not in [d for d, _ in DRIVES]
PRE, POST, AIM = 4000.0, 1500.0, 1000.0
GRID_L = [0.6, 0.8, 1.0, 1.2, 1.5]
GRID_H = [0.15, 0.2, 0.25, 0.3, 0.35]
GRID_J = [0, 1.5, 2, 2.5, 3, 3.5]
CURRENT = (1.0, 0.25, 0)


def load(did):
    assert did != HELD_OUT
    raw, der = STORE / "raw" / did, STORE / "derived" / did
    drive = json.loads((raw / "drive.json").read_text())
    gps = []
    for f in sorted(raw.glob("chunk-*.json.gz")):
        g = json.loads(gzip.decompress(f.read_bytes())).get("gps") or {}
        for t, v in zip(g.get("t_recv_mono_ms") or [], g.get("speed_mps") or []):
            if v is not None and v >= 0:
                gps.append((t, v * 3.6))
    gps.sort()
    gt = [g[0] for g in gps]
    pairs = drive["clock_pairs"]
    es = [p[0] for p in pairs]

    def to_mono(te):
        i = max(0, bisect.bisect_right(es, te) - 1)
        return pairs[i][1] + (te - pairs[i][0])

    def band(t):
        lo, hi = bisect.bisect_left(gt, t - 15000), bisect.bisect_right(gt, t + 15000)
        v = [g[1] for g in gps[lo:hi]]
        if not v:
            return "UNKNOWN"
        return "MAIN" if statistics.median(v) >= 20 else "SLOW"

    dets = json.loads((der / "detections.json").read_text())
    for d in dets:
        d["t_mono"] = to_mono(d["t_ms"])
        d["band"] = band(d["t_mono"])
    taps = sorted([dict(l, band=band(l["t_mono_ms"])) for l in drive["passenger_labels"]
                   if l["type"] in ("breaker", "pothole")], key=lambda l: l["t_mono_ms"])
    main_km = 0.0
    bands = [band(t) for t, _ in gps]
    for k in range(1, len(gps)):
        dt = (gps[k][0] - gps[k - 1][0]) / 1000
        if 0 < dt <= 5 and bands[k] == "MAIN" and bands[k - 1] == "MAIN":
            main_km += gps[k][1] / 3.6 * dt / 1000
    live = json.loads((HERE / "live-replay" / f"{did}.car.json").read_text())["evs"]
    for e in live:
        e["band"] = band(e["t_mono_ms"])
    return dict(taps=taps, dets=dets, main_km=main_km, live=live, band=band)


BREAKER_ONLY = False  # sensitivity variant: match breaker taps only, then tag leftover FPs inside a pothole-tap window


def score(taps, pos_ts, pos_bands):
    if BREAKER_ONLY:
        return score_breaker_only(taps, pos_ts, pos_bands)
    return score_joint(taps, pos_ts, pos_bands)


def score_breaker_only(taps, pos_ts, pos_bands):
    bt = [t for t in taps if t["type"] == "breaker"]
    r = score_joint(bt, pos_ts, pos_bands)
    used, m = set(), {}
    for i, tap in enumerate(bt):
        tt = tap["t_mono_ms"]
        c = [(abs(e - (tt - AIM)), j) for j, e in enumerate(pos_ts) if j not in used and tt - PRE <= e <= tt + POST]
        if c:
            j = min(c)[1]
            used.add(j)
    pts = [t["t_mono_ms"] for t in taps if t["type"] == "pothole"]
    for j, e in enumerate(pos_ts):
        if j not in used and any(tt - PRE <= e <= tt + POST for tt in pts):
            for b in (pos_bands[j], "ALL"):
                r[b]["fp_pothole_tap"] += 1
                r[b]["fp_no_tap"] -= 1
    return r


def score_joint(taps, pos_ts, pos_bands):
    """pos_ts: times of positive events. Returns counts per band (MAIN, ALL, UNKNOWN, SLOW)."""
    used, m = set(), {}
    for i, tap in enumerate(taps):
        tt = tap["t_mono_ms"]
        c = [(abs(e - (tt - AIM)), j) for j, e in enumerate(pos_ts) if j not in used and tt - PRE <= e <= tt + POST]
        if c:
            j = min(c)[1]
            used.add(j)
            m[i] = j
    inv = {j: i for i, j in m.items()}
    r = {b: dict(tp=0, fn=0, fp=0, fp_pothole_tap=0, fp_no_tap=0, btaps=0) for b in ("MAIN", "SLOW", "UNKNOWN", "ALL")}
    for i, tap in enumerate(taps):
        if tap["type"] != "breaker":
            continue
        for b in (tap["band"], "ALL"):
            r[b]["btaps"] += 1
            r[b]["tp" if i in m else "fn"] += 1
    for j, b0 in enumerate(pos_bands):
        if j in inv and taps[inv[j]]["type"] == "breaker":
            continue
        for b in (b0, "ALL"):
            r[b]["fp"] += 1
            r[b]["fp_pothole_tap" if j in inv else "fp_no_tap"] += 1
    return r


def rule_pos(dets, L, H, J):
    out = []
    for d in dets:
        f = d["features"]
        hl, hf, jp = f.get("hit_len_m"), f.get("hf_frac"), f.get("jolt_peak")
        if hl is not None and hf is not None and jp is not None and hl >= L and hf < H and jp >= J:
            out.append(d)
    return out


def score_rule(D, rule):
    p = rule_pos(D["dets"], *rule)
    return score(D["taps"], [d["t_mono"] for d in p], [d["band"] for d in p])


def add(rs):
    out = {}
    for r in rs:
        for b, c in r.items():
            o = out.setdefault(b, {k: 0 for k in c})
            for k, v in c.items():
                o[k] += v
    return out


def f1(c):
    return Fraction(0) if c["tp"] == 0 else Fraction(2 * c["tp"], 2 * c["tp"] + c["fp"] + c["fn"])


def prf(c):
    p = c["tp"] / (c["tp"] + c["fp"]) if c["tp"] + c["fp"] else None
    r = c["tp"] / (c["tp"] + c["fn"]) if c["tp"] + c["fn"] else None
    return dict(c, precision=p, recall=r, f1=float(f1(c)))


def fit(data, ids):
    best, tied, rows = None, [], []
    for rule in product(GRID_L, GRID_H, GRID_J):
        c = add([score_rule(data[i], rule) for i in ids])["MAIN"]
        rows.append((rule, f1(c)))
    top = max(f for _, f in rows)
    tied = [r for r, f in rows if f == top]
    key = lambda r: (r == CURRENT, r[2], r[0], -r[1])  # noqa: E731
    return max(tied, key=key), float(top), tied


def fmt(x):
    return "-" if x is None else f"{x:.2f}"


def main():
    import sys
    global BREAKER_ONLY
    BREAKER_ONLY = "--breaker-only" in sys.argv
    sfx = "-breaker-only" if BREAKER_ONLY else ""
    data = {d: load(d) for d, _ in DRIVES}
    names = dict(DRIVES)
    ids = [d for d, _ in DRIVES]
    res = {"protocol": "PROTOCOL.md", "drives": {}, "folds": [], "current_rule": {}, "live": {}}
    md = []
    for d in ids:
        D = data[d]
        bt = [t for t in D["taps"] if t["type"] == "breaker"]
        res["drives"][d] = dict(name=names[d], main_km=round(D["main_km"], 3),
                                breaker_taps={b: sum(t["band"] == b for t in bt) for b in ("MAIN", "SLOW", "UNKNOWN")},
                                pothole_taps=sum(t["type"] == "pothole" for t in D["taps"]),
                                dets=len(D["dets"]), dets_unknown_band=sum(x["band"] == "UNKNOWN" for x in D["dets"]))
    md.append("## Drives\n\n| drive | name | breaker taps MAIN / SLOW / no-GPS | pothole taps | MAIN km | offline dets (no-GPS band) |")
    md.append("|---|---|---|---:|---:|---|")
    for d in ids:
        x = res["drives"][d]
        b = x["breaker_taps"]
        md.append(f"| `{d[:8]}` | {x['name']} | {b['MAIN']} / {b['SLOW']} / {b['UNKNOWN']} | {x['pothole_taps']} | "
                  f"{x['main_km']:.2f} | {x['dets']} ({x['dets_unknown_band']}) |")

    # LODO
    fold_scores, tied_main = [], []
    md.append("\n## Leave-one-drive-out folds\n\n| test drive | trained on | chosen L / Hc / J | train MAIN F1 | tied grid points | "
              "test MAIN TP/FP/FN | test ALL TP/FP/FN |")
    md.append("|---|---|---|---:|---:|---|---|")
    for d in ids:
        tr = [x for x in ids if x != d]
        rule, trf1, tied = fit(data, tr)
        nt = len(tied)
        s = score_rule(data[d], rule)
        tied_main.append([score_rule(data[d], r)["MAIN"] for r in tied])
        mj = max(r[2] for r in tied)
        protocol_ties = sorted({tuple(score_rule(data[d], r)["MAIN"][k] for k in ("tp", "fp", "fn"))
                                for r in tied if r[2] == mj})
        rng = sorted((c["tp"], c["fp"], c["fn"]) for c in tied_main[-1])
        fold_scores.append(s)
        res["folds"].append(dict(test=d, train=tr, rule=dict(L=rule[0], Hc=rule[1], J=rule[2]), train_main_f1=trf1,
                                 tied=nt, test_scores={b: s[b] for b in ("MAIN", "ALL")},
                                 tied_test_main_tp_fp_fn=sorted(set(rng)),
                                 protocol_tied_test_main_tp_fp_fn=protocol_ties))
        m, a = s["MAIN"], s["ALL"]
        md.append(f"| {names[d]} | {', '.join(names[x].split(' (')[0] for x in tr)} | {rule[0]} / {rule[1]} / {rule[2]} | "
                  f"{trf1:.3f} | {nt} | {m['tp']}/{m['fp']}/{m['fn']} | {a['tp']}/{a['fp']}/{a['fn']} |")
    pooled = add(fold_scores)
    # reporting only: pooled MAIN F1 over every combination of tied grid points (selection stays frozen)
    from itertools import product as _p
    combos = set()
    for pick in _p(*[sorted({(c["tp"], c["fp"], c["fn"]) for c in t}) for t in tied_main]):
        tp, fp, fn = (sum(x[k] for x in pick) for k in range(3))
        combos.add(float(f1(dict(tp=tp, fp=fp, fn=fn))))
    res["pooled_lodo_main_f1_range_over_ties"] = [min(combos), max(combos)]
    md.append("\nTied-set spread (reporting only; selection frozen). Test MAIN TP/FP/FN across each fold's tied grid "
              "points: " + "; ".join(f"{names[d]}: " + ", ".join(f"{a}/{b}/{c}" for a, b, c in f["tied_test_main_tp_fp_fn"])
                                       for d, f in zip(ids, res["folds"])) +
              f". Pooled MAIN F1 over all tie combinations: {min(combos):.2f} to {max(combos):.2f}. "
              "Restricted to the ties left after the protocol's own tie-break (larger J), test MAIN TP/FP/FN per fold: "
              + "; ".join(f"{names[d]}: " + ", ".join(f"{a}/{b}/{c}" for a, b, c in f["protocol_tied_test_main_tp_fp_fn"])
                          for d, f in zip(ids, res["folds"])) + " (one outcome each = the extra L/Hc keys change nothing).")
    nb = add(fold_scores[1:])
    km3 = sum(data[d]["main_km"] for d in ids[1:])
    res["lodo_3_nonbus"] = {b: prf(nb[b]) for b in ("MAIN", "ALL")}
    res["lodo_3_nonbus"]["MAIN"]["fp_per_main_km"] = nb["MAIN"]["fp"] / km3
    main_km = sum(data[d]["main_km"] for d in ids)
    res["pooled_lodo"] = {b: prf(pooled[b]) for b in ("MAIN", "ALL")}
    res["pooled_lodo"]["MAIN"]["fp_per_main_km"] = pooled["MAIN"]["fp"] / main_km
    res["main_km_total"] = main_km

    def prow(lbl, c):
        x = prf(c)
        return (f"| {lbl} | {c['tp']} | {c['fp']} ({c['fp_pothole_tap']} on pothole tap) | {c['fn']} | "
                f"{fmt(x['precision'])} | {fmt(x['recall'])} | {x['f1']:.2f} |")
    md.append("\n## Pooled leave-one-drive-out (each drive scored by a rule fitted without it)\n")
    md.append("| band | TP | FP | FN | precision | recall | F1 |\n|---|---:|---:|---:|---:|---:|---:|")
    md.append(prow("MAIN (>= 20 km/h)", pooled["MAIN"]))
    md.append(prow("ALL", pooled["ALL"]))
    md.append(prow("MAIN, 3 non-bus drives only (same set as the current-rule 'unseen' row)", nb["MAIN"]))
    md.append(f"\nFalse alarms on MAIN: {pooled['MAIN']['fp']} over {main_km:.2f} km = "
              f"{pooled['MAIN']['fp'] / main_km:.2f} per km.")

    # current rule
    md.append("\n## Current rule (L 1.0, Hc 0.25, J 0; picked on the bus drive only) per drive\n")
    md.append("| drive | MAIN TP/FP/FN | MAIN FP on pothole tap | ALL TP/FP/FN | ALL FP on pothole tap | note |\n|---|---|---:|---|---:|---|")
    cur = []
    for d in ids:
        s = score_rule(data[d], CURRENT)
        cur.append(s)
        res["current_rule"][d] = {b: s[b] for b in ("MAIN", "ALL")}
        m, a = s["MAIN"], s["ALL"]
        md.append(f"| {names[d]} | {m['tp']}/{m['fp']}/{m['fn']} | {m['fp_pothole_tap']} | {a['tp']}/{a['fp']}/{a['fn']} | "
                  f"{a['fp_pothole_tap']} | {'in-sample (rule picked here)' if d == ids[0] else 'not used to pick'} |")
    cs = add(cur)
    cs3 = add(cur[1:])
    res["current_rule"]["pooled_all4"] = {b: prf(cs[b]) for b in ("MAIN", "ALL")}
    res["current_rule"]["pooled_3_unseen"] = {b: prf(cs3[b]) for b in ("MAIN", "ALL")}
    md.append("\n| current rule pooled | TP | FP | FN | precision | recall | F1 |\n|---|---:|---:|---:|---:|---:|---:|")
    md.append(prow("3 drives it was not picked on, MAIN", cs3["MAIN"]))
    md.append(prow("3 drives it was not picked on, ALL", cs3["ALL"]))
    md.append(prow("all 4 drives, MAIN", cs["MAIN"]))
    md.append(prow("all 4 drives, ALL", cs["ALL"]))
    md.append(f"\nCurrent rule false alarms on MAIN: all 4 drives {cs['MAIN']['fp']}/{main_km:.2f} km = "
              f"{cs['MAIN']['fp'] / main_km:.2f} per km; 3 unseen drives {cs3['MAIN']['fp']}/{km3:.2f} km = {cs3['MAIN']['fp'] / km3:.2f} per km.")
    res["current_rule"]["fp_per_main_km_all4"] = cs["MAIN"]["fp"] / main_km
    res["current_rule"]["fp_per_main_km_3unseen"] = cs3["MAIN"]["fp"] / km3

    # final fit
    rule, f, tied = fit(data, ids)
    nt = len(tied)
    fs = add([score_rule(data[d], rule) for d in ids])
    res["final_fit"] = dict(rule=dict(L=rule[0], Hc=rule[1], J=rule[2]), train_main_f1=f, tied=nt,
                            in_sample={b: prf(fs[b]) for b in ("MAIN", "ALL")})
    md.append(f"\n## Final fit on all 4 drives (for shipping; IN-SAMPLE numbers)\n\nChosen: L {rule[0]}, Hc {rule[1]}, J {rule[2]} "
              f"({nt} grid points tie at MAIN F1 {f:.3f}).\n")
    md.append("| band | TP | FP | FN | precision | recall | F1 |\n|---|---:|---:|---:|---:|---:|---:|")
    md.append(prow("MAIN", fs["MAIN"]))
    md.append(prow("ALL", fs["ALL"]))

    # live
    md.append("\n## Live detector (fixed live.ts, current thresholds, replayed as recorded), pops scored\n")
    md.append("| drive | MAIN TP/FP/FN | MAIN FP on pothole tap | MAIN pops | ALL TP/FP/FN | ALL FP on pothole tap | ALL pops | note |")
    md.append("|---|---|---:|---:|---|---:|---:|---|")
    ls = []
    for d in ids:
        pops = [e for e in data[d]["live"] if e.get("notable")]
        s = score(data[d]["taps"], [e["t_mono_ms"] for e in pops], [e["band"] for e in pops])
        ls.append(s)
        res["live"][d] = {b: dict(s[b], pops=sum(e["band"] == b for e in pops) if b != "ALL" else len(pops)) for b in ("MAIN", "ALL")}
        m, a = s["MAIN"], s["ALL"]
        note = "fresh (not used in the live fix)" if d == ids[3] else "used while developing the live fix"
        md.append(f"| {names[d]} | {m['tp']}/{m['fp']}/{m['fn']} | {m['fp_pothole_tap']} | {res['live'][d]['MAIN']['pops']} | "
                  f"{a['tp']}/{a['fp']}/{a['fn']} | {a['fp_pothole_tap']} | {len(pops)} | {note} |")
    lsum = add(ls)
    res["live"]["pooled"] = {b: prf(lsum[b]) for b in ("MAIN", "ALL")}
    res["live"]["pooled"]["MAIN"]["fp_per_main_km"] = lsum["MAIN"]["fp"] / main_km
    md.append("\n| live pooled | TP | FP | FN | precision | recall | F1 |\n|---|---:|---:|---:|---:|---:|---:|")
    md.append(prow("MAIN", lsum["MAIN"]))
    md.append(prow("ALL", lsum["ALL"]))
    md.append(f"\nLive false alarms on MAIN: {lsum['MAIN']['fp']}/{main_km:.2f} km = {lsum['MAIN']['fp'] / main_km:.2f} per km.")

    md.append(f"\nLODO false alarms on MAIN, 3 non-bus drives: {nb['MAIN']['fp']}/{km3:.2f} km = {nb['MAIN']['fp'] / km3:.2f} per km.")
    (HERE / f"results{sfx}.json").write_text(json.dumps(res, indent=1, default=str))
    (HERE / f"tables{sfx}.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
