"""Leave-one-drive-out evaluation + final fit of the logistic-regression side model (PROTOCOL.md, fixed first).

  python3 results/ml-2026-12-20/fit_ml.py [--store <raw-store dir>] [--write-model]

Reuses results/calibration-2026-12-19/calibrate.py for loading, tap matching, scoring and the rule's LODO, so the
rule and the model are scored by the same code. Writes results.json + tables.md here; --write-model also writes
sba/params/ml_model.json.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
from sba.core.detect import ml as ML  # noqa: E402

spec = importlib.util.spec_from_file_location("calibrate", REPO / "results/calibration-2026-12-19/calibrate.py")
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)

LAMBDAS = [0.01, 0.03, 0.1, 0.3, 1.0]
THRS = [round(0.05 * k, 2) for k in range(1, 20)]


def label_candidates(D):
    """Joint tap matching over all candidates with a feature vector (calibrate.py convention): y=1 if matched to a
    breaker tap."""
    cand = [d for d in D["dets"] if ML.feature_vector(d) is not None]
    ts = [d["t_mono"] for d in cand]
    used, lab = set(), {}
    for tap in D["taps"]:
        tt = tap["t_mono_ms"]
        c = [(abs(e - (tt - C.AIM)), j) for j, e in enumerate(ts) if j not in used and tt - C.PRE <= e <= tt + C.POST]
        if c:
            j = min(c)[1]
            used.add(j)
            lab[j] = tap["type"] == "breaker"
    X = np.array([ML.feature_vector(d) for d in cand], dtype=float)
    y = np.array([1.0 if lab.get(j) else 0.0 for j in range(len(cand))])
    return cand, X, y


def fit_lr(X, y, lam):
    mu = X.mean(0)
    sd = X.std(0)
    sd[sd == 0] = 1.0
    Z = np.hstack([np.ones((len(X), 1)), (X - mu) / sd])
    n, k = Z.shape
    w = np.zeros(k)
    R = np.eye(k) * lam
    R[0, 0] = 0.0
    for _ in range(100):
        p = 1 / (1 + np.exp(-Z @ w))
        g = Z.T @ (p - y) / n + R @ w
        H = (Z * (p * (1 - p))[:, None]).T @ Z / n + R
        step = np.linalg.solve(H, g)
        w -= step
        if np.max(np.abs(step)) < 1e-10:
            break
    return dict(features=list(ML.FEATURES), means=mu.tolist(), scales=sd.tolist(), weights=w[1:].tolist(),
                bias=float(w[0]), l2=lam)


def probs(D, model):
    return [None if ML.feature_vector(d) is None else ML.predict_vec(ML.feature_vector(d), model) for d in D["dets"]]


def score_model(D, model, thr):
    ps = probs(D, model)
    pos = [d for d, p in zip(D["dets"], ps) if p is not None and p >= thr]
    return C.score(D["taps"], [d["t_mono"] for d in pos], [d["band"] for d in pos])


def train(data, ids, lam):
    """Fit on `ids` with lam, then the threshold maximising pooled MAIN F1 on the same drives (ties: higher)."""
    Xs, ys = zip(*[label_candidates(data[i])[1:] for i in ids])
    m = fit_lr(np.vstack(Xs), np.concatenate(ys), lam)
    best = max(THRS, key=lambda t: (C.f1(C.add([score_model(data[i], m, t) for i in ids])["MAIN"]), t))
    m["threshold"] = best
    return m


def pick_lambda(data, ids):
    """Inner leave-one-drive-out over `ids`; ties -> larger lambda."""
    rows = []
    for lam in LAMBDAS:
        sc = [score_model(data[h], m, m["threshold"]) for h in ids
              for m in [train(data, [i for i in ids if i != h], lam)]]
        rows.append((C.f1(C.add(sc)["MAIN"]), lam))
    return max(rows)[1], [(float(f), lam) for f, lam in rows]


def counts(c, km=None):
    x = C.prf(c)
    out = {k: x[k] for k in ("tp", "fp", "fn", "fp_pothole_tap", "precision", "recall", "f1")}
    for k in ("precision", "recall", "f1"):
        out[k] = None if out[k] is None else round(out[k], 4)
    if km:
        out["fp_per_km"] = round(c["fp"] / km, 3)
    return out


def main():
    store = sys.argv[sys.argv.index("--store") + 1] if "--store" in sys.argv else \
        str(REPO.parents[2] / ".sba-data" / "raw-store" if ".claude" in REPO.parts else REPO / ".sba-data" / "raw-store")
    C.STORE = Path(store)
    ids = [d for d, _ in C.DRIVES]
    names = dict(C.DRIVES)
    data = {d: C.load(d) for d in ids}
    km = sum(data[d]["main_km"] for d in ids)

    # rule LODO (calibrate.py code path) + self-check
    rule_scores, rule_folds = [], []
    for d in ids:
        rule, _, _ = C.fit(data, [x for x in ids if x != d])
        s = C.score_rule(data[d], rule)
        rule_scores.append(s)
        rule_folds.append(dict(test=d, rule=dict(L=rule[0], Hc=rule[1], J=rule[2]),
                               MAIN={k: s["MAIN"][k] for k in ("tp", "fp", "fn")}))
    rp = C.add(rule_scores)
    assert (rp["MAIN"]["tp"], rp["MAIN"]["fp"], rp["MAIN"]["fn"]) == (9, 2, 1), rp["MAIN"]
    assert abs(km - 6.54) < 0.01, km

    # model LODO
    ml_scores, ml_folds = [], []
    for d in ids:
        tr = [x for x in ids if x != d]
        lam, inner = pick_lambda(data, tr)
        m = train(data, tr, lam)
        s = score_model(data[d], m, m["threshold"])
        ml_scores.append(s)
        ml_folds.append(dict(test=d, l2=lam, threshold=m["threshold"], inner_main_f1_by_l2=inner,
                             MAIN={k: s["MAIN"][k] for k in ("tp", "fp", "fn")},
                             ALL={k: s["ALL"][k] for k in ("tp", "fp", "fn")}))
    mp = C.add(ml_scores)

    # final model on all 4
    lam, inner = pick_lambda(data, ids)
    final = train(data, ids, lam)
    fin = C.add([score_model(data[d], final, final["threshold"]) for d in ids])
    n_cand = sum(len(label_candidates(data[d])[0]) for d in ids)
    n_pos = int(sum(label_candidates(data[d])[2].sum() for d in ids))

    evaluation = {
        "method": "leave-one-drive-out on 4 labelled drives (fit on 3, score the 4th, pooled); MAIN = >= 20 km/h",
        "drives": len(ids), "main_breakers": rp["MAIN"]["tp"] + rp["MAIN"]["fn"], "main_km": round(km, 2),
        "rule": {"name": "breaker rule (hit length, smoothness, jolt)", "MAIN": counts(rp["MAIN"], km),
                 "ALL": counts(rp["ALL"])},
        "model": {"name": "ML model (logistic regression)", "MAIN": counts(mp["MAIN"], km), "ALL": counts(mp["ALL"])},
        "source": "results/ml-2026-12-20",
    }
    res = dict(protocol="PROTOCOL.md", candidates=n_cand, breaker_labelled_candidates=n_pos,
               rule_folds=rule_folds, model_folds=ml_folds, evaluation=evaluation,
               final=dict(l2=lam, inner_main_f1_by_l2=inner, threshold=final["threshold"],
                          in_sample={"MAIN": counts(fin["MAIN"], km), "ALL": counts(fin["ALL"])}))
    (HERE / "results.json").write_text(json.dumps(res, indent=1))

    def row(lbl, c):
        x = counts(c)
        f = lambda v: "-" if v is None else f"{v:.2f}"  # noqa: E731
        return (f"| {lbl} | {c['tp']} | {c['fp']} ({c['fp_pothole_tap']} on pothole tap) | {c['fn']} | {f(x['precision'])} | "
                f"{f(x['recall'])} | {x['f1']:.2f} |")
    md = [f"Candidates: {n_cand} detections, {n_pos} matched to a breaker tap (label 1).", "",
          "## Folds (model)", "", "| test drive | L2 | threshold | test MAIN TP/FP/FN | test ALL TP/FP/FN | rule fold MAIN TP/FP/FN |",
          "|---|---:|---:|---|---|---|"]
    for f, r in zip(ml_folds, rule_folds):
        md.append(f"| {names[f['test']]} | {f['l2']} | {f['threshold']} | {f['MAIN']['tp']}/{f['MAIN']['fp']}/{f['MAIN']['fn']} | "
                  f"{f['ALL']['tp']}/{f['ALL']['fp']}/{f['ALL']['fn']} | {r['MAIN']['tp']}/{r['MAIN']['fp']}/{r['MAIN']['fn']} |")
    md += ["", "## Pooled leave-one-drive-out", "", "| arm, band | TP | FP | FN | precision | recall | F1 |",
           "|---|---:|---:|---:|---:|---:|---:|",
           row("rule, MAIN", rp["MAIN"]), row("ML model, MAIN", mp["MAIN"]),
           row("rule, ALL", rp["ALL"]), row("ML model, ALL", mp["ALL"]), "",
           f"False alarms per MAIN km ({km:.2f} km): rule {rp['MAIN']['fp'] / km:.2f}, ML model {mp['MAIN']['fp'] / km:.2f}.",
           "", f"## Final model (all 4 drives; IN-SAMPLE)\n\nL2 {lam} (inner pooled MAIN F1 by L2: "
           + ", ".join(f"{la}: {f:.2f}" for f, la in inner) + f"), threshold {final['threshold']}.", "",
           "| band | TP | FP | FN | precision | recall | F1 |", "|---|---:|---:|---:|---:|---:|---:|",
           row("MAIN", fin["MAIN"]), row("ALL", fin["ALL"]), "",
           "Weights (standardised): " + ", ".join(f"{n} {w:+.3f}" for n, w in zip(ML.FEATURES, final["weights"]))
           + f", bias {final['bias']:+.3f}."]
    (HERE / "tables.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))

    if "--write-model" in sys.argv:
        out = {"name": "ML model (logistic regression)", "version": "ml-lr-2026-12-20", "created": "2026-12-20",
               "features": final["features"], "means": [round(v, 6) for v in final["means"]],
               "scales": [round(v, 6) for v in final["scales"]], "weights": [round(v, 6) for v in final["weights"]],
               "bias": round(final["bias"], 6), "threshold": final["threshold"], "l2": lam,
               "ln_v_floor_mps": round(ML.V_FLOOR_MPS, 6), "trained_on": ids,
               "note": "Side score only: the breaker rule decides what the map shows. results/ml-2026-12-20.",
               "evaluation": evaluation}
        path = REPO / "sba/params/ml_model.json"
        if path.exists() and "gbt" in json.loads(path.read_text()).get("evaluation", {}):  # fit_gbt.py's offline row
            evaluation["gbt"] = json.loads(path.read_text())["evaluation"]["gbt"]
        path.write_text(json.dumps(out, indent=1) + "\n")
        print("wrote sba/params/ml_model.json")


if __name__ == "__main__":
    main()
