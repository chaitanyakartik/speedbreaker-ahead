"""`make tune`: grid-search the detector's DEFAULT params on DEV drives only (SPEC §13.1, §13.5). Never writes params.

    python tools/tune.py [--split data/split.json] [--drives-dir DIR] [--grid grid.json] [--params FILE]
                         [--drive ID ...] [--out report.json]

- Opens ONLY the drives listed under `dev` in `data/split.json` (docs/CONTRACTS.md §13). It never lists the drives
  directory, so a test lap is never read. Refuses: no split file; a drive in both lists; `--drive` naming a test drive
  or a drive not in the split; a SIMULATED / non-real dev drive; a dev drive with no labels.csv or no timed label rows.
  Skips (and says so) a drive with `mount_moved` or an IMU rate below 25 Hz, as `make prove` does.
- Where a dev drive is read from: `<drives-dir>/<id>/` (default `$SBA_PROVE_DRIVES_DIR` or `data/drives`, the
  freeze-fixture layout, labels.csv beside it); else the local raw store `$SBA_DATA_DIR/raw-store/raw/<id>/` with
  labels in `$SBA_DATA_DIR/labels/<id>/labels.csv` (sba/eval/labels.py rule).
- Grid: dotted param paths -> list of values; every path must already exist in the params (a typo would otherwise
  tune nothing). Default grid below; `--grid FILE` replaces it. The params in use (`--params`, else `SBA_PARAMS`, else
  default.json) are always one row, marked `*default`. Each row runs `detect_drive` on a deep copy.
- Scoring: `sba/eval/match.py` per drive at ±1.0 s (SPEC §13.4) and `sba/eval/metrics.py`: breaker precision and
  recall with k/n and Wilson 95%, F1, and matches to other/rumble/seen_not_crossed (not false alarms).
- Sort: rows meeting the SPEC §13.5 precision target (>= 0.75) first, by recall; then the rest by F1. Ties: F1, then
  precision, then grid order.
- Severity (default params only): per matched breaker (per pass, not the per-breaker median q_b), q = jolt_front x
  (v_ref / v)^gamma via `sba.core.severity.table.qualifying`, graded with `grade_of`, against the spoken rating 1/2/3
  in labels.csv; plus a SUGGESTED pair of cut points that best agrees with the ratings (exhaustive over observed q).
- Output: stdout only. `--out FILE` also writes a JSON report there (nowhere by default). Every line printed and the
  report say DEV DRIVES ONLY: tuning, not a reported number.
"""
from __future__ import annotations

import argparse
import copy
import gzip
import itertools
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sba.config import PARAMS_DIR, data_dir, git_sha, load_params  # noqa: E402
from sba.core.detect.resample import RateTooLowError  # noqa: E402
from sba.core.detect.run import detect_drive  # noqa: E402
from sba.core.severity.table import grade_of, qualifying  # noqa: E402
from sba.eval.labels import fixtures_dir, read_labels_csv  # noqa: E402
from sba.eval.match import DONT_CARE, match_pass  # noqa: E402
from sba.eval.metrics import summarise  # noqa: E402
from sba.eval.prove import is_real  # noqa: E402
from sba.eval.split import DEFAULT_PATH as SPLIT_PATH  # noqa: E402
from sba.eval.split import SplitError, check_dev, load_split  # noqa: E402

BANNER = "DEV DRIVES ONLY — tuning, not a reported number"
SIM_BANNER = "SIMULATED drives (test harness only) — not data, not a reported number"
TOL_S = 1.0  # SPEC §13.4
PRECISION_TARGET = 0.75  # SPEC §13.5 per-pass breaker precision target
RECALL_TARGET = 0.80  # SPEC §13.5 per-pass breaker recall target
DEFAULT_GRID = {
    "events.k_sigma": [3.0, 3.5, 4.0, 5.0],
    "events.T_min_mps2": [1.0, 1.2, 1.5],
    # 0.0 switches the SPEC §8.5 braking rule off: a braking-flagged event is then kept whenever its window has energy
    "masks.brake_hf_min_frac": [0.0, 0.15, 0.30],
}


class Refused(Exception):
    """The tool will not run on this input (message for the owner)."""


# ---------------- params paths ----------------
def get_path(params: dict, dotted: str):
    cur = params
    for k in dotted.split("."):
        if not isinstance(cur, dict) or k not in cur:
            raise KeyError(dotted)
        cur = cur[k]
    return cur


def set_path(params: dict, dotted: str, value) -> None:
    keys = dotted.split(".")
    cur = params
    for k in keys[:-1]:
        cur = cur[k]
    if keys[-1] not in cur:
        raise KeyError(dotted)
    cur[keys[-1]] = value


def validate_grid(grid: dict, params: dict) -> dict:
    if not isinstance(grid, dict) or not grid:
        raise Refused("grid must be a non-empty JSON object {\"section.key\": [values, ...]}")
    out = {}
    for k, vals in grid.items():
        try:
            cur = get_path(params, k)
        except KeyError:
            raise Refused(f"grid key {k!r} is not in the params (a typo would tune nothing)") from None
        if isinstance(cur, (dict, list, bool)) or not isinstance(cur, (int, float)):
            raise Refused(f"grid key {k!r} is not a number in the params")
        if not isinstance(vals, list) or not vals or not all(
                isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
            raise Refused(f"grid key {k!r}: values must be a non-empty list of numbers")
        if isinstance(cur, int):  # keep an int param an int (filters.bp_order, events.rumble_min_triggers, ...)
            if not all(float(v).is_integer() for v in vals):
                raise Refused(f"grid key {k!r} is an integer param; got {vals}")
            out[k] = list(dict.fromkeys(int(v) for v in vals))
        else:
            out[k] = list(dict.fromkeys(float(v) for v in vals))
    return out


def combos(grid: dict, params: dict) -> list[dict]:
    """Every combination, in grid order; the params' own values are always one row (added if the grid omits them)."""
    keys = list(grid)
    default = {k: get_path(params, k) for k in keys}
    rows = [dict(zip(keys, vs)) for vs in itertools.product(*(grid[k] for k in keys))]
    if default not in rows:
        rows.append(default)
    return [{"overrides": r, "is_default": r == default} for r in rows]


# ---------------- loading ----------------
def _read_chunks(d: Path) -> list[dict]:
    out = []
    for f in sorted(d.glob("chunk-*.json.gz")):
        with gzip.open(f, "rt") as fh:
            out.append(json.load(fh))
    return out


def locate(drive_id: str, drives_dir: Path, raw_root: Path | None) -> tuple[Path, Path]:
    """(directory holding drive.json + chunks, labels.csv path)."""
    fx = Path(drives_dir) / drive_id
    if (fx / "drive.json").is_file():
        return fx, fx / "labels.csv"
    if raw_root is not None:
        raw = Path(raw_root) / "raw-store" / "raw" / drive_id
        if (raw / "drive.json").is_file():
            return raw, Path(raw_root) / "labels" / drive_id / "labels.csv"
    raise Refused(f"dev drive {drive_id} not found in {drives_dir} or the local raw store")


def load_dev_drives(split_path: Path, drives_dir: Path, raw_root: Path | None = None, only: list[str] | None = None,
                    allow_simulated: bool = False, echo=print) -> tuple[dict, list[dict], list[dict]]:
    """Load the split's dev drives (or `only`, each of which must be dev). Returns (split, drives, skipped).

    `allow_simulated=True` exists ONLY for tests (tests/unit/test_tune.py), which have no real drives; the CLI never
    sets it, so real tuning refuses SIMULATED drives."""
    try:
        split = load_split(split_path)
        ids = check_dev(split, only) if only else list(split["dev"])
    except SplitError as e:
        raise Refused(str(e)) from None
    if not ids:
        raise Refused(f"{split['path']}: the dev list is empty")
    drives, skipped = [], []
    for did in ids:
        d, lab_path = locate(did, drives_dir, raw_root)
        drive = json.loads((d / "drive.json").read_text())
        ok, why = is_real(drive)
        if not ok and not allow_simulated:
            raise Refused(f"refused {did}: {why} (tuning runs on real dev drives only)")
        if not lab_path.is_file():
            raise Refused(f"refused {did}: no labels.csv at {lab_path}")
        labels = [r for r in read_labels_csv(lab_path) if r.get("t_ms") is not None]
        if not labels:
            raise Refused(f"refused {did}: labels.csv has no row with t_ms (sync the drive first: make sync)")
        drives.append({"drive_id": did, "drive": drive, "chunks": _read_chunks(d), "labels": labels,
                       "simulated": not ok, "source": str(d)})
    return split, drives, skipped


# ---------------- scoring ----------------
def _f1(tp: int, fp: int, fn: int) -> float | None:
    den = 2 * tp + fp + fn
    return (2 * tp / den) if den else None


def run_grid(drives: list[dict], params: dict, rows: list[dict], echo=print) -> tuple[list[dict], list[dict], dict]:
    """Detect + match every drive for every row. Drops mount_moved / rate-too-low drives first (decided on the params
    in use, as neither depends on the grid's detection keys). Returns (scored rows, skipped, default-row detections)."""
    base = copy.deepcopy(params)
    base.setdefault("detector_version", "git:" + git_sha())
    keep, skipped = [], []
    for dv in drives:
        try:
            track, _imu, _dets = detect_drive(dv["drive"], dv["chunks"], base)
        except RateTooLowError as e:
            skipped.append({"drive_id": dv["drive_id"], "reason": str(e)})
            echo(f"skipped {dv['drive_id']}: {e}")
            continue
        if track["mount_moved"]:
            skipped.append({"drive_id": dv["drive_id"], "reason": "mount_moved"})
            echo(f"skipped {dv['drive_id']}: mount_moved (left out, as in make prove; SPEC §8.4)")
            continue
        keep.append(dv)
    if not keep:
        raise Refused("no usable dev drive left after the skips above")
    out, default_dets = [], {}
    for n, row in enumerate(rows):
        p = copy.deepcopy(base)
        for k, v in row["overrides"].items():
            set_path(p, k, v)
        per = []
        for dv in keep:
            _t, _i, dets = detect_drive(dv["drive"], dv["chunks"], p)
            m = match_pass(dets, dv["labels"], TOL_S)
            per.append({"drive_id": dv["drive_id"], "tp": m["tp"], "fp": m["fp"], "fn": m["fn"],
                        "on_other": m["on_other"], "n_breaker_labels": m["n_breaker_labels"], "_m": m})
            if row["is_default"]:
                default_dets[dv["drive_id"]] = (dets, m)
        s = summarise([x["_m"] for x in per])
        out.append({**row, "order": n, "tp": s["tp"], "fp": s["fp"], "fn": s["fn"],
                    "n_breaker_labels": s["n_breaker_labels"], "on_other": s["on_other"],
                    "precision": s["precision"], "recall": s["recall"], "f1": _f1(s["tp"], s["fp"], s["fn"]),
                    "per_drive": [{k: v for k, v in x.items() if k != "_m"} for x in per]})
    return out, skipped, {"drives": keep, "dets": default_dets}


def meets_precision(row: dict) -> bool:
    v = row["precision"]["value"]
    return v is not None and v >= PRECISION_TARGET


def sort_rows(rows: list[dict]) -> list[dict]:
    def key(r):
        f1 = r["f1"] if r["f1"] is not None else -1.0
        rec = r["recall"]["value"] if r["recall"]["value"] is not None else -1.0
        prec = r["precision"]["value"] if r["precision"]["value"] is not None else -1.0
        if meets_precision(r):
            return (0, -rec, -f1, -prec, r["order"])
        return (1, -f1, -prec, -rec, r["order"])
    return sorted(rows, key=key)


# ---------------- severity ----------------
def severity_pairs(default: dict, params: dict) -> tuple[list[dict], dict]:
    """(one entry per true-positive breaker match with q and rating, exclusion counts)."""
    out, excl = [], {"no_rating": 0, "outside_speed_range_or_no_jolt": 0}
    for dv in default["drives"]:
        dets, m = default["dets"][dv["drive_id"]]
        by_id = {d["det_id"]: d for d in dets}
        for row in m["rows"]:
            if row["outcome"] != "tp":
                continue
            d = by_id[row["det"]]
            lab = dv["labels"][row["label_idx"]]
            rating = str(lab.get("rating") or "").strip()
            one = {"t_ms": d["t_ms"], "drive_id": dv["drive_id"], "crossing_seq": 0, "detected": True,
                   "speed_mps": d.get("speed_mps"), "jolt_front": (d.get("features") or {}).get("jolt_front")}
            qs = qualifying([one], params)
            if not qs:
                excl["outside_speed_range_or_no_jolt"] += 1
                continue
            if rating not in ("1", "2", "3"):
                excl["no_rating"] += 1
                continue
            out.append({"drive_id": dv["drive_id"], "t_ms": d["t_ms"], "q": qs[0], "rating": int(rating),
                        "grade": grade_of(qs[0], params["severity"]),
                        "speed_kmh": round(float(d["speed_mps"]) * 3.6, 1)})
    return out, excl


def count_table(pairs: list[dict]) -> dict:
    t = {g: {r: 0 for r in (1, 2, 3)} for g in (1, 2, 3)}
    for p in pairs:
        t[p["grade"]][p["rating"]] += 1
    return t


def _grade(q: float, c2: float, c3: float) -> int:
    """The same strict rule as table.grade_of with J* x grade2_mult = c2 and J* x grade3_mult = c3."""
    return 1 if q < c2 else (2 if q < c3 else 3)


def suggest_cuts(qr: list[tuple[float, int]], current: tuple[float, float]) -> dict | None:
    """Exhaustive search for the cut points (c2, c3), c2 <= c3, that grade the most (q, rating) pairs equal to their
    rating. Candidates: the smallest q, midpoints between neighbouring observed q, and just above the largest (all
    rounded to 3 decimals). Ties: closest to the current cuts (sum of |differences|), then the smaller c2, then c3.
    Returns None with no pairs."""
    if not qr:
        return None
    qs = sorted({round(q, 6) for q, _ in qr})
    cand = [qs[0]] + [(a + b) / 2 for a, b in zip(qs, qs[1:])] + [qs[-1] + 0.001]
    cand = sorted({round(c, 3) for c in cand if c > 0})
    best = None
    for i, c2 in enumerate(cand):
        for c3 in cand[i:]:
            k = sum(1 for q, r in qr if _grade(q, c2, c3) == r)
            key = (-k, abs(c2 - current[0]) + abs(c3 - current[1]), c2, c3)
            if best is None or key < best[0]:
                best = (key, c2, c3, k)
    _key, c2, c3, k = best
    k_cur = sum(1 for q, r in qr if _grade(q, *current) == r)
    return {"c2_mps2": c2, "c3_mps2": c3, "agree": k, "n": len(qr), "current_agree": k_cur,
            "as_params": {"severity.J_star": c2, "severity.grade2_mult": 1.0,
                          "severity.grade3_mult": round(c3 / c2, 3)}}


def missed_report(default: dict) -> list[dict]:
    """For the default row: each missed breaker label, with any non-breaker detection within ±TOL_S (its class and
    flags), which speaks to the open hit-length / rumble / braking questions (LEARNINGS)."""
    out = []
    for dv in default["drives"]:
        dets, m = default["dets"][dv["drive_id"]]
        for j in m["missed_label_idx"]:
            lab = dv["labels"][j]
            near = []
            for d in dets:
                gap_ms = abs(d["t_ms"] - lab["t_ms"])
                if d["class"] == "breaker" or gap_ms > TOL_S * 1000:
                    continue
                f = d.get("features") or {}
                near.append({"class": d["class"], "flags": d.get("flags") or [], "gap_s": round(gap_ms / 1000, 2),
                             "hit_len_m": f.get("hit_len_m"), "hf_frac": f.get("hf_frac")})
            out.append({"drive_id": dv["drive_id"], "t_ms": lab["t_ms"], "catalog_id": lab.get("catalog_id") or "",
                        "rating": lab.get("rating") or "", "near_non_breaker": near})
    return out


# ---------------- printing ----------------
def _rate(r: dict) -> str:
    if r["value"] is None:
        return f"n/a (0/{r['n']})"
    lo, hi = r["wilson95"]
    return f"{r['value']:.3f} {r['k']}/{r['n']} [{lo:.2f}-{hi:.2f}]"


def _short(k: str) -> str:
    return k.split(".")[-1]


def print_report(rep: dict, echo=print) -> None:
    tag = rep["banner"]
    echo(f"== {tag} ==")
    echo(f"params {rep['params_hash']} ({rep['params_version']}) | git {rep['git_sha']} | split {rep['split']} "
         f"(written_at {rep['split_written_at']})")
    echo(f"dev drives: {', '.join(rep['drives']) or '-'}"
         + (f" | skipped: {', '.join(s['drive_id'] + ' (' + s['reason'] + ')' for s in rep['skipped'])}"
            if rep["skipped"] else ""))
    echo(f"match ±{TOL_S} s per pass, breaker-class detections only; on_other = matches to "
         f"{'/'.join(DONT_CARE)} (not false alarms). Precision/recall: value k/n [Wilson 95%].")
    echo(f"sort: precision ≥ {PRECISION_TARGET} (SPEC §13.5) first by recall, then the rest by F1; "
         "ties F1, precision, grid order. * = the params in use.")
    keys = rep["grid_keys"]
    head = ["", *(_short(k) for k in keys), "precision", "recall", "F1", "TP", "FP", "FN", "on_other"]
    lines = []
    for r in rep["rows"]:
        lines.append(["*" if r["is_default"] else "", *(f"{r['overrides'][k]:g}" for k in keys), _rate(r["precision"]),
                      _rate(r["recall"]), "n/a" if r["f1"] is None else f"{r['f1']:.3f}", str(r["tp"]), str(r["fp"]),
                      str(r["fn"]), str(r["on_other"])])
    w = [max(len(x[i]) for x in [head, *lines]) for i in range(len(head))]
    echo("  ".join(h.ljust(w[i]) for i, h in enumerate(head)))
    for ln in lines:
        echo("  ".join(c.ljust(w[i]) for i, c in enumerate(ln)))
    sv = rep["severity"]
    echo("")
    echo(f"-- severity, params in use ({tag}) --")
    echo(f"per matched breaker pass: q = jolt_front × ({sv['v_ref_kmh']:g} km/h ÷ v)^{sv['gamma']:g}, "
         f"v in {sv['hit_speed_kmh'][0]:g}-{sv['hit_speed_kmh'][1]:g} km/h (SPEC §11.7); "
         f"current cuts grade 2 at {sv['current_cuts'][0]:g}, grade 3 at {sv['current_cuts'][1]:g} m/s²")
    echo(f"excluded: {sv['excluded']['no_rating']} with no spoken rating, "
         f"{sv['excluded']['outside_speed_range_or_no_jolt']} outside the speed range or without a jolt")
    echo("grade \\ rating   1    2    3")
    for g in (1, 2, 3):
        row = sv["table"][str(g)]
        echo(f"grade {g}        {row['1']:>3}  {row['2']:>3}  {row['3']:>3}")
    s = sv["suggestion"]
    if s is None:
        echo("SUGGESTION: none (no matched breaker pass with a rating in the speed range)")
    else:
        echo(f"SUGGESTION (not applied, dev drives only): grade 2 from q ≥ {s['c2_mps2']:g}, "
             f"grade 3 from q ≥ {s['c3_mps2']:g} m/s² agrees with {s['agree']}/{s['n']} ratings "
             f"(current cuts: {s['current_agree']}/{s['n']}); "
             f"as params: {json.dumps(s['as_params'])}")
    if rep["missed"]:
        echo("")
        echo(f"-- missed breaker labels, params in use ({tag}) --")
        for m in rep["missed"]:
            near = "; ".join(f"{x['class']} {','.join(x['flags']) or '-'} gap {x['gap_s']} s hit_len "
                             f"{x['hit_len_m']} hf {x['hf_frac']}" for x in m["near_non_breaker"]) or "no detection"
            echo(f"  {m['drive_id']} t_ms={m['t_ms']} {m['catalog_id']} rating {m['rating'] or '-'}: {near}")
    echo("")
    echo("To use a row: copy the params file to tuned.json, set its values by hand, then "
         "`make freeze-params PARAMS=tuned.json VERSION=p2-frozen`. This tool never writes params.")
    echo(f"elapsed {rep['elapsed_s']:.1f} s | {tag}")


# ---------------- entry ----------------
def tune(split_path: Path, drives_dir: Path, params: dict, grid: dict | None = None, raw_root: Path | None = None,
         only: list[str] | None = None, allow_simulated: bool = False, echo=print) -> dict:
    """Run the whole thing and return the report dict (writes nothing). `allow_simulated` is for tests only."""
    t0 = time.monotonic()
    g = validate_grid(grid if grid is not None else DEFAULT_GRID, params)
    split, drives, _ = load_dev_drives(split_path, drives_dir, raw_root, only, allow_simulated, echo)
    rows, skipped, default = run_grid(drives, params, combos(g, params), echo)
    pairs, excl = severity_pairs(default, params)
    sv = params["severity"]
    cur = (sv["J_star"] * sv["grade2_mult"], sv["J_star"] * sv["grade3_mult"])
    tab = count_table(pairs)
    sim = any(d["simulated"] for d in default["drives"])
    return {
        "banner": f"{BANNER} | {SIM_BANNER}" if sim else BANNER, "simulated": sim,
        "params_hash": params.get("params_hash"), "params_version": params.get("params_version"),
        "git_sha": git_sha(), "split": str(split["path"]), "split_written_at": split.get("written_at"),
        "drives": [d["drive_id"] for d in default["drives"]], "skipped": skipped, "tol_s": TOL_S,
        "precision_target": PRECISION_TARGET, "recall_target": RECALL_TARGET, "grid_keys": list(g), "grid": g,
        "rows": sort_rows(rows),
        "severity": {"v_ref_kmh": sv["v_ref_kmh"], "gamma": sv["gamma"], "hit_speed_kmh": sv["hit_speed_kmh"],
                     "current_cuts": list(cur), "excluded": excl,
                     "table": {str(gr): {str(r): n for r, n in row.items()} for gr, row in tab.items()},
                     "pairs": pairs, "suggestion": suggest_cuts([(p["q"], p["rating"]) for p in pairs], cur)},
        "missed": missed_report(default), "elapsed_s": time.monotonic() - t0,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python tools/tune.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--split", default=str(SPLIT_PATH))
    ap.add_argument("--drives-dir", default=None, help="default: $SBA_PROVE_DRIVES_DIR or data/drives")
    ap.add_argument("--grid", default=None, help='JSON {"section.key": [values]} replacing the default grid')
    ap.add_argument("--params", default=None, help="params file (default: SBA_PARAMS, else default.json)")
    ap.add_argument("--drive", action="append", default=None, help="only this dev drive (repeatable)")
    ap.add_argument("--out", default=None, help="also write the JSON report here (default: nowhere)")
    a = ap.parse_args(argv)
    params = load_params(a.params) if a.params else load_params()
    if (PARAMS_DIR / "frozen.json").exists():
        print("NOTE: sba/params/frozen.json exists. A change after the freeze moves the drive that justified it into "
              "dev (SPEC §13.1).")
    try:
        grid = json.loads(Path(a.grid).read_text()) if a.grid else None
        if a.out and Path(a.out).resolve().is_relative_to(PARAMS_DIR.resolve()):
            raise Refused("--out may not point into sba/params (this tool never writes params)")
        rep = tune(Path(a.split), Path(a.drives_dir) if a.drives_dir else fixtures_dir(), params, grid,
                   raw_root=data_dir(), only=a.drive)
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    except (OSError, json.JSONDecodeError) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    print_report(rep)
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rep, indent=2) + "\n")
        print(f"wrote {out} ({rep['banner']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
