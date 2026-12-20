"""SIMULATED test drives for the merge/trust/pipeline tests: a straight road, a car at constant speed, and fake
detections where the test says the detector fired. Never real data; every record says provenance SIMULATED."""
from __future__ import annotations

import math

import numpy as np

from sba.core.ahead import R_EARTH_M
from sba.core.ulid import ulid_from

BASE = (12.9716, 77.5946)
DAY_MS = 86_400_000


def offset(lat0: float, lon0: float, e: float, n: float) -> tuple[float, float]:
    k = math.pi / 180.0 * R_EARTH_M
    return lat0 + n / k, lon0 + e / (k * math.cos(math.radians(lat0)))


def drive_id_for(t0_ms: int, tag: int) -> str:
    return ulid_from(t0_ms, bytes([tag]) * 10)


def straight_drive(t0_ms: int, tag: int = 1, heading_deg: float = 90.0, speed_mps: float = 8.0,
                   length_m: float = 400.0, breakers=((200.0, 4.0),), detect=True, start=BASE, acc_m: float = 5.0,
                   level: int = 1, orient_ok: bool = True, lateral_m: float = 0.0, det_class: str = "breaker",
                   start_along_m: float = 0.0):
    """Returns (drive, track, imu50, detections). `breakers`: (along_m from `start`, jolt m/s^2).
    `detect`: True / False / a list of booleans per breaker. The car starts at `start_along_m`."""
    drive_id = drive_id_for(t0_ms, tag)
    h = math.radians(heading_deg)
    ue, un = math.sin(h), math.cos(h)
    le, ln = un, -ue  # unit vector to the right

    def pos(along):
        return offset(start[0], start[1], along * ue + lateral_m * le, along * un + lateral_m * ln)

    n_fix = int((length_m - start_along_m) / speed_mps) + 1
    fixes = []
    for i in range(n_fix):
        a = start_along_m + i * speed_mps
        lat, lon = pos(a)
        fixes.append([t0_ms + i * 1000, lat, lon, acc_m, speed_mps, heading_deg, True, False])
    track = {"schema": "sba.track/1", "drive_id": drive_id, "rate_hz": 50, "profile": "hi", "level": level,
             "orient_ok": orient_ok, "mount_moved": False, "imu_rate_hz_measured": 60.0, "t0_epoch_ms": t0_ms,
             "fixes": fixes}
    flags = detect if isinstance(detect, (list, tuple)) else [detect] * len(breakers)
    t = np.arange(t0_ms, t0_ms + n_fix * 1000, 20, dtype=float)
    a_v = np.full_like(t, 0.1)
    dets = []
    for k, ((along, jolt), fired) in enumerate(zip(breakers, flags)):
        if along < start_along_m:
            continue
        tb = t0_ms + (along - start_along_m) / speed_mps * 1000.0
        sel = np.abs(t - tb) < 100
        a_v[sel] = jolt
        if fired:
            lat, lon = pos(along)
            dets.append({"schema": "sba.detection/1", "det_id": f"{drive_id}:{k}", "drive_id": drive_id,
                         "t_ms": int(tb), "lat": lat, "lon": lon, "heading_deg": heading_deg, "speed_mps": speed_mps,
                         "gps_acc_m": acc_m, "class": det_class, "level": level, "gps_ok": True,
                         "features": {"jolt_front": jolt}, "provenance": "SIMULATED"})
    imu50 = {"t_ms": t, "a_v_hp": a_v}
    drive = {"schema": "sba.drive/1", "drive_id": drive_id, "device_id": "d_test", "source": "synthetic",
             "provenance": "SIMULATED", "simulated": True, "vehicle": {"class": "car", "wheelbase_m": 2.45},
             "mount": "rigid", "started_at": t0_ms, "ended_at": t0_ms + n_fix * 1000, "n_chunks": 1,
             "clock_pairs": [[t0_ms, 0.0]], "markers": [], "passenger_labels": [], "client_log": []}
    return drive, track, imu50, dets
