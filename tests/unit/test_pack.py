"""CONTRACTS §5 pack."""
from sba.config import load_params
from sba.core.pack import build_pack
from sba.core.trust.count import DAY_MS

P = load_params()
T0 = 1_797_530_000_000


def hz(i, s, ec=False, n_clean=0, prov="real", cls="breaker", sev=None):
    return {"hazard_id": f"hz_tdr1v9_{i:026d}", "class": cls, "lat": 12.97, "lon": 77.59, "heading_deg": 90.0,
            "s": s, "t_last": T0, "half_life_d": 120, "ever_confirmed": ec, "n_hit": 2, "n_clean": n_clean,
            "status": "active", "provenance": prov,
            "severity": sev or {"grade": 2, "table_speed_kmh": 15, "reason": None}}


def test_shape_and_retired_left_out():
    pack = build_pack([hz(1, 2.0, ec=True), hz(2, -2.0, n_clean=4), hz(3, 1.0)], P, T0 + 1000)
    assert pack["schema"] == "sba.pack/1" and pack["thresholds"] == {"speak": 1.5, "chime": 0.5}
    assert pack["provenance"] == "real" and pack["coverage"] == []
    assert [h["id"][-1] for h in pack["hazards"]] == ["1", "3"]
    a, c = pack["hazards"]
    assert a["st"] == "confirmed" and a["v"] == 15 and a["sev"] == 2 and a["H"] == 120 and a["ec"] is True
    assert c["st"] == "unconfirmed" and c["v"] is None
    assert set(a) == {"id", "t", "lat", "lon", "hd", "sev", "v", "s", "tl", "H", "ec", "n", "st"}
    assert pack["version"].startswith(pack["generated_at"] + "-") and len(pack["version"].split("-")[-1]) == 8


def test_simulated_provenance_and_decayed_state():
    pack = build_pack([hz(1, 2.0, ec=True, prov="SIMULATED")], P, T0 + int(60 * DAY_MS))
    assert pack["provenance"] == "SIMULATED"
    h = pack["hazards"][0]
    assert h["s"] == 2.0 and h["st"] == "fading" and h["v"] is None  # s ships undecayed, st/v are at build time


def test_version_hash_is_content_based():
    a = build_pack([hz(1, 2.0, ec=True)], P, T0)
    b = build_pack([hz(1, 2.0, ec=True)], P, T0)
    c = build_pack([hz(1, 3.0, ec=True)], P, T0)
    assert a == b and a["version"] != c["version"]
