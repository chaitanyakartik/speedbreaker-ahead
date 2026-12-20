"""Detector on SIMULATED drives (STACK-LOCAL §10, "Detector" row). Synthetic: plumbing, never accuracy."""
import copy
import json
import math
import time
from functools import lru_cache

import numpy as np
import pytest

from sba.config import load_params as _load_params

def load_params():  # SIMULATED drives: the simulator's humps jolt 1.4-2.2 m/s^2, gentler than the real breakers (3.5-7.5)
    p = _load_params()  # the jolt cut is calibrated on real drives (results/calibration-2026-12-19), so it is off here
    p["classify"]["breaker_min_jolt_mps2"] = 0.0
    return p

from sba.core.detect.resample import RateTooLowError
from sba.core.detect.run import detect_drive
from sba.sim.synth_drive import make_drive

P = load_params()
STRAIGHT = [["straight", 400.0]]


@lru_cache(maxsize=None)
def _run(spec_json: str, seed: int):
    spec = json.loads(spec_json)
    drive, chunks, truth = make_drive(spec, seed)
    track, imu50, dets = detect_drive(drive, chunks, P)
    return drive, truth, track, imu50, dets


def run(spec: dict, seed: int = 1):
    return _run(json.dumps(spec, sort_keys=True), seed)


def along_err_m(det: dict, truth: dict) -> float:
    k = math.pi / 180 * 6371008.8
    e = (det["lon"] - truth["lon"]) * k * math.cos(math.radians(truth["lat"]))
    n = (det["lat"] - truth["lat"]) * k
    h = math.radians(truth["heading_deg"])
    return e * math.sin(h) + n * math.cos(h)


def breakers(dets):
    return [d for d in dets if d["class"] == "breaker"]


@pytest.mark.parametrize("kmh", [15, 20, 25, 30, 40])
def test_hump_found_and_placed_within_2m(kmh):
    # gps_noise_m = 0: this checks the detector's placement (t_e on the interpolated track), not GPS error
    spec = {"route": STRAIGHT, "speed_kmh": kmh, "humps": [{"at_m": 250.0}], "gps_noise_m": 0.0}
    drive, truth, track, _, dets = run(spec)
    assert track["level"] == 1 and track["profile"] == "hi"
    b = breakers(dets)
    assert len(b) == 1, [(d["class"], d["features"]) for d in dets]
    assert abs(b[0]["t_ms"] - truth[0]["t_ms"]) <= 1000
    assert abs(along_err_m(b[0], truth[0])) <= 2.0
    assert b[0]["gps_ok"] is True and b[0]["provenance"] == "SIMULATED"


@pytest.mark.parametrize("direction", ["fwd", "rev"])
def test_both_directions_with_gps_noise(direction):
    spec = {"route": [["straight", 200.0], ["turn", 45.0, 30.0], ["straight", 200.0]], "direction": direction,
            "speed_kmh": 30, "humps": [{"at_m": 120.0}, {"at_m": 330.0}]}
    _, truth, _, _, dets = run(spec, 2)
    b = breakers(dets)
    assert len(b) == 2
    for d, t in zip(b, truth):
        assert abs(d["t_ms"] - t["t_ms"]) <= 1000


def test_10kmh_hump_is_a_correct_physical_miss():
    """At 10 km/h the simulated 3.5 m / 8 cm hump gives a band-passed jolt under T_min (1.2 m/s^2), so DEFAULT params
    correctly miss it (docs/LEARNINGS.md, 2026-12-17). Not a tuning target."""
    _, _, _, _, dets = run({"route": STRAIGHT, "speed_kmh": 10, "humps": [{"at_m": 250.0}]})
    assert breakers(dets) == []


def test_slow_crawl_gives_no_detection():
    _, _, _, imu50, dets = run({"route": [["straight", 120.0]], "speed_kmh": 6, "humps": [{"at_m": 80.0}]})
    assert dets == []
    moving = imu50["speed_mps"] > 1.0
    assert np.all(imu50["mask"][moving] & 16)  # slow bit set while crawling


def test_turns_without_humps_give_no_breaker():
    spec = {"route": [["straight", 150.0], ["turn", 90.0, 15.0], ["straight", 100.0], ["turn", -90.0, 12.0],
                      ["straight", 150.0]], "speed_kmh": 22}
    _, _, _, imu50, dets = run(spec, 3)
    assert breakers(dets) == []
    assert np.any(imu50["mask"] & 4)  # the turn mask fired


@pytest.mark.parametrize("null_speed", [0.0, 1.0])
def test_braking_ramps_without_humps_give_no_breaker(null_speed):
    spec = {"route": [["straight", 600.0]], "speed_null_frac": null_speed,
            "speed_knots": [[0, 40], [200, 40], [220, 8], [260, 8], [320, 40], [400, 40], [415, 15], [600, 15]]}
    _, _, _, imu50, dets = run(spec, 4)
    assert breakers(dets) == []
    assert np.any(imu50["mask"] & 8)  # the braking mask fired


def test_jittery_timestamps_and_interval_in_seconds():
    spec = {"route": STRAIGHT, "speed_kmh": 25, "humps": [{"at_m": 250.0}], "jitter_frac": 0.4, "interval_unit": "s"}
    drive, truth, track, _, dets = run(spec, 5)
    assert 50 <= track["imu_rate_hz_measured"] <= 70  # from t_mono_ms deltas, not interval_ms (which is in s here)
    assert track["profile"] == "hi"
    assert len(breakers(dets)) == 1


def test_low_rate_profile_25_45_hz():
    _, truth, track, imu50, dets = run({"route": STRAIGHT, "speed_kmh": 25, "humps": [{"at_m": 250.0}], "imu_hz": 32})
    assert track["profile"] == "lo" and track["rate_hz"] == 25
    assert len(breakers(dets)) == 1
    assert breakers(dets)[0]["features"]["hf_frac"] is None  # off at 25 Hz


def test_below_25_hz_is_refused():
    drive, chunks, _ = make_drive({"route": [["straight", 100.0]], "imu_hz": 20}, 6)
    with pytest.raises(RateTooLowError, match="below 25 Hz"):
        detect_drive(drive, chunks, P)


def test_segment_break_splits_events():
    base = {"route": STRAIGHT, "speed_kmh": 20, "humps": [{"at_m": 250.0}]}
    drive, _, truth = make_drive(base, 7)
    t_hit = (truth[0]["t_ms"] - drive["started_at"]) / 1000.0
    spec = dict(base, gaps=[[t_hit + 0.2, 700.0]])  # between the front and the rear axle hits
    _, _, track, imu50, dets = run(spec, 7)
    assert track["n_segments"] == 2
    brk = (imu50["mask"] & 64) > 0
    t_brk = imu50["t_ms"][brk]
    assert len(t_brk)
    for d in dets:
        assert not (t_brk.min() <= d["t_ms"] <= t_brk.max())
    assert any(d["t_ms"] < t_brk.min() for d in dets)  # the front hit, before the break


def test_chunks_in_any_order_and_json_safe():
    spec = {"route": STRAIGHT, "speed_kmh": 30, "humps": [{"at_m": 250.0}], "chunk_ms": 15000.0, "gyro": False,
            "linear": False}
    drive, chunks, _ = make_drive(spec, 8)
    a = detect_drive(drive, chunks, P)
    b = detect_drive(drive, list(reversed(chunks)), P)
    assert [d["t_ms"] for d in a[2]] == [d["t_ms"] for d in b[2]]
    json.dumps(a[0], allow_nan=False)
    json.dumps(a[2], allow_nan=False)
    d = a[2][0]
    for k in ("det_id", "drive_id", "device_id", "vehicle_class", "mount", "level", "t_ms", "lat", "lon",
              "heading_deg", "speed_mps", "gps_acc_m", "class", "class_conf", "features", "flags", "gps_ok",
              "detector_version", "params_hash", "provenance"):
        assert k in d
    assert d["det_id"] == f"{drive['drive_id']}:0" and d["params_hash"] == P["params_hash"]
    assert set(d["features"]) >= {"jolt_peak", "jolt_front", "jolt_rms", "dur_s", "hit_len_m", "hf_frac", "sigma_bg"}
    assert d["snapped_lat"] is None and d["seg_id"] is None and d["chainage_m"] is None
    assert set(a[1]) == {"t_ms", "a_v_hp", "a_v_lf", "w_yaw", "speed_mps", "dvdt_mps2", "lat", "lon", "heading_deg",
                         "mask"}


def test_track_shape():
    drive, _, track, _, _ = run({"route": STRAIGHT, "speed_kmh": 30, "humps": [{"at_m": 250.0}]})
    assert track["schema"] == "sba.track/1" and track["drive_id"] == drive["drive_id"]
    assert len(track["fixes"]) > 10 and len(track["fixes"][0]) == 8
    assert track["orient_ok"] is True and track["mount_moved"] is False


def test_pothole_is_not_a_breaker():
    spec = {"route": STRAIGHT, "speed_kmh": 30, "others": [{"at_m": 250.0, "len_m": 0.5, "height_m": -0.04}]}
    _, _, _, _, dets = run(spec, 9)
    assert breakers(dets) == []


def test_level0_without_stable_gravity():
    p = copy.deepcopy(P)
    p["orient"]["still_dvdt_mps2"] = -1.0  # nothing counts as still -> no gravity estimate
    drive, chunks, _ = make_drive({"route": STRAIGHT, "speed_kmh": 30, "humps": [{"at_m": 250.0}]}, 10)
    track, _, dets = detect_drive(drive, chunks, p)
    assert track["level"] == 0 and track["orient_ok"] is False
    assert dets and all(d["class"] == "bump" and d["level"] == 0 and d["class_conf"] is None for d in dets)


def test_mount_moved_flag_and_clock_drift_warning():
    spec = {"route": STRAIGHT, "speed_kmh": 30, "humps": [{"at_m": 250.0}], "remount_at_s": 25.0,
            "clock_drift_ppm": 200.0}
    _, _, track, _, dets = run(spec, 11)
    assert track["mount_moved"] is True
    assert any("drift" in w for w in track["warnings"])


def test_20_minute_drive_detects_in_seconds():
    spec = {"route": [["straight", 4000.0], ["turn", 180.0, 20.0], ["straight", 4000.0]], "speed_kmh": 25,
            "humps": [{"at_m": 500.0 * i} for i in range(1, 16)]}
    drive, chunks, truth = make_drive(spec, 12)
    assert drive["ended_at"] - drive["started_at"] > 18 * 60 * 1000
    t0 = time.perf_counter()
    _, _, dets = detect_drive(drive, chunks, P)
    assert time.perf_counter() - t0 < 5.0
    assert len(breakers(dets)) == len(truth)


def test_hump_under_hard_braking_is_dropped_by_the_spec_rule():
    """SPEC §8.5 keeps a braking-flagged event only if >= 30% of its energy is above 3 Hz. A SIMULATED 3.5 m hump
    crossed at ~21 km/h while braking from 40 km/h has most of its energy below 3 Hz, so the rule drops it. This test
    documents the rule as written (docs/LEARNINGS.md 2026-12-17); it is not a tuning target."""
    spec = {"route": STRAIGHT, "speed_knots": [[0, 40], [200, 40], [215, 15], [400, 15]], "humps": [{"at_m": 213.0}]}
    _, truth, _, imu50, dets = run(spec, 21)
    i = int(np.searchsorted(imu50["t_ms"], truth[0]["t_ms"]))
    assert imu50["mask"][i] & 8  # braking at the hump
    assert breakers(dets) == []
    p = copy.deepcopy(P)
    p["masks"]["brake_hf_min_frac"] = 0.0  # without the energy rule the hump is there, flagged braking
    drive, chunks, _ = make_drive(spec, 21)
    _, _, dets2 = detect_drive(drive, chunks, p)
    assert [d["flags"] for d in breakers(dets2)] == [["braking"]]


def test_interp_flag_on_a_short_gap():
    base = {"route": STRAIGHT, "speed_kmh": 25, "humps": [{"at_m": 250.0}]}
    drive, _, truth = make_drive(base, 13)
    t_hit = (truth[0]["t_ms"] - drive["started_at"]) / 1000.0
    _, _, track, _, dets = run(dict(base, gaps=[[t_hit + 0.3, 300.0]]), 13)  # 300 ms: interp, not a break
    assert track["n_segments"] == 1
    assert any("interp" in d["flags"] for d in dets)


def test_gps_outage_gives_gps_ok_false():
    spec = {"route": STRAIGHT, "speed_kmh": 30, "humps": [{"at_m": 250.0}]}
    drive, chunks, truth = make_drive(spec, 14)
    th = truth[0]["t_ms"]
    for ch in chunks:  # drop every fix within 6 s of the hump
        g = ch["gps"]
        keep = [i for i, t in enumerate(g["t_epoch_ms"]) if abs(t - th) > 6000]
        for k in list(g):
            g[k] = [g[k][i] for i in keep]
    _, imu50, dets = detect_drive(drive, chunks, P)
    b = breakers(dets)
    assert len(b) == 1 and b[0]["gps_ok"] is False
    i = int(np.searchsorted(imu50["t_ms"], th))
    assert not imu50["mask"][i] & 1


def test_many_close_humps_make_a_rough_stretch():
    spec = {"route": STRAIGHT, "speed_kmh": 30, "humps": [{"at_m": 200.0 + 4.0 * k, "chord_m": 1.5, "rise_m": 0.05}
                                                          for k in range(12)]}
    _, _, _, _, dets = run(spec, 15)
    rough = [d for d in dets if d["class"] == "rough_stretch"]
    assert rough and all("rough" in d["flags"] for d in rough)
