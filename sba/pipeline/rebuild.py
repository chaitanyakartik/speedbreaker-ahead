"""Deterministic rebuild (STACK-LOCAL §3.3, SPEC §10.4): clear hazards and passes; cluster all detections from all
`done` drives in `started_at` order; score every drive against the final hazard set (this backfills clean passes);
then severity, trust and publish. Every item is computed in memory and written once, so the result does not depend on
the order the drives were processed in."""
from __future__ import annotations

import math

from sba.core.geo.cluster import cluster_detections
from sba.core.model import region_key
from sba.core.trust.fold import finalize
from sba.core.trust.passes import drive_passes
from sba.pipeline import steps as S

BBOX_MARGIN_M = 50.0  # a pre-filter only: a hazard farther than this from a track's bounding box cannot be passed


def done_drives(store, upto: str | None = None) -> list[dict]:
    drives = [d for d in store.scan_prefix("DRIVE#") if d.get("sk") == "META" and d.get("status") == "done"]
    drives.sort(key=lambda d: (d.get("started_at") or 0, d["drive_id"]))
    if upto:
        ids = [d["drive_id"] for d in drives]
        if upto not in ids:
            raise ValueError(f"--upto {upto}: not a done drive")
        drives = drives[: ids.index(upto) + 1]
    return drives


def clear_merge_state(store) -> int:
    n = 0
    for prefix in ("CELL#", "HZ#", "REGION#"):
        for it in store.scan_prefix(prefix):
            store.delete(it["pk"], it["sk"])
            n += 1
    return n


def _bbox(track: dict):
    fx = track.get("fixes") or []
    if not fx:
        return None
    lats = [f[1] for f in fx]
    lons = [f[2] for f in fx]
    dlat = BBOX_MARGIN_M / 111_195.0
    dlon = dlat / max(math.cos(math.radians(sum(lats) / len(lats))), 1e-6)
    return min(lats) - dlat, max(lats) + dlat, min(lons) - dlon, max(lons) + dlon


def rebuild(ports, upto: str | None = None, now_ms: int | None = None, redetect: str = "stale") -> dict:
    """redetect: "stale" (default: re-run detect where the saved detections were made with other params), "always",
    or "never"."""
    P = ports.params
    store = ports.store
    region = P["pack"]["region"]
    drives = done_drives(store, upto)
    not_done = sorted((d["drive_id"], d.get("status")) for d in store.scan_prefix("DRIVE#")
                      if d.get("sk") == "META" and d.get("status") != "done")
    if not drives and not_done:
        # Never overwrite the pack with an empty one because drives were only imported (third overnight review).
        raise ValueError("no processed drives to rebuild from; run `make process DRIVE=<id>` first for: "
                         + ", ".join(f"{i} ({st})" for i, st in not_done))
    loaded, redetected = [], []
    for d in drives:
        drive = S.load_drive(ports, d["drive_id"])
        track, imu50, dets = S.load_derived(ports.storage, d["drive_id"])
        # Detections saved by an earlier `make process` carry the params hash they were made with. After
        # `make freeze-params` (or any params change) they are stale: re-run detect so the map matches the params the
        # pack names (third overnight review: a rebuild with new params kept the old hazards).
        if redetect == "always" or (redetect == "stale" and track.get("params_hash") != P.get("params_hash")):
            S.detect({"drive_id": d["drive_id"]}, ports)
            track, imu50, dets = S.load_derived(ports.storage, d["drive_id"])
            redetected.append(d["drive_id"])
        loaded.append((drive, track, imu50, dets))
    hazards: dict[str, dict] = {}
    for drive, track, imu50, dets in loaded:
        cluster_detections(dets, hazards, P)
    passes: dict[str, list[dict]] = {hid: [] for hid in hazards}
    for drive, track, imu50, dets in loaded:
        bb = _bbox(track)
        if bb is None:
            continue
        by_id = {x["det_id"]: x for x in dets}
        for hid in sorted(hazards):
            hz = hazards[hid]
            if not (bb[0] <= hz["lat"] <= bb[1] and bb[2] <= hz["lon"] <= bb[3]):
                continue
            passes[hid].extend(drive_passes(hz, drive, track, imu50, by_id, P))
    cleared = clear_merge_state(store)
    n_pass = 0
    for hid in sorted(hazards):
        hz2, ps = finalize(hazards[hid], passes[hid], P)
        store.put(S.hazard_item(hz2, 1))
        pk, sk = region_key(region, hz2["gh6"])
        store.put({"pk": pk, "sk": sk})
        for p in ps:
            store.put(S.pass_item(p))
            n_pass += 1
    pub = S.publish_pack(ports, now_ms)
    return {"drives": [d["drive_id"] for d in drives], "hazards": len(hazards), "passes": n_pass,
            "cleared_items": cleared, "pack_key": pub["pack_key"], "pack_version": pub["pack_version"],
            "redetected": redetected, "not_done": not_done}
