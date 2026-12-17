"""SPEC §10.1 Tier 1 passes (SIMULATED tracks)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fake_drives import BASE, offset, straight_drive  # noqa: E402

from sba.config import load_params  # noqa: E402
from sba.core.geo.cluster import cluster_detections  # noqa: E402
from sba.core.trust.passes import drive_passes  # noqa: E402

P = load_params()
T0 = 1_797_530_000_000


def hazard_from(drive, dets):
    hz = {}
    cluster_detections(dets, hz, P)
    assert len(hz) == 1
    return next(iter(hz.values()))


def test_hit_pass_with_jolt_and_speed():
    drive, track, imu, dets = straight_drive(T0, speed_mps=8.0)
    hz = hazard_from(drive, dets)
    ps = drive_passes(hz, drive, track, imu, {d["det_id"]: d for d in dets}, P)
    assert len(ps) == 1
    p = ps[0]
    assert p["detected"] and p["det_id"] == dets[0]["det_id"] and p["crossing_seq"] == 1
    assert abs(p["t_ms"] - dets[0]["t_ms"]) <= 50 and abs(p["speed_mps"] - 8.0) < 1e-6
    assert p["jolt"] == 4.0 and p["jolt_front"] == 4.0 and p["closest_m"] < 0.5


def test_clean_pass_from_other_drive_and_jolt_fallback():
    d1, t1, i1, dets1 = straight_drive(T0, tag=1)
    hz = hazard_from(d1, dets1)
    d2, t2, _, _ = straight_drive(T0 + 3_600_000, tag=2, detect=False, lateral_m=4.0)
    ps = drive_passes(hz, d2, t2, None, {}, P)
    assert len(ps) == 1 and not ps[0]["detected"] and ps[0]["jolt"] is None
    assert 3.5 < ps[0]["closest_m"] < 4.5


def test_lateral_gate_and_opposite_direction():
    d1, t1, _, dets1 = straight_drive(T0, tag=1)
    hz = hazard_from(d1, dets1)
    _, far, _, _ = straight_drive(T0 + 1, tag=3, detect=False, lateral_m=12.5)
    assert drive_passes(hz, d1, far, None, {}, P) == []
    # opposite direction along the same line: starts east of the breaker, drives west
    start = offset(BASE[0], BASE[1], 400.0, 0.0)
    _, opp, _, _ = straight_drive(T0 + 2, tag=4, heading_deg=270.0, start=start, detect=False)
    assert drive_passes(hz, d1, opp, None, {}, P) == []


def test_quality_and_continuity():
    d1, t1, _, dets1 = straight_drive(T0, tag=1)
    hz = hazard_from(d1, dets1)
    _, lvl0, _, _ = straight_drive(T0, tag=1, level=0)
    assert drive_passes(hz, d1, lvl0, None, {}, P) == []
    _, no_orient, _, _ = straight_drive(T0, tag=1, orient_ok=False)
    assert drive_passes(hz, d1, no_orient, None, {}, P) == []
    # a segment break 2 s after the crossing kills the pass
    _, brk, _, _ = straight_drive(T0, tag=1)
    i = next(k for k, f in enumerate(brk["fixes"]) if f[0] > dets1[0]["t_ms"] + 1500)
    brk["fixes"][i][7] = True
    assert drive_passes(hz, d1, brk, None, {}, P) == []
    _, nogps, _, _ = straight_drive(T0, tag=1)
    nogps["fixes"][i][6] = False
    assert drive_passes(hz, d1, nogps, None, {}, P) == []
    # a break 10 s away is fine
    _, ok, _, _ = straight_drive(T0, tag=1)
    ok["fixes"][i + 8][7] = True
    assert len(drive_passes(hz, d1, ok, None, {}, P)) == 1


def test_three_crossings_in_one_drive_are_three_passes():
    d1, t1, _, dets1 = straight_drive(T0, tag=1, length_m=300)
    hz = hazard_from(d1, dets1)
    laps = []
    for lap in range(3):
        _, tr, _, _ = straight_drive(T0 + lap * 100_000, tag=1, length_m=300)
        laps.extend(tr["fixes"])
        if lap:
            laps[-len(tr["fixes"])][7] = True  # jump back to the start: a segment break
    track = dict(t1, fixes=laps)
    ps = drive_passes(hz, d1, track, None, {d["det_id"]: d for d in dets1}, P)
    assert [p["crossing_seq"] for p in ps] == [1, 2, 3]
    assert [p["detected"] for p in ps] == [True, False, False]


def test_jitter_while_crawling_is_one_crossing():
    d1, t1, _, dets1 = straight_drive(T0, tag=1)
    hz = hazard_from(d1, dets1)
    # crawl to the breaker, jitter back and forth across it, then drive on
    fixes, t = [], T0
    for e in [-40, -30, -20, -10, -2, 1, -1, 2, -1, 3, 10, 20, 30, 40]:
        lat, lon = offset(hz["lat"], hz["lon"], e, 0)
        fixes.append([t, lat, lon, 5.0, 2.0, 90.0, True, False])
        t += 1000
    ps = drive_passes(hz, d1, dict(t1, fixes=fixes), None, {}, P)
    assert len(ps) == 1


def test_breaker_between_fixes_is_interpolated():
    # 11.1 m/s (40 km/h) with the breaker at 203 m: between two 1 Hz fixes
    d1, t1, i1, dets1 = straight_drive(T0, tag=1, speed_mps=11.1, breakers=((203.0, 5.0),))
    hz = hazard_from(d1, dets1)
    ps = drive_passes(hz, d1, t1, i1, {d["det_id"]: d for d in dets1}, P)
    assert len(ps) == 1 and ps[0]["detected"]
    assert abs(ps[0]["t_ms"] - dets1[0]["t_ms"]) <= 100
    assert abs(ps[0]["speed_mps"] - 11.1) < 1e-6 and ps[0]["closest_m"] < 0.5 and ps[0]["jolt"] == 5.0
