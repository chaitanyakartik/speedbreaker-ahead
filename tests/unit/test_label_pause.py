"""SIMULATED: a label placed at the true dashcam (wall-clock) frame still matches its detection after a page
suspension mid-drive (second overnight review, finding 1: labels were late by the whole pause)."""
import copy

from sba.config import load_params
from sba.core.detect.run import detect_drive
from sba.eval import labels as L
from sba.eval.match import match_pass
from sba.sim.synth_drive import make_drive


def test_labels_survive_a_page_suspension():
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
    for dd, cc, shift in ((d, c, 0), (d2, c2, pause)):
        _, _, dets = detect_drive(dd, cc, p)
        tb, _, _ = L.drive_timebase(dd, cc)
        epoch0 = float(tb.drive_s_to_epoch_ms(0.0))
        sync = {"offset_s": -7.3, "drift_ppm": 0.0}
        cut_epoch = float(tb.clock.to_epoch(cut))
        rows = []
        for t in truth:
            if t["class"] != "breaker":
                continue
            e = t["t_ms"] + (shift if t["t_ms"] >= cut_epoch - shift else 0)  # true wall-clock time of the hump
            rows.append({"t_video_s": (e - epoch0) / 1000.0 - sync["offset_s"], "class": "breaker"})
        m = match_pass(dets, L.retime(rows, sync, tb))
        assert (m["tp"], m["fn"]) == (3, 0), (shift, m)
