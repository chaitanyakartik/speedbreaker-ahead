"""`make publish-static [ENV=aws]` (STACK-LOCAL §9.3, AWS-MIGRATION §6): publish the proof's static outputs through the
ports, so local and AWS are filled the same way.

- copies `results/prove/replay/**` (Tier 1b, if present) to `pub/replay/**` through the Storage port (served at
  `/replay/...`), with content types by extension;
- writes `EVAL#latest` (read by `GET /v1/eval/latest`) from `results/prove/metrics.json` through the HazardStore port.
  REFUSES metrics that are not `provenance: real` or that mention SIMULATED anywhere: simulated numbers are never
  published as results.
- with `--target aws`: S3 + DynamoDB from .env.aws, then a CloudFront invalidation of `/replay/*` (if replay files
  were uploaded). Refuses unless AWS_PROFILE=winterhacks AWS_REGION=ap-south-1. `--target local` needs no AWS.
"""
from __future__ import annotations

import argparse
import json
import math
import mimetypes
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import aws_guard  # noqa: E402

REPLAY_DIR = aws_guard.REPO_ROOT / "results" / "prove" / "replay"
METRICS = aws_guard.REPO_ROOT / "results" / "prove" / "metrics.json"
KEY_OK = re.compile(r"^[A-Za-z0-9._\-/]+$")
MAX_ITEM_BYTES = 350_000  # DynamoDB's item limit is 400 KB; keep a margin
TYPES = {".json": "application/json", ".csv": "text/csv", ".mp4": "video/mp4", ".webm": "video/webm",
         ".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml", ".html": "text/html",
         ".js": "text/javascript", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".gz": "application/gzip",
         ".npz": "application/octet-stream", ".txt": "text/plain", ".md": "text/markdown"}


class Refused(Exception):
    pass


def content_type(name: str) -> str:
    ext = Path(name).suffix.lower()
    return TYPES.get(ext) or mimetypes.guess_type(name)[0] or "application/octet-stream"


def replay_files(replay_dir: Path) -> tuple[list[tuple[Path, str]], list[str]]:
    """[(file, storage key)] under replay_dir, and the files skipped (names the key rules refuse)."""
    if not replay_dir.is_dir():
        return [], []
    out, skipped = [], []
    for f in sorted(p for p in replay_dir.rglob("*") if p.is_file()):
        rel = f.relative_to(replay_dir).as_posix()
        if f.name.startswith(".") or not KEY_OK.match(rel):
            skipped.append(rel)
            continue
        out.append((f, f"pub/replay/{rel}"))
    return out, skipped


def _finite(v, path, notes):
    if isinstance(v, float) and not math.isfinite(v):
        notes.append(path)
        return None
    if isinstance(v, dict):
        return {k: _finite(x, f"{path}.{k}", notes) for k, x in v.items()}
    if isinstance(v, list):
        return [_finite(x, f"{path}[{i}]", notes) for i, x in enumerate(v)]
    return v


def eval_item(metrics_path: Path) -> tuple[dict, list[str]]:
    """The EVAL#latest item from metrics.json; refuses anything simulated. Non-finite numbers become null (listed)."""
    text = metrics_path.read_text()
    m = json.loads(text)
    if not isinstance(m, dict):
        raise Refused("metrics.json is not an object")
    if m.get("provenance") != "real":
        raise Refused(f"metrics provenance is {m.get('provenance')!r}, not 'real': refusing to publish")
    if "SIMULATED" in text or re.search(r'"simulated"\s*:\s*true', text):
        raise Refused("metrics mention SIMULATED data: refusing to publish simulated numbers")
    notes: list[str] = []
    m = _finite(m, "metrics", notes)
    item = {**{k: v for k, v in m.items() if k not in ("pk", "sk")}, "pk": "EVAL#latest", "sk": "META",
            "published_at": int(time.time() * 1000)}
    size = len(json.dumps(item))
    if size > MAX_ITEM_BYTES:
        raise Refused(f"metrics.json is {size} bytes as an item; DynamoDB allows 400 KB. Trim per_drive rows.")
    return item, notes


def invalidate_replay(cf, domain: str) -> str:
    """CloudFront invalidation of /replay/* on the distribution serving `domain`; returns the invalidation id."""
    dist_id = None
    for page in cf.get_paginator("list_distributions").paginate():
        for d in (page.get("DistributionList") or {}).get("Items") or []:
            if d.get("DomainName") == domain:
                dist_id = d["Id"]
    if not dist_id:
        raise Refused(f"no CloudFront distribution serves {domain}")
    r = cf.create_invalidation(DistributionId=dist_id, InvalidationBatch={
        "Paths": {"Quantity": 1, "Items": ["/replay/*"]}, "CallerReference": f"sba-replay-{int(time.time())}"})
    return r["Invalidation"]["Id"]


def main(argv=None, ports=None, cloudfront=None) -> int:
    ap = argparse.ArgumentParser(description="publish replay bundles and EVAL#latest through the ports")
    ap.add_argument("--target", choices=("local", "aws"), default="local")
    ap.add_argument("--replay-dir", default=str(REPLAY_DIR))
    ap.add_argument("--metrics", default=str(METRICS))
    ap.add_argument("--no-invalidate", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if a.target == "aws":
        aws_guard.require_profile("publish_static --target aws")
        aws_guard.load_env_aws()
    files, skipped = replay_files(Path(a.replay_dir))
    for rel in skipped:
        print(f"skipped {rel} (not a valid storage key)")
    mpath = Path(a.metrics)
    try:
        item, notes = eval_item(mpath) if mpath.exists() else (None, [])
    except Refused as e:
        print(f"refusing: {e}", file=sys.stderr)
        return 2
    if not files and item is None:
        print(f"nothing to publish: no {a.replay_dir} and no {a.metrics} (run `make prove` on labelled real drives)")
        return 0
    if a.dry_run:
        for f, key in files:
            print(f"would put {key} ({content_type(f.name)}, {f.stat().st_size} bytes)")
        if item is not None:
            print(f"would write EVAL#latest/META from {mpath} ({len(json.dumps(item))} bytes)")
        if a.target == "aws" and files and not a.no_invalidate:
            print("would invalidate /replay/* on CloudFront")
        return 0
    if ports is None:
        if a.target == "aws":
            ports = aws_guard.aws_ports()
        else:
            from sba.config import make_ports

            ports = make_ports()
    for f, key in files:
        ports.storage.put_bytes(key, f.read_bytes(), content_type(f.name))
    if files:
        print(f"published {len(files)} replay file(s) to pub/replay/")
    if item is not None:
        ports.store.put(item)
        for n in notes:
            print(f"note: {n} was not a finite number; published as null")
        print(f"wrote EVAL#latest from {mpath}")
    if a.target == "aws" and files and not a.no_invalidate:
        domain = aws_guard.need("SBA_CLOUDFRONT_DOMAIN")["SBA_CLOUDFRONT_DOMAIN"]
        cf = cloudfront or aws_guard.boto3_session().client("cloudfront")
        try:
            print(f"invalidation {invalidate_replay(cf, domain)} of /replay/* created")
        except Refused as e:
            print(f"refusing: {e}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
