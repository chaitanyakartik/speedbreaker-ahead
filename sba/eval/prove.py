"""`make prove` (SPEC §13.6): the proof on REAL labelled test drives only. Refuses simulated drives.

Layout read: <drives_dir>/<drive_id>/drive.json + chunk-*.json.gz (docs/CONTRACTS.md §2) + labels.csv (SPEC §14.8)
[+ sync.json]. labels.csv `t_ms` is already on the synced clock (SPEC §14.8), so sync.json is only reported.

With no usable drive it prints exactly `no labelled real test drives yet`, writes nothing and exits 0.
Regression gate: if <expected> exists (a copy of metrics.json's "headline" block, written by hand by the owner, never
by this tool), the run fails when precision or recall moves by more than 0.02 or any count changes.

    python -m sba.eval.prove [--drive ID] [--drives-dir DIR] [--out DIR] [--expected FILE]
Env overrides: SBA_PROVE_DRIVES_DIR, SBA_PROVE_OUT, SBA_PROVE_EXPECTED.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
import sys
import time
from pathlib import Path

from sba.config import REPO_ROOT, git_sha, load_params
from sba.core.detect.resample import RateTooLowError
from sba.core.detect.run import detect_drive
from sba.eval.match import DONT_CARE, match_pass
from sba.eval.metrics import summarise

NO_DRIVES = "no labelled real test drives yet"
TOLS = (1.0, 2.0)
GATE_TOL = 0.02
MATCH_RULE = ("+-1.0 s per pass, one-to-one, greedy by smallest gap (+-2.0 s sensitivity alongside); breaker-class "
              "detections only; matches to " + "/".join(DONT_CARE) + " labels are counted separately, not as false "
              "alarms; bump_unknown and bump detections are not scored")


def load_chunks(d: Path) -> list[dict]:
    out = []
    for f in sorted(d.glob("chunk-*.json.gz")):
        with gzip.open(f, "rt") as fh:
            out.append(json.load(fh))
    return out


def load_labels(path: Path) -> list[dict]:
    rows = []
    with open(path, newline="") as fh:
        for r in csv.DictReader(fh):
            if not (r.get("t_ms") or "").strip():
                continue
            rows.append({"t_ms": float(r["t_ms"]), "class": (r.get("class") or "").strip(),
                         "pass_dir": (r.get("pass_dir") or "").strip(), "catalog_id": (r.get("catalog_id") or "")})
    return rows


def is_real(drive: dict) -> tuple[bool, str]:
    if drive.get("simulated") is True:
        return False, "simulated: true"
    if drive.get("provenance") != "real":
        return False, f"provenance is {drive.get('provenance')!r}, not 'real'"
    return True, ""


def evaluate(drive: dict, chunks: list[dict], labels: list[dict], params: dict) -> dict:
    """Detect and match one drive at every tolerance in TOLS."""
    track, _imu50, dets = detect_drive(drive, chunks, params)
    out = {"drive_id": drive.get("drive_id"), "level": track["level"], "profile": track["profile"],
           "rate_hz": track["imu_rate_hz_measured"], "mount_moved": track["mount_moved"], "warnings": track["warnings"],
           "n_detections_by_class": {}, "match": {}, "detections": dets}
    for d in dets:
        out["n_detections_by_class"][d["class"]] = out["n_detections_by_class"].get(d["class"], 0) + 1
    for tol in TOLS:
        out["match"][f"{tol:.1f}"] = match_pass(dets, labels, tol)
    return out


def _fmt_rate(r: dict) -> str:
    if r["value"] is None:
        return f"n/a (n={r['n']})"
    lo, hi = r["wilson95"]
    return f"{r['value']:.3f} ({r['k']}/{r['n']}, Wilson 95% {lo:.2f}-{hi:.2f})"


def headline(summary: dict) -> dict:
    return {"precision": summary["precision"]["value"], "recall": summary["recall"]["value"], "tp": summary["tp"],
            "fp": summary["fp"], "fn": summary["fn"], "n_breaker_labels": summary["n_breaker_labels"],
            "on_other": summary["on_other"]}


def gate(head: dict, expected: dict) -> list[str]:
    problems = []
    for k in ("precision", "recall"):
        a, b = head.get(k), expected.get(k)
        if (a is None) != (b is None) or (a is not None and abs(a - b) > GATE_TOL):
            problems.append(f"{k} {a} vs expected {b} (allowed +-{GATE_TOL})")
    for k in ("tp", "fp", "fn", "n_breaker_labels", "on_other"):
        if k in expected and head.get(k) != expected.get(k):
            problems.append(f"{k} {head.get(k)} vs expected {expected.get(k)} (counts must match exactly)")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m sba.eval.prove")
    ap.add_argument("--drive", default=None)
    ap.add_argument("--drives-dir", default=os.environ.get("SBA_PROVE_DRIVES_DIR") or str(REPO_ROOT / "data" / "drives"))
    ap.add_argument("--out", default=os.environ.get("SBA_PROVE_OUT") or str(REPO_ROOT / "results" / "prove"))
    ap.add_argument("--expected", default=os.environ.get("SBA_PROVE_EXPECTED") or str(REPO_ROOT / "data" / "expected.json"))
    a = ap.parse_args(argv)
    t_start = time.monotonic()
    params = load_params()
    params.setdefault("detector_version", "git:" + git_sha())
    sha = git_sha()
    root = Path(a.drives_dir)
    dirs = sorted(d for d in root.iterdir() if d.is_dir()) if root.is_dir() else []
    if a.drive:
        dirs = [d for d in dirs if d.name == a.drive]
    # SPEC §13.1: dev drives tune, test drives report. data/split.json (docs/CONTRACTS.md §13) lists the dev drives.
    split_path = Path(os.environ.get("SBA_SPLIT") or (REPO_ROOT / "data" / "split.json"))
    dev_ids: set[str] = set()
    if split_path.is_file():
        from sba.eval.split import load_split
        dev_ids = set(load_split(split_path)["dev"])
    elif dirs and not a.drive:
        print(f"WARNING: {split_path} not found: every real drive is scored, dev laps included (write the split first)")
    usable = []
    for d in dirs:
        dj = d / "drive.json"
        if not dj.exists():
            continue
        drive = json.loads(dj.read_text())
        ok, why = is_real(drive)
        if not ok:
            print(f"refused {d.name}: {why} (make prove runs on real labelled drives only)")
            continue
        if not (d / "labels.csv").exists():
            print(f"skipped {d.name}: no labels.csv")
            continue
        if not a.drive and d.name in dev_ids:
            print(f"skipped {d.name}: dev drive in {split_path} (SPEC §13.1: D1 is never in a headline number)")
            continue
        usable.append((d, drive))
    if not usable:
        print(NO_DRIVES)
        return 0

    results, skipped = [], []
    for d, drive in usable:
        try:
            r = evaluate(drive, load_chunks(d), load_labels(d / "labels.csv"), params)
        except RateTooLowError as e:
            print(f"skipped {d.name}: {e}")
            skipped.append({"drive_id": d.name, "reason": str(e)})
            continue
        if r["mount_moved"]:
            print(f"skipped {d.name}: mount_moved (left out of every reported number, SPEC §8.4)")
            skipped.append({"drive_id": d.name, "reason": "mount_moved"})
            continue
        sync = d / "sync.json"
        r["sync"] = json.loads(sync.read_text()) if sync.exists() else None
        results.append(r)
    if not results:
        print(NO_DRIVES)
        return 0

    summaries = {k: summarise([r["match"][k] for r in results]) for k in (f"{t:.1f}" for t in TOLS)}
    by_level = {}
    for lv in sorted({r["level"] for r in results}):
        by_level[str(lv)] = summarise([r["match"]["1.0"] for r in results if r["level"] == lv])
    head = headline(summaries["1.0"])
    elapsed = time.monotonic() - t_start

    if a.drive:
        r = results[0]
        print(f"REAL drive {r['drive_id']} | level {r['level']} | {r['profile']} {r['rate_hz']} Hz | "
              f"params {params['params_hash']} | git {sha}")
        m = r["match"]["1.0"]
        for row in m["rows"]:
            print(f"  det {row['det']} t_ms={row['t_ms']} -> {row['outcome']} label={row['label_class']} gap={row['gap_s']}")
        print(f"  breaker precision {_fmt_rate(summaries['1.0']['precision'])}")
        print(f"  breaker recall    {_fmt_rate(summaries['1.0']['recall'])}")
        print(f"  matches on {'/'.join(DONT_CARE)}: {m['on_other']}")
        return 0

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    metrics = {
        "provenance": "real", "params_hash": params["params_hash"], "params_version": params.get("params_version"),
        "git_sha": sha, "match_rule": MATCH_RULE, "n_drives": len(results), "skipped": skipped,
        "headline": head, "tol": summaries, "by_level": by_level,
        "per_drive": [{k: v for k, v in r.items() if k != "detections"} for r in results],
    }
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2, sort_keys=True) + "\n")
    s1, s2 = summaries["1.0"], summaries["2.0"]
    lines = [
        "# make prove: real labelled test drives", "",
        f"- params {params['params_hash']} ({params.get('params_version')}), git {sha}, {len(results)} drive(s), "
        f"elapsed {elapsed:.1f} s",
        f"- Match rule: {MATCH_RULE}.", "",
        "| metric | +-1.0 s | +-2.0 s (sensitivity) |", "|---|---|---|",
        f"| breaker precision | {_fmt_rate(s1['precision'])} | {_fmt_rate(s2['precision'])} |",
        f"| breaker recall | {_fmt_rate(s1['recall'])} | {_fmt_rate(s2['recall'])} |",
        f"| detections on {'/'.join(DONT_CARE)} (not scored) | {s1['on_other']} | {s2['on_other']} |", "",
        "| drive | level | profile | rate Hz | TP | FP | FN | on other |", "|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        m = r["match"]["1.0"]
        lines.append(f"| {r['drive_id']} | {r['level']} | {r['profile']} | {r['rate_hz']} | {m['tp']} | {m['fp']} | "
                     f"{m['fn']} | {m['on_other']} |")
    (out / "report.md").write_text("\n".join(lines) + "\n")
    print(f"REAL test drives: {len(results)} | params {params['params_hash']} | git {sha}")
    print(f"breaker precision {_fmt_rate(s1['precision'])}")
    print(f"breaker recall    {_fmt_rate(s1['recall'])}")
    print(f"wrote {out / 'metrics.json'} and {out / 'report.md'}")

    exp = Path(a.expected)
    if exp.exists():
        problems = gate(head, json.loads(exp.read_text()))
        if problems:
            for p_ in problems:
                print("REGRESSION: " + p_)
            return 1
        print("regression gate: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
