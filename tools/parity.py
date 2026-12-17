"""`make parity` (AWS-MIGRATION §6, STACK-LOCAL §12): diff hazards and passes from two HazardStores.

Hazards (`CELL#…/HZ#…`) and passes (`HZ#…/PASS#…`) must be equal within 1e-6 (absolute, per number); only `version`
(and processing timestamps, of which Tier 1 hazards and passes carry none) may differ. Prints EQUAL or DIFF (exit 0/1).

Modes:
- `stores` (default): diff side A against side B as they are. Comparison (2): `make rebuild` on the laptop over SQLite,
  `make rebuild` with SBA_STORAGE=s3 SBA_STORE=dynamodb, then `parity --a sqlite --b dynamodb`.
- `incremental`: comparison (1). Replays, in a fresh temporary local store, the drives that are `done` in side B
  (DynamoDB, after the Step Functions runs), one at a time in `started_at` order through the same in-process pipeline,
  reading the same raw chunks (from S3 by default), then diffs that against side B.

Side specs: `sqlite` ($SBA_SQLITE_PATH), `sqlite:<path>`, `dynamodb` ($SBA_TABLE from .env.aws), `dynamodb:<table>`.
Anything touching DynamoDB or S3 refuses unless AWS_PROFILE=winterhacks AWS_REGION=ap-south-1 (CLAUDE.md).
"""
from __future__ import annotations

import argparse
import math
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import aws_guard  # noqa: E402

TOL = 1e-6
IGNORED_FIELDS = frozenset({"version", "updated_at", "processed_at"})
SERVER_FIELDS = ("status", "run_id", "summary", "quality", "error", "version")


# ---------------- comparison (pure) ----------------
def snapshot(store) -> dict:
    """{"hazards": {(pk, sk): item}, "passes": {(pk, sk): item}} without ignored fields."""
    def clean(it):
        return {k: v for k, v in it.items() if k not in IGNORED_FIELDS}

    hz = {(i["pk"], i["sk"]): clean(i) for i in store.scan_prefix("CELL#") if i["sk"].startswith("HZ#")}
    ps = {(i["pk"], i["sk"]): clean(i) for i in store.scan_prefix("HZ#") if i["sk"].startswith("PASS#")}
    return {"hazards": hz, "passes": ps}


def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def diff_values(a, b, path: str, tol: float, out: list[str]) -> None:
    if _num(a) and _num(b):
        if not (math.isfinite(a) and math.isfinite(b)) or abs(a - b) > tol:
            out.append(f"{path}: {a!r} != {b!r}")
        return
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k in IGNORED_FIELDS:
                continue
            if k not in a or k not in b:
                out.append(f"{path}.{k}: only in {'B' if k not in a else 'A'}")
                continue
            diff_values(a[k], b[k], f"{path}.{k}", tol, out)
        return
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append(f"{path}: length {len(a)} != {len(b)}")
            return
        for i, (x, y) in enumerate(zip(a, b)):
            diff_values(x, y, f"{path}[{i}]", tol, out)
        return
    if type(a) is not type(b) or a != b:
        out.append(f"{path}: {a!r} != {b!r}")


def compare(store_a, store_b, tol: float = TOL) -> dict:
    sa, sb = snapshot(store_a), snapshot(store_b)
    diffs: list[str] = []
    for kind in ("hazards", "passes"):
        a, b = sa[kind], sb[kind]
        for key in sorted(set(a) | set(b)):
            name = f"{kind} {key[0]}/{key[1]}"
            if key not in a or key not in b:
                diffs.append(f"{name}: only in {'B' if key not in a else 'A'}")
                continue
            diff_values(a[key], b[key], name, tol, diffs)
    return {"equal": not diffs, "tol": tol, "hazards": (len(sa["hazards"]), len(sb["hazards"])),
            "passes": (len(sa["passes"]), len(sb["passes"])), "diffs": diffs}


def format_report(r: dict, label_a: str, label_b: str, limit: int = 50) -> str:
    lines = [f"parity: A = {label_a}", f"        B = {label_b}",
             f"hazards A {r['hazards'][0]}  B {r['hazards'][1]}   passes A {r['passes'][0]}  B {r['passes'][1]}   "
             f"tolerance {r['tol']:g} (ignored: {', '.join(sorted(IGNORED_FIELDS))})"]
    if r["equal"]:
        lines.append("EQUAL")
    else:
        lines.append(f"DIFF ({len(r['diffs'])} difference(s))")
        lines += ["  " + d for d in r["diffs"][:limit]]
        if len(r["diffs"]) > limit:
            lines.append(f"  ... {len(r['diffs']) - limit} more")
    return "\n".join(lines)


# ---------------- comparison (1): incremental replay ----------------
def replay_incremental(aws_store, raw_storage, workdir: Path, upto: str | None = None) -> tuple[object, list[str]]:
    """A fresh local store with the drives that are `done` in `aws_store`, processed one at a time in started_at
    order by the in-process pipeline over the raw files in `raw_storage`. Returns (local ports, drive ids)."""
    from sba.adapters.local.inproc_workflow import run_pipeline
    from sba.pipeline.rebuild import done_drives

    ports = aws_guard.local_ports(workdir, workdir / "parity.db")
    drives = done_drives(aws_store, upto)
    ids = []
    for d in drives:
        did = d["drive_id"]
        keys = raw_storage.list(f"raw/{did}/")
        if not keys:
            raise SystemExit(f"parity: no raw files for drive {did}")
        for k in keys:
            ports.storage.put_bytes(k, raw_storage.get_bytes(k), "application/octet-stream")
        rec = {k: v for k, v in d.items() if k not in SERVER_FIELDS}
        ports.store.put({**rec, "status": "uploaded"})
        run = run_pipeline(ports, did, f"{did}-parity")
        if run["status"] != "SUCCEEDED":
            raise SystemExit(f"parity: local replay of {did} failed: {run.get('error')}")
        ids.append(did)
    return ports, ids


# ---------------- CLI ----------------
def open_store(spec: str):
    kind, _, arg = spec.partition(":")
    if kind == "sqlite":
        from sba.adapters.local.sqlite_store import SqliteStore
        from sba.config import REPO_ROOT, data_dir, env

        p = Path(arg or env("SBA_SQLITE_PATH", str(data_dir() / "sba.db")))
        if not p.is_absolute():
            p = REPO_ROOT / p
        if not p.exists():
            raise SystemExit(f"parity: no SQLite store at {p}")
        return SqliteStore(p), f"sqlite:{p}"
    if kind == "dynamodb":
        from sba.adapters.aws.dynamo_store import DynamoStore

        table = arg or aws_guard.need("SBA_TABLE")["SBA_TABLE"]
        return DynamoStore(table, region=aws_guard.REGION), f"dynamodb:{table}"
    raise SystemExit(f"parity: bad store spec {spec!r} (sqlite[:path] | dynamodb[:table])")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--mode", choices=("stores", "incremental"), default="stores")
    ap.add_argument("--a", default="sqlite", help="side A (stores mode)")
    ap.add_argument("--b", default="dynamodb", help="side B: the store under test")
    ap.add_argument("--raw-from", choices=("s3", "local"), default="s3", help="incremental: where the chunks come from")
    ap.add_argument("--upto", help="incremental: only the done drives up to this drive id")
    ap.add_argument("--tol", type=float, default=TOL)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    touches_aws = a.mode == "incremental" or "dynamodb" in (a.a.split(":")[0], a.b.split(":")[0])
    if touches_aws:
        aws_guard.require_profile("parity")
        aws_guard.load_env_aws()
    if a.dry_run:
        if a.mode == "incremental":
            print(f"would: list done drives in {a.b}; copy their raw/ files from {a.raw_from}; process each in "
                  f"started_at order into a fresh local store; diff hazards and passes (tol {a.tol:g})")
        else:
            print(f"would: read hazards and passes from {a.a} and {a.b}; diff (tol {a.tol:g})")
        return 0
    store_b, label_b = open_store(a.b)
    if a.mode == "incremental":
        if a.raw_from == "s3":
            raw = aws_guard.aws_ports().storage
        else:
            raw = aws_guard.local_ports().storage
        with tempfile.TemporaryDirectory(prefix="sba-parity-") as tmp:
            ports, ids = replay_incremental(store_b, raw, Path(tmp), a.upto)
            r = compare(ports.store, store_b, a.tol)
            print(format_report(r, f"local in-process replay of {len(ids)} drive(s) in started_at order", label_b))
            ports.store.close()
    else:
        store_a, label_a = open_store(a.a)
        r = compare(store_a, store_b, a.tol)
        print(format_report(r, label_a, label_b))
    return 0 if r["equal"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
