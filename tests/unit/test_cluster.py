import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fake_drives import BASE, offset  # noqa: E402

from sba.config import load_params  # noqa: E402
from sba.core.geo.cluster import cluster_detections, compatible, eligible, hazard_id_for  # noqa: E402
from sba.core.geo.direction import circ_mean_deg, dir8, dist_m  # noqa: E402

P = load_params()


def det(i, e, n, hd=90.0, cls="breaker", t=1_797_530_000_000, drive="D1", gps_ok=True):
    lat, lon = offset(BASE[0], BASE[1], e, n)
    return {"det_id": f"{drive}:{i}", "drive_id": drive, "t_ms": t + i * 1000, "lat": lat, "lon": lon,
            "heading_deg": hd, "class": cls, "gps_ok": gps_ok, "provenance": "SIMULATED"}


def test_direction_helpers():
    assert abs(circ_mean_deg([359.0, 1.0]) - 0.0) < 1e-9 or abs(circ_mean_deg([359.0, 1.0]) - 360) < 1e-9
    assert dir8(359) == 0 and dir8(23) == 1 and dir8(180) == 4


def test_join_within_radius_same_direction():
    hz = {}
    created, joined = cluster_detections([det(0, 0, 0), det(1, 10, 0, hd=120)], hz, P)
    assert len(created) == 1 and joined == [] and len(hz) == 1
    h = next(iter(hz.values()))
    assert len(h["members"]) == 2
    assert abs(dist_m(h["lat"], h["lon"], *offset(BASE[0], BASE[1], 5, 0))) < 0.01  # median of 2 = midpoint
    assert abs(h["heading_deg"] - 105.0) < 1e-6


def test_split_by_distance_direction_and_class():
    hz = {}
    cluster_detections([det(0, 0, 0), det(1, 16, 0)], hz, P)  # 16 m > 15 m
    assert len(hz) == 2
    hz = {}
    cluster_detections([det(0, 0, 0), det(1, 2, 0, hd=270)], hz, P)  # opposite carriageway: two hazards
    assert len(hz) == 2
    hz = {}
    cluster_detections([det(0, 0, 0), det(1, 2, 0, hd=150)], hz, P)  # 60 deg: never matched
    assert len(hz) == 2
    assert not compatible("breaker", "pothole") and compatible("bump_unknown", "pothole")
    assert compatible("breaker", "bump_unknown") and compatible("breaker", "bump")


def test_nearest_wins_and_majority_class():
    hz = {}
    cluster_detections([det(0, 0, 0), det(1, 20, 0)], hz, P)
    a, b = sorted(hz.values(), key=lambda h: h["first_seen"])
    cluster_detections([det(2, 12, 0, cls="bump_unknown"), det(3, 13, 0, cls="bump_unknown")], hz, P)
    assert len(a["members"]) == 1 and len(b["members"]) == 3  # 12 m is nearer to b (8 m) than a (12 m)
    assert b["class"] == "bump_unknown" and b["class_votes"] == {"breaker": 1.0, "bump_unknown": 2.0}


def test_ineligible_and_idempotent():
    assert not eligible(det(0, 0, 0, cls="rumble")) and not eligible(det(0, 0, 0, gps_ok=False))
    hz = {}
    ds = [det(0, 0, 0), det(1, 3, 0)]
    cluster_detections(ds, hz, P)
    before = repr(hz)
    created, joined = cluster_detections(ds, hz, P)
    assert created == [] and joined == [] and repr(hz) == before


def test_deterministic_id():
    d = det(0, 0, 0)
    hid = hazard_id_for(d)
    assert hid == hazard_id_for(dict(d)) and hid.startswith("hz_") and len(hid.split("_")[1]) == 6
    hz1, hz2 = {}, {}
    cluster_detections([det(0, 0, 0), det(1, 30, 0)], hz1, P)
    cluster_detections([det(1, 30, 0), det(0, 0, 0)], hz2, P)
    assert sorted(hz1) == sorted(hz2)
