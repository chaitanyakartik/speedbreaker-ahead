"""Pipeline step handlers (STACK-LOCAL §3.3). Each is `handler(event: dict, ports) -> dict` and passes storage keys,
never sample arrays. The runner merges each step's output into the event for the next step."""
from __future__ import annotations

import gzip
import io
import json
import math
import time

import numpy as np

from sba.core.geo.cluster import cluster_detections, eligible
from sba.core.geo.geohash import cells_around
from sba.core.model import drive_key, hazard_key, pass_key, region_key, strip_keys
from sba.core.pack import build_pack
from sba.core.trust.fold import finalize
from sba.core.trust.passes import drive_passes, quality_ok

# Tests (and the integrator, until sba.core.detect.run exists) may set this to a callable with the same signature as
# sba.core.detect.run.detect_drive(drive, chunks, params) -> (track, imu50, detections).
DETECTOR_OVERRIDE = None
LOOKUP_RADIUS_M = 20.0  # SPEC §9.4: the gh6 cells a point +-20 m touches


class MissingChunks(Exception):
    def __init__(self, missing: list[int]):
        super().__init__(f"missing chunks: {missing}")
        self.missing = missing


def now_ms() -> int:
    return int(time.time() * 1000)


def _detector():
    if DETECTOR_OVERRIDE is not None:
        return DETECTOR_OVERRIDE
    from sba.core.detect.run import detect_drive  # built by the detector work package

    return detect_drive


# ---------- storage helpers ----------
def raw_prefix(drive_id: str) -> str:
    return f"raw/{drive_id}/"


def chunk_key(drive_id: str, seq: int) -> str:
    return f"raw/{drive_id}/chunk-{int(seq):05d}.json.gz"


def derived_key(drive_id: str, name: str) -> str:
    return f"derived/{drive_id}/{name}"


def read_json(storage, key: str):
    return json.loads(storage.get_bytes(key))


def jsonable(obj):
    """Plain JSON types from numpy scalars/arrays; non-finite floats become None."""
    if isinstance(obj, dict):
        return {str(k): jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [jsonable(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return jsonable(obj.tolist())
    if isinstance(obj, np.generic):
        obj = obj.item()
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    return obj


def write_json(storage, key: str, obj) -> None:
    storage.put_bytes(key, json.dumps(jsonable(obj), separators=(",", ":"), allow_nan=False).encode(),
                      "application/json")


def missing_chunks(storage, drive_id: str, n_chunks: int) -> list[int]:
    have = set(storage.list(f"raw/{drive_id}/chunk-"))
    return [i for i in range(int(n_chunks)) if chunk_key(drive_id, i) not in have]


def load_drive(ports, drive_id: str) -> dict:
    """raw drive.json, overlaid with the store's Drive item (status, n_chunks, ended_at from `complete`)."""
    d = {}
    if ports.storage.exists(f"raw/{drive_id}/drive.json"):
        d = read_json(ports.storage, f"raw/{drive_id}/drive.json")
    item = ports.store.get(*drive_key(drive_id)) or {}
    out = {**d, **{k: v for k, v in strip_keys(item).items() if v is not None}}
    out["drive_id"] = drive_id
    return out


def set_drive(ports, drive_id: str, **fields) -> dict:
    return ports.store.update(*drive_key(drive_id), set_=fields)


def load_derived(storage, drive_id: str) -> tuple[dict, dict | None, list[dict]]:
    track = read_json(storage, derived_key(drive_id, "track.json"))
    dets = read_json(storage, derived_key(drive_id, "detections.json"))
    imu50 = None
    k = derived_key(drive_id, "imu50.npz")
    if storage.exists(k):
        with np.load(io.BytesIO(storage.get_bytes(k)), allow_pickle=False) as z:
            imu50 = {name: z[name] for name in z.files}
    return track, imu50, dets


# ---------- hazard / pass item helpers ----------
def hazard_item(hz: dict, version: int) -> dict:
    pk, sk = hazard_key(hz["hazard_id"])
    return {"pk": pk, "sk": sk, **hz, "version": version}


def pass_item(p: dict) -> dict:
    pk, sk = pass_key(p["hazard_id"], p["drive_id"], p["crossing_seq"])
    return {"pk": pk, "sk": sk, **p}


def hazards_in_cells(store, cells) -> dict[str, dict]:
    out = {}
    for c in sorted(set(cells)):
        for it in store.query(f"CELL#{c}", "HZ#"):
            out[it["hazard_id"]] = it
    return out


def all_hazards(store, region: str) -> list[dict]:
    cells = [it["sk"].split("#", 1)[1] for it in store.query(f"REGION#{region}", "CELL#")]
    return list(hazards_in_cells(store, cells).values())


def track_cells(track: dict, dets: list[dict]) -> set[str]:
    cells: set[str] = set()
    for fx in track.get("fixes") or []:
        cells.update(cells_around(fx[1], fx[2], LOOKUP_RADIUS_M))
    for d in dets:
        if eligible(d):
            cells.update(cells_around(d["lat"], d["lon"], LOOKUP_RADIUS_M))
    return cells


def _strip_version(it: dict) -> dict:
    return {k: v for k, v in strip_keys(it).items() if k != "version"}


# ---------- merge (match -> severity -> trust), per drive ----------
def merge_drive(ports, drive: dict, track: dict, imu50: dict | None, dets: list[dict]) -> dict:
    P = ports.params
    store = ports.store
    region = P["pack"]["region"]
    drive_id = drive["drive_id"]
    loaded = hazards_in_cells(store, track_cells(track, dets))
    versions = {hid: int(it.get("version") or 0) for hid, it in loaded.items()}
    orig = {hid: _strip_version(it) for hid, it in loaded.items()}
    hazards = {hid: _strip_version(it) for hid, it in loaded.items()}
    created, joined = cluster_detections(dets, hazards, P)
    dets_by_id = {d["det_id"]: d for d in dets}

    touched: set[str] = set(created) | set(joined)
    new_by_hz: dict[str, list[dict]] = {}
    old_by_hz: dict[str, list[dict]] = {}
    for hid in sorted(hazards):
        old = [] if hid in created else store.query(f"HZ#{hid}", f"PASS#{drive_id}#")
        if old:
            # Re-processing: this drive's passes over this hazard are already recorded (deterministic keys). They
            # are kept as they are, so re-uploading a drive changes nothing even though the hazard's median moved.
            # The rebuild recomputes every pass against the final hazard set.
            new = [{k: v for k, v in strip_keys(p).items()} for p in old]
        else:
            new = drive_passes(hazards[hid], drive, track, imu50, dets_by_id, P)
        if new or old:
            touched.add(hid)
        new_by_hz[hid], old_by_hz[hid] = new, old

    hits = cleans = n_pass = 0
    for hid in sorted(touched):
        others = [] if hid in created else [strip_keys(p) for p in store.query(f"HZ#{hid}", "PASS#")
                                            if p["drive_id"] != drive_id]
        hz2, passes2 = finalize(hazards[hid], others + new_by_hz[hid], P)
        others_by_key = {(o["drive_id"], int(o["crossing_seq"])): o for o in others}
        # passes
        keep = set()
        old_items = {(p["pk"], p["sk"]): p for p in old_by_hz[hid]}
        for p in passes2:
            it = pass_item(p)
            keep.add((it["pk"], it["sk"]))
            if p["drive_id"] == drive_id:
                n_pass += 1
                hits += p["outcome"] == "hit"
                cleans += p["outcome"] == "clean"
                if old_items.get((it["pk"], it["sk"])) != it:
                    store.put(it)
            elif p != others_by_key.get((p["drive_id"], int(p["crossing_seq"]))):
                store.put(it)  # another drive's pass whose fold result (outcome/s_before/s_after) moved
        for k in old_items:
            if k not in keep:
                store.delete(*k)
        # hazard
        if hid in created:
            store.put(hazard_item(hz2, 1), if_absent=True)
            store.put({"pk": region_key(region, hz2["gh6"])[0], "sk": region_key(region, hz2["gh6"])[1]})
        elif hz2 != orig[hid]:
            pk, sk = hazard_key(hid)
            store.update(pk, sk, set_=hz2, expected_version=versions[hid])
    no_pass_reason = None
    if not quality_ok(track):
        no_pass_reason = (f"no passes recorded: detector level {track.get('level')}, orient_ok "
                          f"{track.get('orient_ok')} (SPEC §10.1 needs orient_ok and level >= 1)")
    return {"touched": sorted(touched),
            "summary": {"detections": len(dets), "eligible": sum(1 for d in dets if eligible(d)),
                        "passes": n_pass, "hits": hits, "cleans": cleans, "new_hazards": len(created),
                        "joined": len(joined), "touched": len(touched), "no_pass_reason": no_pass_reason}}


def publish_pack(ports, now: int | None = None) -> dict:
    P = ports.params
    region = P["pack"]["region"]
    pack = build_pack(all_hazards(ports.store, region), P, now if now is not None else now_ms())
    body = json.dumps(pack, separators=(",", ":"), allow_nan=False).encode()
    vkey = f"pub/packs/{region}/pack-{pack['version'].replace(':', '')}.json"
    latest = f"pub/packs/{region}/latest.json"
    ports.storage.put_bytes(vkey, body, "application/json")
    ports.storage.put_bytes(latest, body, "application/json")
    return {"pack_key": latest, "pack_version_key": vkey, "pack_version": pack["version"],
            "summary": {"hazards": len(pack["hazards"]), "provenance": pack["provenance"],
                        "version": pack["version"]}}


# ---------- the steps ----------
def detect(event: dict, ports) -> dict:
    drive_id = event["drive_id"]
    st = ports.storage
    drive = load_drive(ports, drive_id)
    n = int(event.get("n_chunks") or drive.get("n_chunks") or 0)
    if n <= 0:
        raise ValueError(f"drive {drive_id}: n_chunks unknown")
    miss = missing_chunks(st, drive_id, n)
    if miss:
        raise MissingChunks(miss)
    chunks = [json.loads(gzip.decompress(st.get_bytes(chunk_key(drive_id, i)))) for i in range(n)]
    track, imu50, dets = _detector()(drive, chunks, ports.params)
    track, dets = jsonable(track), jsonable(dets)
    write_json(st, derived_key(drive_id, "track.json"), track)
    write_json(st, derived_key(drive_id, "detections.json"), dets)
    buf = io.BytesIO()
    cols = {}
    for k, v in (imu50 or {}).items():
        a = np.asarray(v)
        if a.dtype == object:  # never pickle: None -> NaN
            a = np.array([np.nan if x is None else x for x in a.tolist()], dtype=float)
        cols[k] = a
    np.savez_compressed(buf, **cols)
    st.put_bytes(derived_key(drive_id, "imu50.npz"), buf.getvalue(), "application/octet-stream")
    return {"derived_prefix": f"derived/{drive_id}/",
            "summary": {"detections": len(dets), "rate_hz": track.get("rate_hz"), "level": track.get("level"),
                        "imu_rate_hz_measured": track.get("imu_rate_hz_measured"),
                        "fixes": len(track.get("fixes") or [])}}


def merge(event: dict, ports) -> dict:
    drive_id = event["drive_id"]
    drive = load_drive(ports, drive_id)
    track, imu50, dets = load_derived(ports.storage, drive_id)
    out = merge_drive(ports, drive, track, imu50, dets)
    fixes = track.get("fixes") or []
    accs = sorted(f[3] for f in fixes if f[3] is not None)
    summary = dict(out["summary"])
    if fixes:
        summary["duration_s"] = round((fixes[-1][0] - fixes[0][0]) / 1000.0, 1)
    quality = {"rate_hz": track.get("imu_rate_hz_measured") or track.get("rate_hz"), "level": track.get("level"),
               "gps_acc_p50": accs[len(accs) // 2] if accs else None, "orient_ok": track.get("orient_ok")}
    from sba.core.drives import listing_of  # km + per-class counts for GET /v1/drives (CONTRACTS §14)

    set_drive(ports, drive_id, summary=summary, quality=quality, listing=listing_of(track, dets))
    return {"touched": out["touched"], "summary": out["summary"]}


def publish(event: dict, ports) -> dict:
    return publish_pack(ports, event.get("now_ms"))


def finish(event: dict, ports) -> dict:
    set_drive(ports, event["drive_id"], status="done", run_id=event.get("run_id"), error=None)
    return {"summary": {"status": "done"}}


def mark_failed(event: dict, ports) -> dict:
    err = event.get("error")
    if isinstance(err, dict):  # Step Functions Catch: {"Error": ..., "Cause": ...}
        err = f"{err.get('Error')}: {err.get('Cause')}"
    set_drive(ports, event["drive_id"], status="failed", run_id=event.get("run_id"), error=err)
    return {"summary": {"status": "failed", "error": err}}


HANDLERS = {"detect": detect, "merge": merge, "publish": publish, "finish": finish, "mark_failed": mark_failed}
