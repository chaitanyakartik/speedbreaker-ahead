"""`python -m sba.pipeline.cli process <drive_id>` and `rebuild [--upto ID]` (make process / make rebuild)."""
from __future__ import annotations

import argparse
import sys

from sba.config import data_dir, make_ports


def _pack_path(key: str) -> str:
    return str(data_dir() / "public" / key[len("pub/"):]) if key and key.startswith("pub/") else str(key)


def cmd_process(ports, drive_id: str) -> int:
    from sba.adapters.local.inproc_workflow import run_pipeline
    from sba.core.model import drive_key

    if ports.store.get(*drive_key(drive_id)) is None and not ports.storage.exists(f"raw/{drive_id}/drive.json"):
        print(f"unknown drive {drive_id}: import it first (make import-drive ZIP=...)", file=sys.stderr)
        return 1
    run = run_pipeline(ports, drive_id, f"{drive_id}-cli")
    ev = run["event"]
    sm = ev.get("summaries", {})
    det = sm.get("detect") or {}
    mg = sm.get("merge") or {}
    print(f"drive {drive_id}: {run['status']}")
    if run["status"] != "SUCCEEDED":
        print(f"  error: {run.get('error')}")
        return 1
    print(f"  detections: {det.get('detections')} (motion rate {det.get('imu_rate_hz_measured')} Hz, "
          f"level {det.get('level')})")
    print(f"  hits: {mg.get('hits')}  cleans: {mg.get('cleans')}  new hazards: {mg.get('new_hazards')}  "
          f"hazards touched: {mg.get('touched')}  passes: {mg.get('passes')}")
    try:  # the detector's warnings (clock steps, mount moved, level 0 reasons): the owner must see them
        import json
        tr = json.loads(ports.storage.get_bytes(f"derived/{drive_id}/track.json"))
        for w in tr.get("warnings") or []:
            print(f"  WARNING: {w}")
        if tr.get("mount_moved"):
            print("  WARNING: mount_moved: this drive is left out of every reported number (SPEC §8.4)")
    except Exception:  # noqa: BLE001 - a missing track never hides the run result
        pass
    if mg.get("no_pass_reason"):
        print(f"  NOTE: {mg['no_pass_reason']}")
    print(f"  pack: {_pack_path(ev.get('pack_key'))} ({(sm.get('publish') or {}).get('hazards')} hazards, "
          f"{(sm.get('publish') or {}).get('provenance')})")
    print("  (re-processed after changing the detector or params? run `make rebuild`: it is the canonical state)")
    return 0


def cmd_rebuild(ports, upto: str | None) -> int:
    from sba.pipeline.rebuild import rebuild

    try:
        r = rebuild(ports, upto=upto)
    except ValueError as e:
        print(f"rebuild refused: {e}", file=sys.stderr)
        return 1
    print(f"rebuild over {len(r['drives'])} done drives{' up to ' + upto if upto else ''}:")
    if r.get("redetected"):
        print(f"  re-detected with the current params ({ports.params.get('params_hash')}): {len(r['redetected'])} drive(s)")
    for i, st in r.get("not_done") or []:
        print(f"  NOT included (status {st}): {i}  -> make process DRIVE={i}")
    print(f"  hazards: {r['hazards']}  passes: {r['passes']}")
    print(f"  pack: {_pack_path(r['pack_key'])} (version {r['pack_version']})")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sba.pipeline.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("process", help="run detect -> merge -> publish -> finish for one imported drive")
    p.add_argument("drive_id")
    r = sub.add_parser("rebuild", help="deterministic rebuild of hazards, passes and the pack")
    r.add_argument("--upto", default=None)
    a = ap.parse_args(argv)
    ports = make_ports()
    if a.cmd == "process":
        return cmd_process(ports, a.drive_id)
    return cmd_rebuild(ports, a.upto)


if __name__ == "__main__":
    sys.exit(main())
