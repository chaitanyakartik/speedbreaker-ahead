"""Tier 1 clustering of detections into hazards (SPEC §9.3, §9.4; CONTRACTS §4). Pure.

A hazard here is a plain dict (the store item without pk/sk). `members` holds the positions used for the median.
"""
from __future__ import annotations

import hashlib
import statistics

from sba.core.geo.direction import circ_diff_deg, circ_mean_deg, dist_m
from sba.core.geo.geohash import gh6
from sba.core.ulid import ulid_from

HAZARD_CLASSES = ("breaker", "bump_unknown", "bump")  # CONTRACTS §3: only these become hazards
CLASS_PRIORITY = {"breaker": 0, "bump_unknown": 1, "bump": 2, "pothole": 3}  # tie-break for the majority vote
INCOMPATIBLE = {frozenset(("breaker", "pothole"))}


def eligible(det: dict) -> bool:
    return (det.get("class") in HAZARD_CLASSES and bool(det.get("gps_ok"))
            and det.get("lat") is not None and det.get("lon") is not None and det.get("heading_deg") is not None)


def compatible(a: str, b: str) -> bool:
    """breaker never with pothole; bump_unknown (and level-0 bump) with either."""
    return frozenset((a, b)) not in INCOMPATIBLE


def hazard_id_for(det: dict) -> str:
    """CONTRACTS §4: hz_<gh6>_<ulid(t_ms of the creating detection, sha256(det_id)[:10])>."""
    rnd = hashlib.sha256(det["det_id"].encode()).digest()[:10]
    return f"hz_{gh6(det['lat'], det['lon'])}_{ulid_from(int(det['t_ms']), rnd)}"


def member_of(det: dict) -> dict:
    return {"det_id": det["det_id"], "drive_id": det["drive_id"], "lat": det["lat"], "lon": det["lon"],
            "heading_deg": det["heading_deg"], "class": det["class"], "t_ms": int(det["t_ms"]),
            "provenance": det.get("provenance", "real"), "ml_p": det.get("ml_p"),
            "ml_version": det.get("ml_version")}


def recompute(hz: dict) -> dict:
    """Position = median of member lat/lon; heading = circular mean; class = majority of votes (in place)."""
    ms = sorted(hz["members"], key=lambda m: (m["t_ms"], m["det_id"]))
    hz["members"] = ms
    hz["lat"] = statistics.median(m["lat"] for m in ms)
    hz["lon"] = statistics.median(m["lon"] for m in ms)
    h = circ_mean_deg([m["heading_deg"] for m in ms])
    hz["heading_deg"] = round(h, 6) if h is not None else ms[0]["heading_deg"]
    votes: dict[str, float] = {}
    for m in ms:
        votes[m["class"]] = votes.get(m["class"], 0.0) + 1.0
    hz["class_votes"] = dict(sorted(votes.items()))
    hz["class"] = min(votes, key=lambda c: (-votes[c], CLASS_PRIORITY.get(c, 9), c))
    hz["first_seen"] = ms[0]["t_ms"]
    hz["last_seen"] = ms[-1]["t_ms"]
    hz["provenance"] = "SIMULATED" if any(m.get("provenance") == "SIMULATED" for m in ms) else (
        "open-data" if any(m.get("provenance") == "open-data" for m in ms) else "real")
    hz["n_drives"] = len({m["drive_id"] for m in ms})  # drives whose detections joined (not devices)
    return hz


def new_hazard(det: dict) -> dict:
    hid = hazard_id_for(det)
    hz = {"schema": "sba.hazard/1", "hazard_id": hid, "gh6": hid.split("_")[1],
          "seg_id": None, "chainage_m": None, "members": [member_of(det)], "status": "active"}
    return recompute(hz)


def find_hazard(det: dict, hazards, params: dict) -> dict | None:
    """Nearest hazard with the same direction, within the radius, with a compatible class; else None."""
    c = params["cluster"]
    best, best_d = None, None
    for hz in hazards:
        if circ_diff_deg(det["heading_deg"], hz["heading_deg"]) > c["same_dir_deg"]:
            continue
        if not compatible(hz["class"], det["class"]):
            continue
        d = dist_m(det["lat"], det["lon"], hz["lat"], hz["lon"])
        if d > c["radius_m"]:
            continue
        if best is None or (d, hz["hazard_id"]) < (best_d, best["hazard_id"]):
            best, best_d = hz, d
    return best


def member_index(hazards: dict[str, dict]) -> dict[str, str]:
    return {m["det_id"]: hid for hid, hz in hazards.items() for m in hz["members"]}


def cluster_detections(dets: list[dict], hazards: dict[str, dict], params: dict) -> tuple[list[str], list[str]]:
    """Add eligible detections to `hazards` (id -> hazard, mutated). Detections already a member are skipped,
    so re-processing a drive changes nothing. Order: (t_ms, det_id). Returns (created ids, joined ids)."""
    known = member_index(hazards)
    created: list[str] = []
    joined: list[str] = []
    for det in sorted((d for d in dets if eligible(d)), key=lambda d: (int(d["t_ms"]), d["det_id"])):
        if det["det_id"] in known:
            continue
        hz = find_hazard(det, hazards.values(), params)
        if hz is None:
            hz = new_hazard(det)
            if hz["hazard_id"] in hazards:  # same det_id hash and time: cannot happen for distinct det_ids
                raise ValueError(f"hazard id collision {hz['hazard_id']}")
            hazards[hz["hazard_id"]] = hz
            created.append(hz["hazard_id"])
        else:
            hz["members"].append(member_of(det))
            recompute(hz)
            if hz["hazard_id"] not in created and hz["hazard_id"] not in joined:
                joined.append(hz["hazard_id"])
        known[det["det_id"]] = hz["hazard_id"]
    return created, joined
