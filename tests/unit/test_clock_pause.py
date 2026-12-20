"""A page suspension mid-drive must not move detections (SIMULATED; the overnight review's finding 1)."""
import copy

from sba.config import load_params
from sba.core.detect.clocks import fit_clock
from sba.core.detect.run import detect_drive
from sba.core.geo.direction import dist_m
from sba.sim.synth_drive import make_drive


def test_piecewise_fit_recovers_both_offsets():
    pairs = [[1_000_000 + m, m] for m in range(0, 100_000, 10_000)]
    pairs += [[1_000_000 + 20_000 + m, m] for m in range(100_000, 200_000, 10_000)]
    c = fit_clock(pairs)
    assert c.n_segments == 2 and any("clock step" in w for w in c.warnings)
    assert abs(float(c.to_epoch(50_000)) - 1_050_000) < 1e-6
    assert abs(float(c.to_epoch(150_000)) - 1_170_000) < 1e-6
    assert abs(float(c.to_mono(1_170_000)) - 150_000) < 1e-6


def test_20s_pause_does_not_move_detections():
    p = load_params()
    spec = {"route": [["straight", 3000.0]], "speed_kmh": 30.0,
            "humps": [{"at_m": a, "chord_m": 3.5, "rise_m": 0.08} for a in (500, 1500, 2500)]}
    d, c, truth = make_drive(spec, 5)
    d2, c2 = copy.deepcopy(d), copy.deepcopy(c)
    cut, pause = d2["clock_pairs"][0][1] + 150_000, 20_000
    d2["clock_pairs"] = [[e + (pause if m >= cut else 0), m] for e, m in d2["clock_pairs"]]
    for ch in c2:
        g = ch["gps"]
        g["t_epoch_ms"] = [int(e + (pause if r >= cut else 0)) for e, r in zip(g["t_epoch_ms"], g["t_recv_mono_ms"])]
    def errs(dd, cc):
        _, _, dets = detect_drive(dd, cc, p)
        return [min(dist_m(t["lat"], t["lon"], x["lat"], x["lon"]) for x in dets if x["lat"] is not None)
                for t in truth]
    base, paused = errs(d, c), errs(d2, c2)
    assert all(abs(a - b) < 0.5 for a, b in zip(base, paused)), (base, paused)  # the pause changes nothing
