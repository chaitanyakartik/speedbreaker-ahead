"""Privacy-trimmed fixes (lat/lon null, speed kept) must give NO position and the REAL speed (overnight soak finding:
position and speed were held from the nearest kept fix). SIMULATED drive."""
import copy

import numpy as np

from sba.config import load_params
from sba.core.detect.run import detect_drive
from sba.sim.synth_drive import make_drive


def test_trimmed_fixes_give_null_position_and_real_speed():
    p = load_params()
    spec = {"route": [["straight", 1500.0]], "speed_kmh": 25.0,
            "humps": [{"at_m": a, "chord_m": 3.5, "rise_m": 0.08} for a in (150, 800)]}
    d, c, truth = make_drive(spec, 3)
    c2 = copy.deepcopy(c)
    t_cut = truth[0]["t_ms"] + 20_000  # trim every position before 20 s after the first hump
    for ch in c2:
        g = ch["gps"]
        for i, t in enumerate(g["t_epoch_ms"]):
            if t < t_cut:
                g["lat"][i] = None
                g["lon"][i] = None
    _, imu, dets = detect_drive(d, c2, p)
    first = min(dets, key=lambda x: abs(x["t_ms"] - truth[0]["t_ms"]))
    assert abs(first["t_ms"] - truth[0]["t_ms"]) < 1000          # still detected
    assert first["lat"] is None and first["gps_ok"] is False      # but never given a held, wrong position
    later = min(dets, key=lambda x: abs(x["t_ms"] - truth[1]["t_ms"]))
    assert later["lat"] is not None and later["gps_ok"] is True
    # speed in the trimmed zone follows coords.speed (25 km/h here), not a value held from the first kept fix
    t = imu["t_ms"]
    zone = t < t_cut - 3000
    assert np.nanmedian(np.asarray(imu["speed_mps"])[zone]) > 5.0
    assert np.isnan(np.asarray(imu["lat"], dtype=float)[zone]).all()
