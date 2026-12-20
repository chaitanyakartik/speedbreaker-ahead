"""Tier 1 passes (SPEC §10.1): where a drive's track goes by a hazard, record the raw facts. Pure.

The match step stores only raw facts (detected or not, speed, jolt, GPS accuracy). The outcome (hit / clean / neutral)
and the vote are assigned later by the trust fold (sba/core/trust/fold.py), per SPEC §10.1 "Order of steps".

Crossing (Tier 1, raw GPS): the track segment between two consecutive 1 Hz fixes (never across a segment break) on which
the along-track coordinate, measured along the hazard's heading, goes from < 0 to >= 0. The pass is recorded when
- the segment's own bearing is within `cluster.same_dir_deg` of the hazard heading (direction),
- the point-to-segment distance to the hazard is <= `passes.max_lateral_m` (closest approach; the crossing time is the
  interpolated time at the closest point),
- every fix within +-`passes.continuity_s` is gps_ok and no segment break falls in that window (continuity),
- the drive has orient_ok and detector level >= 1 (quality; checked once per drive).
A repeat crossing is only counted after the track has been farther than `passes.hit_radius_m` from the hazard since the
previous one (GPS jitter while crawling over a breaker cannot make two crossings).

Hit (raw fact `detected`): one of this drive's detections that is a MEMBER of this hazard lies within
`passes.hit_time_window_s` of the crossing (membership already implies the class, direction and 15 m tests).
"""
from __future__ import annotations

import math

import numpy as np

from sba.core.ahead import enu_offset_m
from sba.core.geo.direction import circ_diff_deg

F_T, F_LAT, F_LON, F_ACC, F_SPEED, F_HEAD, F_GPSOK, F_BREAK = range(8)
JOLT_PRE_PAD_S_DEFAULT = 0.3  # SPEC §11.1 jolt window: t_c - 15 m / v - 0.3 s


def quality_ok(track: dict) -> bool:
    return bool(track.get("orient_ok")) and int(track.get("level") or 0) >= 1


def _interp(a, b, f):
    if a is None and b is None:
        return None
    if a is None:
        return b
    if b is None:
        return a
    return a + (b - a) * f


def _continuity_ok(fixes: list, t_c: float, half_ms: float) -> bool:
    lo, hi = t_c - half_ms, t_c + half_ms
    for j, fx in enumerate(fixes):
        t = fx[F_T]
        if lo <= t <= hi and not fx[F_GPSOK]:
            return False
        if fx[F_BREAK] and j > 0:
            # the break lies between fixes j-1 and j; fail if that gap overlaps the window
            if fixes[j - 1][F_T] <= hi and t >= lo:
                return False
    return True


def jolt_from_imu(imu50: dict | None, t_c: float, v_mps: float, wheelbase_m: float, params: dict) -> float | None:
    """max |a_v_hp| over [t_c - R/v - pre, t_c + R/v + front_wb_mult * wb / v] (SPEC §11.1), R = hit radius."""
    if not imu50 or "t_ms" not in imu50 or "a_v_hp" not in imu50:
        return None
    p = params["passes"]
    v = max(float(v_mps or 0.0), params["gps"]["heading_min_speed_mps"])
    r = p["hit_radius_m"]
    pre = p.get("jolt_pre_pad_s", JOLT_PRE_PAD_S_DEFAULT)
    lo = t_c - (r / v + pre) * 1000.0
    hi = t_c + (r / v + params["events"]["front_wb_mult"] * wheelbase_m / v) * 1000.0
    t = np.asarray(imu50["t_ms"], dtype=float)
    a = np.asarray(imu50["a_v_hp"], dtype=float)
    sel = (t >= lo) & (t <= hi) & np.isfinite(a)
    if not sel.any():
        return None
    return float(np.max(np.abs(a[sel])))


def find_crossings(hazard: dict, fixes: list, params: dict) -> list[dict]:
    """Geometric crossings of one hazard by one track (no quality/continuity filter except the lateral gate)."""
    hd = math.radians(hazard["heading_deg"])
    ue, un = math.sin(hd), math.cos(hd)
    p = params["passes"]
    pts = []
    for fx in fixes:
        e, n = enu_offset_m(hazard["lat"], hazard["lon"], fx[F_LAT], fx[F_LON])
        pts.append((e, n, e * ue + n * un))
    out = []
    armed = True
    for i in range(len(fixes) - 1):
        e0, n0, a0 = pts[i]
        e1, n1, a1 = pts[i + 1]
        if math.hypot(e0, n0) > p["hit_radius_m"]:
            armed = True
        if fixes[i + 1][F_BREAK]:
            continue
        if not (a0 < 0.0 <= a1):
            continue
        de, dn = e1 - e0, n1 - n0
        seg2 = de * de + dn * dn
        if seg2 < 1e-9:
            continue
        seg_bearing = math.degrees(math.atan2(de, dn)) % 360.0
        if circ_diff_deg(seg_bearing, hazard["heading_deg"]) > params["cluster"]["same_dir_deg"]:
            continue
        f = max(0.0, min(1.0, -(e0 * de + n0 * dn) / seg2))  # closest point on the segment to the hazard
        closest = math.hypot(e0 + f * de, n0 + f * dn)
        if closest > p["max_lateral_m"]:
            continue
        if not armed:
            continue
        armed = False
        f0, f1 = fixes[i], fixes[i + 1]
        speed = _interp(f0[F_SPEED], f1[F_SPEED], f)
        if speed is None:
            dt = (f1[F_T] - f0[F_T]) / 1000.0
            speed = math.sqrt(seg2) / dt if dt > 0 else None
        accs = [a for a in (f0[F_ACC], f1[F_ACC]) if a is not None]
        out.append({
            "i": i, "f": f,
            "t_ms": int(round(f0[F_T] + f * (f1[F_T] - f0[F_T]))),
            "lat": f0[F_LAT] + f * (f1[F_LAT] - f0[F_LAT]),
            "lon": f0[F_LON] + f * (f1[F_LON] - f0[F_LON]),
            "heading_deg": round(seg_bearing, 3),
            "speed_mps": speed,
            "gps_acc_m": max(accs) if accs else None,
            "closest_m": round(closest, 3),
        })
    return out


def drive_passes(hazard: dict, drive: dict, track: dict, imu50: dict | None, dets_by_id: dict,
                 params: dict) -> list[dict]:
    """All passes of one drive over one hazard, with crossing_seq 1..n in time order. [] if quality fails."""
    if not quality_ok(track):
        return []
    fixes = track.get("fixes") or []
    drive_id = drive["drive_id"]
    p = params["passes"]
    vclass = ((drive.get("vehicle") or {}).get("class") or "car").replace("_", "-")  # phone writes two_wheeler
    wb = (drive.get("vehicle") or {}).get("wheelbase_m") or params["vehicles"].get(vclass, params["vehicles"]["car"])[
        "wheelbase_m"]
    members = [m for m in hazard["members"] if m["drive_id"] == drive_id]
    used: set[str] = set()
    out = []
    seq = 0
    for c in find_crossings(hazard, fixes, params):
        if not _continuity_ok(fixes, c["t_ms"], p["continuity_s"] * 1000.0):
            continue
        seq += 1
        win = p["hit_time_window_s"] * 1000.0
        near = sorted((abs(m["t_ms"] - c["t_ms"]), m["det_id"]) for m in members
                      if m["det_id"] not in used and abs(m["t_ms"] - c["t_ms"]) <= win)
        det_id = near[0][1] if near else None
        jolt_front = None
        if det_id:
            used.add(det_id)
            det = dets_by_id.get(det_id) or {}
            jolt_front = (det.get("features") or {}).get("jolt_front")
        jolt = jolt_from_imu(imu50, c["t_ms"], c["speed_mps"], wb, params)
        if jolt is None:
            jolt = jolt_front
        out.append({
            "schema": "sba.pass/1", "hazard_id": hazard["hazard_id"], "drive_id": drive_id, "crossing_seq": seq,
            "device_id": drive.get("device_id"), "t_ms": c["t_ms"],
            "speed_mps": None if c["speed_mps"] is None else round(c["speed_mps"], 4),
            "jolt": None if jolt is None else round(jolt, 4),
            "jolt_front": jolt_front,
            "lat": round(c["lat"], 7), "lon": round(c["lon"], 7), "heading_deg": c["heading_deg"],
            "gps_acc_m": c["gps_acc_m"], "closest_m": c["closest_m"],
            "detected": det_id is not None, "det_id": det_id,
            "level": int(track.get("level") or 0),
            "provenance": "SIMULATED" if drive.get("simulated") or drive.get("provenance") == "SIMULATED"
            else drive.get("provenance", "real"),
            # assigned by the trust fold:
            "outcome": None, "s_before": None, "s_after": None,
        })
    return out
