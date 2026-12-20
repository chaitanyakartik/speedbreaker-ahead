"""Leave-one-drive-out evaluation of gradient-boosted trees (PROTOCOL.md addendum, fixed first). Offline only.

  uv run --with scikit-learn python results/ml-2026-12-20/fit_gbt.py [--store <raw-store dir>] [--write-model]

Reuses fit_ml.py (labels, counts) and calibrate.py (loading, scoring, rule LODO), so the rule, the LR and the GBT are
scored by the same code. Writes gbt_results.json here; --write-model adds evaluation["gbt"] to sba/params/ml_model.json
(the shipped LR model itself is left as it is). sklearn is a training-time tool here, never a runtime dependency.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
from sklearn.ensemble import GradientBoostingClassifier

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("fit_ml", HERE / "fit_ml.py")
F = importlib.util.module_from_spec(spec)
spec.loader.exec_module(F)
C, ML, REPO = F.C, F.ML, F.REPO

# simplest first, so ties (max keeps the first) go to the simpler setting
GRID = [dict(max_depth=d, n_estimators=n) for d in (1, 2) for n in (50, 100)]


def fit_gbt(X, y, cfg):
    return GradientBoostingClassifier(learning_rate=0.1, random_state=0, **cfg).fit(X, y)


def score_gbt(D, clf, thr):
    fv = [ML.feature_vector(d) for d in D["dets"]]
    idx = [i for i, v in enumerate(fv) if v is not None]
    p = clf.predict_proba(np.array([fv[i] for i in idx], dtype=float))[:, 1] if idx else []
    pos = [D["dets"][i] for i, pi in zip(idx, p) if pi >= thr]
    return C.score(D["taps"], [d["t_mono"] for d in pos], [d["band"] for d in pos])


def train(data, ids, cfg):
    Xs, ys = zip(*[F.label_candidates(data[i])[1:] for i in ids])
    clf = fit_gbt(np.vstack(Xs), np.concatenate(ys), cfg)
    thr = max(F.THRS, key=lambda t: (C.f1(C.add([score_gbt(data[i], clf, t) for i in ids])["MAIN"]), t))
    return clf, thr


def pick_cfg(data, ids):
    rows = []
    for k, cfg in enumerate(GRID):
        sc = [score_gbt(data[h], clf, thr) for h in ids
              for clf, thr in [train(data, [i for i in ids if i != h], cfg)]]
        rows.append((C.f1(C.add(sc)["MAIN"]), -k))
    best = max(rows)
    return GRID[-best[1]], [(float(f), GRID[-k]) for f, k in rows]


def main():
    store = sys.argv[sys.argv.index("--store") + 1] if "--store" in sys.argv else \
        str(REPO.parents[2] / ".sba-data" / "raw-store" if ".claude" in REPO.parts else REPO / ".sba-data" / "raw-store")
    C.STORE = Path(store)
    ids = [d for d, _ in C.DRIVES]
    names = dict(C.DRIVES)
    data = {d: C.load(d) for d in ids}
    km = sum(data[d]["main_km"] for d in ids)
    assert abs(km - 6.54) < 0.01, km

    scores, folds = [], []
    for d in ids:
        tr = [x for x in ids if x != d]
        cfg, inner = pick_cfg(data, tr)
        clf, thr = train(data, tr, cfg)
        s = score_gbt(data[d], clf, thr)
        scores.append(s)
        folds.append(dict(test=d, name=names[d], cfg=cfg, threshold=thr, inner_main_f1_by_cfg=inner,
                          MAIN={k: s["MAIN"][k] for k in ("tp", "fp", "fn")},
                          ALL={k: s["ALL"][k] for k in ("tp", "fp", "fn")}))
    p = C.add(scores)
    gbt = {"name": "Gradient-boosted trees", "MAIN": F.counts(p["MAIN"], km), "ALL": F.counts(p["ALL"]),
           "note": "evaluated offline (sklearn GradientBoostingClassifier, results/ml-2026-12-20/fit_gbt.py); "
                   "not used in the pipeline"}
    res = dict(protocol="PROTOCOL.md (addendum: gradient-boosted trees)", folds=folds, gbt=gbt)
    (HERE / "gbt_results.json").write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps(res, indent=1))

    if "--write-model" in sys.argv:
        path = REPO / "sba/params/ml_model.json"
        m = json.loads(path.read_text())
        m["evaluation"]["gbt"] = gbt
        path.write_text(json.dumps(m, indent=1) + "\n")
        print("added evaluation.gbt to sba/params/ml_model.json")


if __name__ == "__main__":
    main()
