"""`make prove-sim`: SIMULATED plumbing check. Synthetic drives -> detect_drive -> match -> metrics.

Never accuracy: every console line and every output line says SIMULATED. Deterministic (seed 17), offline.
Writes results/prove-sim/metrics.json and report.md (gitignored; synthetic numbers are never committed).

    python -m sba.eval.prove_sim [--out DIR]      (env: SBA_PROVE_SIM_OUT)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from sba.config import REPO_ROOT, git_sha, load_params
from sba.eval.match import DONT_CARE
from sba.eval.metrics import summarise
from sba.eval.prove import MATCH_RULE, TOLS, _fmt_rate, evaluate
from sba.sim.synth_drive import make_drive

SEED = 17
SIM = "SIMULATED — synthetic plumbing check, not accuracy"

# One route, both directions; humps, a pothole and a raised manhole; two turns.
ROUTE = [["straight", 300.0], ["turn", 90.0, 15.0], ["straight", 250.0], ["turn", -60.0, 25.0], ["straight", 300.0]]
HUMPS = [{"at_m": 150.0}, {"at_m": 450.0, "chord_m": 3.0, "rise_m": 0.07}, {"at_m": 750.0, "chord_m": 4.0, "rise_m": 0.10}]
OTHERS = [{"at_m": 220.0, "len_m": 0.5, "height_m": -0.04, "track": "left"},
          {"at_m": 600.0, "len_m": 0.8, "height_m": 0.02, "track": "right"}]
BASE = {"route": ROUTE, "humps": HUMPS, "others": OTHERS}

DRIVES = [
    ("fwd-20kmh", {"direction": "fwd", "speed_kmh": 20.0}),
    ("rev-30kmh", {"direction": "rev", "speed_kmh": 30.0}),
    ("fwd-40kmh", {"direction": "fwd", "speed_kmh": 40.0}),
    ("rev-15kmh-30Hz-interval-in-s", {"direction": "rev", "speed_kmh": 15.0, "imu_hz": 30.0, "interval_unit": "s"}),
    ("fwd-mixed-braking-null-speed", {"direction": "fwd", "speed_null_frac": 1.0,
                                       "speed_knots": [[0, 35], [120, 35], [140, 18], [170, 18], [260, 40],
                                                       [400, 40], [420, 12], [480, 12], [560, 30], [900, 30]]}),
    ("rev-10kmh-crawl", {"direction": "rev", "speed_kmh": 10.0}),
]


def run(out_dir: Path, echo=print) -> dict:
    t0 = time.monotonic()
    params = load_params()
    sha = git_sha()
    params.setdefault("detector_version", "git:" + sha)
    tag = f"{SIM} | params {params['params_hash']} | git {sha}"

    def say(msg: str) -> None:
        echo(f"[SIMULATED] {msg} | {tag}")

    say("generating synthetic drives (seed 17)")
    per = []
    for k, (name, spec) in enumerate(DRIVES):
        sp = dict(BASE, **spec)
        drive, chunks, truth = make_drive(sp, SEED * 100 + k)
        r = evaluate(drive, chunks, truth, params)
        r["name"] = name
        r["provenance"] = "SIMULATED"
        r["n_truth"] = {c: sum(1 for t in truth if t["class"] == c) for c in ("breaker", "other")}
        per.append(r)
        m = r["match"]["1.0"]
        say(f"{name}: level {r['level']} {r['profile']} {r['rate_hz']} Hz | TP {m['tp']} FP {m['fp']} FN {m['fn']} "
            f"on-other {m['on_other']} | classes {r['n_detections_by_class']}")
    summaries = {f"{t:.1f}": summarise([r["match"][f"{t:.1f}"] for r in per]) for t in TOLS}
    s1, s2 = summaries["1.0"], summaries["2.0"]
    headline = (f"breaker precision {_fmt_rate(s1['precision'])}, recall {_fmt_rate(s1['recall'])} at +-1.0 s; "
                f"recall {_fmt_rate(s2['recall'])} at +-2.0 s")
    say(headline)

    metrics = {
        "provenance": "SIMULATED", "label": SIM, "params_hash": params["params_hash"],
        "params_version": params.get("params_version"), "git_sha": sha, "seed": SEED, "match_rule": MATCH_RULE,
        "headline": "SIMULATED: " + headline, "tol": summaries,
        "per_drive": [{"provenance": "SIMULATED", "name": r["name"], "drive_id": r["drive_id"], "level": r["level"],
                       "profile": r["profile"], "rate_hz": r["rate_hz"], "n_truth": r["n_truth"],
                       "n_detections_by_class": r["n_detections_by_class"],
                       "match": {k: {kk: vv for kk, vv in v.items() if kk != "rows"} for k, v in r["match"].items()}}
                      for r in per],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, sort_keys=True) + "\n")
    P = "SIMULATED"
    lines = [
        f"# {SIM}",
        f"{P}: params {params['params_hash']} ({params.get('params_version')}), git {sha}, seed {SEED}. "
        f"{P} drives from sba/sim/synth_drive.py; these numbers check the plumbing and are never quoted as accuracy.",
        f"{P}: match rule: {MATCH_RULE}.",
        f"{P}: headline: {headline}.",
        "",
    ]
    for r in per:
        m = r["match"]["1.0"]
        lines.append(f"- {P} drive `{r['name']}` ({r['drive_id']}): level {r['level']}, profile {r['profile']}, "
                     f"{r['rate_hz']} Hz; truth {r['n_truth']['breaker']} breakers + {r['n_truth']['other']} other; "
                     f"TP {m['tp']}, FP {m['fp']}, FN {m['fn']}, on {'/'.join(DONT_CARE)} {m['on_other']}; "
                     f"detections by class {json.dumps(r['n_detections_by_class'], sort_keys=True)}")
    lines += ["", f"{P} (+-2.0 s sensitivity): precision {_fmt_rate(s2['precision'])}, recall {_fmt_rate(s2['recall'])}."]
    (out_dir / "report.md").write_text("\n".join(lines) + "\n")
    say(f"wrote {out_dir / 'metrics.json'} and {out_dir / 'report.md'} in {time.monotonic() - t0:.1f} s")
    return metrics


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m sba.eval.prove_sim")
    ap.add_argument("--out", default=os.environ.get("SBA_PROVE_SIM_OUT") or str(REPO_ROOT / "results" / "prove-sim"))
    a = ap.parse_args(argv)
    run(Path(a.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
