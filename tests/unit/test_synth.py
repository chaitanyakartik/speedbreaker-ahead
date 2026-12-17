"""The SIMULATED drive generator."""
import json

import numpy as np

from sba.sim.synth_drive import CROCKFORD, make_drive


def test_shapes_and_provenance():
    spec = {"route": [["straight", 200.0], ["turn", 90.0, 15.0], ["straight", 100.0]], "speed_kmh": 25,
            "humps": [{"at_m": 100.0}], "others": [{"at_m": 280.0}], "speed_null_frac": 0.3}
    drive, chunks, truth = make_drive(spec, 3)
    assert drive["provenance"] == "SIMULATED" and drive["simulated"] is True and drive["source"] == "synthetic"
    did = drive["drive_id"]
    assert len(did) == 26 and all(c in CROCKFORD for c in did) and did[0] in "01234567"
    assert drive["n_chunks"] == len(chunks) and len(drive["clock_pairs"]) >= 2
    for k, ch in enumerate(chunks):
        assert ch["schema"] == "sba.chunk/1" and ch["seq"] == k and ch["drive_id"] == did
        imu, gps = ch["imu"], ch["gps"]
        n = len(imu["t_mono_ms"])
        assert all(len(imu[c]) == n for c in ("ax", "ay", "az", "gx", "gy", "gz", "lax", "interval_ms"))
        m = len(gps["t_epoch_ms"])
        assert all(len(gps[c]) == m for c in ("t_recv_mono_ms", "lat", "lon", "acc_m", "speed_mps", "heading_deg"))
    assert any(s is None for ch in chunks for s in ch["gps"]["speed_mps"])
    assert [t["class"] for t in truth] == ["breaker", "other"]
    assert all(t["provenance"] == "SIMULATED" for t in truth)
    json.dumps([drive, chunks, truth], allow_nan=False)


def test_deterministic_from_seed():
    spec = {"route": [["straight", 150.0]], "humps": [{"at_m": 80.0}]}
    a, b = make_drive(spec, 5), make_drive(spec, 5)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert make_drive(spec, 6)[0]["drive_id"] != a[0]["drive_id"]


def test_gravity_on_a_tilted_axis_and_jittery_rate():
    drive, chunks, _ = make_drive({"route": [["straight", 150.0]], "imu_hz": 60}, 1)
    imu = chunks[0]["imu"]
    g = np.median(np.array([imu["ax"], imu["ay"], imu["az"]]), axis=1)
    assert abs(np.linalg.norm(g) - 9.81) < 0.2
    assert abs(g[1]) > 5 and abs(g[2]) > 2  # not just z
    dt = np.diff(imu["t_mono_ms"])
    assert 15 < np.median(dt) < 18 and np.std(dt) > 1.0


def test_reverse_crosses_the_same_humps():
    spec = {"route": [["straight", 300.0]], "humps": [{"at_m": 100.0}, {"at_m": 200.0}], "gps_noise_m": 0.0}
    _, _, fwd = make_drive(dict(spec, direction="fwd"), 1)
    _, _, rev = make_drive(dict(spec, direction="rev"), 1)
    # leading edges differ by the chord (3.5 m) between directions
    for f, r in zip(fwd, reversed(rev)):
        d = np.hypot((f["lat"] - r["lat"]) * 111195, (f["lon"] - r["lon"]) * 111195 * np.cos(np.radians(f["lat"])))
        assert abs(d - 3.5) < 0.3
        assert abs(((f["heading_deg"] - r["heading_deg"]) % 360) - 180) < 1
