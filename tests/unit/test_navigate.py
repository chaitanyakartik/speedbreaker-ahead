"""Navigate (docs/CONTRACTS.md §15): breakers near a route, the SIMULATED quality field, the recommended route, and
POST /v1/route on local ports with the SIMULATED local route provider. Every pack here is built in a tmp dir."""
import json
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline_helpers import fake_ports  # noqa: E402

from sba import config  # noqa: E402
from sba.adapters.local.fake_routes import LocalRoutes, arc, path_m  # noqa: E402
from sba.api import routes  # noqa: E402
from sba.core import navigate as NV  # noqa: E402
from sba.sim import road_quality as RQ  # noqa: E402

LAT0, LON0 = 12.9580, 77.6700
M_LAT = 1 / 111_320.0
M_LON = 1 / (111_320.0 * math.cos(math.radians(LAT0)))


def east_line(km: float = 1.0, step_m: float = 100.0):
    """A straight polyline heading due east (bearing 90) from (LAT0, LON0), [lon, lat]."""
    n = int(km * 1000 / step_m)
    return [[LON0 + i * step_m * M_LON, LAT0] for i in range(n + 1)]


def hz(hid, east_m, north_m, hd, t="breaker", st="confirmed"):
    return {"id": hid, "t": t, "lat": LAT0 + north_m * M_LAT, "lon": LON0 + east_m * M_LON, "hd": hd, "st": st}


# ---------------- breakers near the polyline ----------------
def test_breaker_within_20m_and_along_heading_counts():
    line = east_line()
    hs = [hz("near", 300, 12, 92), hz("far", 500, 30, 90), hz("opposite", 600, 3, 270),
          hz("bump", 700, 0, 90, t="bump_unknown"), hz("skew", 800, 5, 150), hz("near", 300, 12, 92)]
    got = NV.breakers_on_route(line, hs)
    assert [b["id"] for b in got] == ["near"]  # counted once; far, opposite heading, non-breaker, skewed: out
    assert got[0]["at_km"] == pytest.approx(0.3, abs=0.002) and got[0]["off_m"] == pytest.approx(12, abs=0.5)
    assert got[0]["state"] == "confirmed"


def test_breaker_at_20m_edge_and_ordering():
    line = east_line()
    hs = [hz("b2", 800, -19.5, 80), hz("b1", 200, 0, 100), hz("out", 400, 20.6, 90)]
    assert [b["id"] for b in NV.breakers_on_route(line, hs)] == ["b1", "b2"]


def test_breaker_without_heading_counts_when_near():
    assert len(NV.breakers_on_route(east_line(), [hz("x", 100, 5, None)])) == 1


# ---------------- SIMULATED quality field ----------------
def test_quality_golden_values_are_stable_across_processes():
    # golden values: a different process / machine must give the same numbers (no salted hash())
    assert RQ.quality(12.9716, 77.5946) == 5.09
    assert RQ.quality(12.955, 77.685) == 3.16
    assert RQ.quality(12.9352, 77.6245) == 5.13
    assert RQ.quality(13.0, 77.7) == 6.29


def test_quality_range_and_bad_patch():
    vals = [RQ.quality(12.90 + i * 0.01, 77.55 + j * 0.01) for i in range(12) for j in range(16)]
    assert all(0.0 <= v <= 10.0 for v in vals)
    _, plat, plon, _, _ = RQ.BAD_PATCHES[0]
    assert RQ.quality(plat, plon) < RQ.POOR_BELOW
    assert "SIMULATED" in RQ.__doc__


def test_sample_quality_every_50m_and_poor_km():
    line = east_line(1.0)
    half = LON0 + 500 * M_LON
    q = NV.sample_quality(line, lambda lat, lon: 2.0 if lon < half else 8.0)
    assert q["n_samples"] == 20
    assert q["poor_km"] == pytest.approx(0.5, abs=0.001)
    assert q["quality_mean"] == pytest.approx(5.0, abs=0.01)
    assert len(q["poor_stretches"]) == 1 and len(q["poor_stretches"][0]) == 11


# ---------------- scoring and the recommended route ----------------
def test_recommended_is_lowest_score():
    line = east_line(1.0)
    raw = [{"polyline": line, "distance_m": 1000, "duration_s": 300},      # 5 min, 2 breakers -> 7
           {"polyline": line, "distance_m": 1000, "duration_s": 420},      # 7 min -> 7, tie, longer: not picked
           {"polyline": line, "distance_m": 1000, "duration_s": 360}]      # 6 min -> 6 + breakers
    hs = [hz("a", 100, 0, 90), hz("b", 200, 0, 90)]
    out = NV.score_routes(raw, hs, lambda lat, lon: 8.0)
    assert [r["id"] for r in out] == ["A", "B", "C"]
    assert [r["breakers"]["count"] for r in out] == [2, 2, 2]
    assert [r["score"] for r in out] == [7.0, 9.0, 8.0]
    assert [r["recommended"] for r in out] == [True, False, False]
    out2 = NV.score_routes(raw[:2], [], lambda lat, lon: 2.0)  # 1 poor km each: 8 vs 10
    assert out2[0]["recommended"] and out2[0]["poor_km"] == pytest.approx(1.0, abs=0.005)


def test_score_formula():
    assert NV.score_of(10.0, 3, 0.5) == 10.0 + 3 * NV.W_BREAKER_MIN + 0.5 * NV.W_POOR_KM_MIN


# ---------------- the local (SIMULATED) route provider ----------------
def test_local_routes_are_deterministic_and_end_at_the_points():
    a, b = (12.9569, 77.7011), (12.9582, 77.6675)
    r1, r2 = LocalRoutes().routes(a, b, 2), LocalRoutes().routes(a, b, 2)
    assert r1 == r2 and len(r1) == 3 and all(r["geometry"] == "SIMULATED" for r in r1)
    for r in r1:
        assert r["polyline"][0] == [a[1], a[0]] and r["polyline"][-1] == [b[1], b[0]]
        assert r["distance_m"] == pytest.approx(path_m(r["polyline"]))
    assert len(LocalRoutes().routes(a, b, 0)) == 1
    assert path_m(arc(a, b, 0.2)) > path_m(arc(a, b, 0.0))


def test_local_routes_follow_a_recorded_drive(tmp_path):
    ports = fake_ports(tmp_path / "d")
    fixes = [[1_797_600_000_000 + i * 1000, LAT0, LON0 + i * 20 * M_LON, 5, 5.0, 90.0, True, False] for i in range(60)]
    ports.storage.put_bytes("derived/01MA000000000000000000000A/track.json",
                            json.dumps({"fixes": fixes}).encode(), "application/json")
    lr = LocalRoutes(ports.storage)
    out = lr.routes((LAT0 + 50 * M_LAT, LON0), (LAT0, LON0 + 1000 * M_LON), 2)
    assert out[0]["geometry"] == "recorded-drive" and out[0]["drive_id"] == "01MA000000000000000000000A"
    # one speed model for every route: the recorded path's length at the same SIMULATED speed as the arcs
    assert out[0]["duration_s"] == pytest.approx(out[0]["distance_m"] / (18 / 3.6), rel=1e-9)
    assert all(r["duration_s"] == pytest.approx(r["distance_m"] / (18 / 3.6), rel=1e-9) for r in out)
    assert len(out) == 3 and out[1]["geometry"] == "SIMULATED"
    # the reverse direction does not ride the drive backwards
    assert lr.routes((LAT0, LON0 + 1000 * M_LON), (LAT0, LON0), 2)[0]["geometry"] == "SIMULATED"


# ---------------- POST /v1/route ----------------
@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SBA_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SBA_SQLITE_PATH", str(tmp_path / "sba.db"))
    monkeypatch.setenv("SBA_LOGIN_USER", "admin123")
    monkeypatch.setenv("SBA_LOGIN_PASS", "admin123")
    monkeypatch.setenv("SBA_AUTH_SECRET", "unit-test-secret")
    for k in ("SBA_LOGIN_PARAM", "SBA_AUTH_SECRET_PARAM", "AWS_LAMBDA_FUNCTION_NAME", "SBA_PASSCODE_PARAM",
              "SBA_ROUTES", "SBA_WRITE_PASSCODE"):
        monkeypatch.delenv(k, raising=False)
    return fake_ports(tmp_path)


def call(ports, method, path, body=None, headers=None):
    raw = json.dumps(body).encode() if body is not None else b""
    st, _, out = routes.handle(method, path, {}, headers or {}, raw, ports=ports)
    return st, json.loads(out)


def bearer(ports):
    st, out = call(ports, "POST", "/v1/auth/login", {"username": "admin123", "password": "admin123"})
    assert st == 200
    return {"Authorization": f"Bearer {out['token']}"}


def put_track(ports, drive_id, pts, accepted=None):
    """derived/<id>/track.json with 1 Hz fixes at (lat, lon) points; `accepted` = per-fix flags (default all True)."""
    acc = accepted or [True] * len(pts)
    fixes = [[1_797_600_000_000 + i * 1000, la, lo, 5, 5.0, 90.0, ok, False] for i, ((la, lo), ok) in enumerate(zip(pts, acc))]
    ports.storage.put_bytes(f"derived/{drive_id}/track.json", json.dumps({"fixes": fixes}).encode(), "application/json")


def put_pack(ports, hazards, provenance="real"):
    pack = {"schema": "sba.pack/1", "version": "test-v1", "provenance": provenance, "hazards": hazards}
    ports.storage.put_bytes("pub/packs/blr/latest.json", json.dumps(pack).encode(), "application/json")


def test_route_needs_login(env):
    st, out = call(env, "POST", "/v1/route", {"from": {"lat": LAT0, "lon": LON0}, "to": {"lat": LAT0, "lon": 77.69}})
    assert st == 401 and out["error"]["code"] == "auth_required"


def test_route_with_local_provider(env):
    a, b = (LAT0, LON0), (LAT0, LON0 + 2000 * M_LON)
    # one breaker on the nearly straight route A (bow 0.04 of 2 km = 80 m at the middle; put it near the start)
    line_a = LocalRoutes().routes(a, b, 2)[0]["polyline"]
    put_track(env, "01MA000000000000000000000B", [(pt[1], pt[0]) for pt in line_a])  # route A has been driven
    p = line_a[5]
    put_pack(env, [{"id": "hz_1", "t": "breaker", "lat": p[1], "lon": p[0], "hd": 88.0, "st": "confirmed"},
                   {"id": "hz_2", "t": "bump_unknown", "lat": p[1], "lon": p[0], "hd": 88.0, "st": "confirmed"}])
    h = bearer(env)
    st, out = call(env, "POST", "/v1/route", {"from": {"lat": a[0], "lon": a[1]}, "to": {"lat": b[0], "lon": b[1]}}, h)
    assert st == 200, out
    assert out["quality_source"] == "SIMULATED" and out["routes_source"] == "SIMULATED"
    assert out["breakers_source"] == {"pack_version": "test-v1", "provenance": "real", "simulated": False,
                                      "n_breakers_in_pack": 1}
    assert out["coverage"]["n_drives"] == 1 and out["routes_cached"] is False
    rs = out["routes"]
    assert [r["id"] for r in rs] == ["A", "B", "C"] and sum(r["recommended"] for r in rs) == 1
    assert rs[0]["breakers"]["count"] == 1 and rs[0]["breakers"]["positions"][0]["id"] == "hz_1"
    assert rs[0]["mapped_frac"] == 1.0 and rs[0]["breakers"]["scored"] and rs[0]["ranked_by"] == "time+quality+breakers"
    assert rs[1]["mapped_frac"] < 0.5 and not rs[1]["breakers"]["scored"] and rs[1]["score"] == rs[1]["base_score"]
    for r in rs:
        assert set(r) >= {"distance_km", "duration_min", "breakers", "quality_mean", "poor_km", "score", "polyline",
                          "recommended"}
        assert 0 <= r["quality_mean"] <= 10 and r["polyline"][0] == [a[1], a[0]]
    assert NV.pick_recommended(rs)["recommended"]
    # deterministic: the same request gives the same reply (the second one from the cache)
    again = call(env, "POST", "/v1/route", {"from": {"lat": a[0], "lon": a[1]}, "to": {"lat": b[0], "lon": b[1]}}, h)[1]
    assert again["routes_cached"] is True and {**again, "routes_cached": False} == out


def test_route_without_pack_has_zero_breakers(env):
    st, out = call(env, "POST", "/v1/route", {"from": {"lat": LAT0, "lon": LON0}, "to": {"lat": LAT0, "lon": 77.69}},
                   bearer(env))
    assert st == 200 and all(r["breakers"]["count"] == 0 for r in out["routes"])
    assert out["breakers_source"]["pack_version"] is None


@pytest.mark.parametrize("body,code", [
    ({"from": {"lat": LAT0}, "to": {"lat": LAT0, "lon": LON0}}, "bad_point"),
    ({"from": {"lat": 95, "lon": LON0}, "to": {"lat": LAT0, "lon": LON0}}, "bad_point"),
    ({"from": {"lat": LAT0, "lon": LON0}, "to": {"lat": LAT0, "lon": LON0 + 10 * M_LON}}, "too_close"),
    ({"from": {"lat": LAT0, "lon": LON0}, "to": {"lat": 13.9, "lon": LON0}}, "too_far"),
])
def test_route_bad_requests(env, body, code):
    st, out = call(env, "POST", "/v1/route", body, bearer(env))
    assert st == 400 and out["error"]["code"] == code


def test_bad_routes_config_breaks_only_the_route(env, monkeypatch):
    monkeypatch.setenv("SBA_ROUTES", "aws")
    monkeypatch.setenv("AWS_PROFILE", "default")
    p = config.make_ports()  # building the ports never touches the route provider
    assert p.routes is None
    assert call(p, "GET", "/v1/health")[0] == 200
    st, out = call(p, "POST", "/v1/route", {"from": {"lat": LAT0, "lon": LON0}, "to": {"lat": LAT0, "lon": 77.69}},
                   bearer(p))
    assert st == 503 and out["error"]["code"] == "routes_not_configured"


def test_routes_kind_guard(monkeypatch):
    with pytest.raises(ValueError):
        config.make_routes("osrm")
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    monkeypatch.setenv("AWS_PROFILE", "default")
    with pytest.raises(RuntimeError):
        config.make_routes("aws")


# ---------------- drive coverage (mapped_frac) ----------------
def east_fixes(km=1.0, step_m=20.0, north_m=0.0, accepted=None, breaks=()):
    n = int(km * 1000 / step_m)
    acc = accepted or (lambda i: True)
    return [[1_797_600_000_000 + i * 1000, LAT0 + north_m * M_LAT, LON0 + i * step_m * M_LON, 5, 5.0, 90.0, acc(i),
             i in breaks] for i in range(n + 1)]


def grid_of(*fix_lists):
    g = NV.DrivenGrid()
    for f in fix_lists:
        g.add_fixes(f)
    return g


def test_mapped_frac_full_none_and_half():
    g = grid_of(east_fixes(1.0))
    assert NV.mapped_frac(east_line(1.0), g.is_driven) == 1.0
    north = [[p[0], LAT0 + 100 * M_LAT] for p in east_line(1.0)]  # a parallel road 100 m away: not driven
    assert NV.mapped_frac(north, g.is_driven) == 0.0
    g2 = grid_of(east_fixes(0.5))
    assert NV.mapped_frac(east_line(1.0), g2.is_driven) == pytest.approx(0.5, abs=0.06)
    assert NV.mapped_frac(east_line(1.0), NV.DrivenGrid().is_driven) == 0.0  # no drives at all


def test_driven_within_30m_only():
    g = grid_of(east_fixes(1.0))
    assert g.is_driven(LAT0 + 28 * M_LAT, LON0 + 500 * M_LON)
    assert not g.is_driven(LAT0 + 33 * M_LAT, LON0 + 500 * M_LON)


def test_rejected_fixes_and_segment_breaks_are_not_driven():
    # fixes 20..30 rejected (accepted = False): the stretch 400-600 m is not driven, nor joined across
    g = grid_of(east_fixes(1.0, accepted=lambda i: not (20 <= i <= 30)))
    assert not g.is_driven(LAT0, LON0 + 500 * M_LON)
    assert g.is_driven(LAT0, LON0 + 300 * M_LON) and g.is_driven(LAT0, LON0 + 700 * M_LON)
    # fixes 200 m apart with a seg break: the gap between them is not filled
    sparse = east_fixes(1.0, step_m=200.0, breaks=(3,))
    g2 = grid_of(sparse)
    assert not g2.is_driven(LAT0, LON0 + 500 * M_LON)
    assert NV.track_segments(sparse) and len(NV.track_segments(sparse)) == 2


def test_breakers_only_on_the_driven_part():
    g = grid_of(east_fixes(0.5))
    hs = [hz("on_driven", 200, 0, 90), hz("on_undriven", 800, 0, 90)]
    got = NV.breakers_on_route(east_line(1.0), hs, is_driven=g.is_driven)
    assert [b["id"] for b in got] == ["on_driven"]


# ---------------- ranking with undriven routes ----------------
def raw_route(line, minutes):
    return {"polyline": line, "distance_m": 1000, "duration_s": minutes * 60}


def test_undriven_route_does_not_win_on_breaker_count():
    driven, undriven = east_line(1.0), [[p[0], LAT0 + 200 * M_LAT] for p in east_line(1.0)]
    g = grid_of(east_fixes(1.0))
    hs = [hz(f"b{i}", 100 + i * 100, 0, 90) for i in range(5)]  # 5 breakers on the driven road
    # driven 10 min + 5 breakers = 15; undriven 12 min: a free 0 breakers would make it win 12 < 15. It must not.
    out = NV.score_routes([raw_route(driven, 10), raw_route(undriven, 12)], hs, lambda la, lo: 8.0,
                          is_driven=g.is_driven)
    assert out[0]["mapped_frac"] == 1.0 and out[0]["breakers"]["count"] == 5 and out[0]["score"] == 15.0
    assert out[1]["mapped_frac"] == 0.0 and not out[1]["breakers"]["scored"] and out[1]["ranked_by"] == "time+quality"
    assert out[1]["score"] == out[1]["base_score"] == 12.0
    assert [r["recommended"] for r in out] == [True, False]


def test_undriven_route_wins_only_when_time_and_quality_beat_every_driven_route():
    d1, d2 = east_line(1.0), [[p[0], LAT0 - 60 * M_LAT] for p in east_line(1.0)]
    u = [[p[0], LAT0 + 200 * M_LAT] for p in east_line(1.0)]
    g = grid_of(east_fixes(1.0), east_fixes(1.0, north_m=-60))
    hs = [hz(f"b{i}", 100 + i * 100, 0, 90) for i in range(5)]  # on d1 only
    q = lambda la, lo: 8.0  # noqa: E731
    # the cycle case: d1 base 20 (+5 breakers = 25), d2 base 23 (0 breakers), u base 22. u > d1's base: d2 wins.
    out = NV.score_routes([raw_route(d1, 20), raw_route(d2, 23), raw_route(u, 22)], hs, q, is_driven=g.is_driven)
    assert [r["recommended"] for r in out] == [False, True, False]
    # u faster than every driven route on time + quality: u wins, ranked on time + quality only
    out = NV.score_routes([raw_route(d1, 20), raw_route(d2, 23), raw_route(u, 19)], hs, q, is_driven=g.is_driven)
    assert [r["recommended"] for r in out] == [False, False, True]
    # no driven route at all: the lowest time + quality
    out = NV.score_routes([raw_route(u, 19), raw_route(u, 18)], hs, q, is_driven=NV.DrivenGrid().is_driven)
    assert [r["recommended"] for r in out] == [False, True] and all(not r["breakers"]["scored"] for r in out)


def test_local_routes_drop_rejected_fixes(tmp_path):
    ports = fake_ports(tmp_path / "d")
    fixes = [[1_797_600_000_000 + i * 1000, LAT0, LON0 + i * 20 * M_LON, 5, 5.0, 90.0, True, False] for i in range(60)]
    for i in range(20, 30):  # rejected fixes far off the road
        fixes[i][1] = LAT0 + 500 * M_LAT
        fixes[i][6] = False
    ports.storage.put_bytes("derived/01MA000000000000000000000A/track.json",
                            json.dumps({"fixes": fixes}).encode(), "application/json")
    out = LocalRoutes(ports.storage).routes((LAT0, LON0), (LAT0, LON0 + 1000 * M_LON), 2)
    assert out[0]["geometry"] == "recorded-drive"
    assert all(abs(p[1] - LAT0) < 1e-9 for p in out[0]["polyline"])


# ---------------- provenance, cache, rate limit ----------------
def route_body(a=(LAT0, LON0), b=(LAT0, LON0 + 2000 * M_LON)):
    return {"from": {"lat": a[0], "lon": a[1]}, "to": {"lat": b[0], "lon": b[1]}}


def test_simulated_pack_is_flagged(env):
    put_pack(env, [], provenance="SIMULATED")
    st, out = call(env, "POST", "/v1/route", route_body(), bearer(env))
    assert st == 200 and out["breakers_source"]["simulated"] is True
    assert out["breakers_source"]["provenance"] == "SIMULATED"


class CountingRoutes(LocalRoutes):
    def __init__(self):
        super().__init__()
        self.n = 0

    def routes(self, origin, dest, max_alternatives=2):
        self.n += 1
        return super().routes(origin, dest, max_alternatives)


def test_route_cache_reuses_the_provider_answer_within_50m_and_ttl(env, monkeypatch):
    env.routes = spy = CountingRoutes()
    h = bearer(env)
    clock = [1_800_000_000_000]
    monkeypatch.setattr(routes, "_now_ms", lambda: clock[0])
    assert call(env, "POST", "/v1/route", route_body(), h)[1]["routes_cached"] is False
    near = route_body((LAT0 + 10 * M_LAT, LON0 + 5 * M_LON), (LAT0, LON0 + 2010 * M_LON))
    st, out = call(env, "POST", "/v1/route", near, h)
    assert st == 200 and out["routes_cached"] is True and spy.n == 1
    assert out["from"]["lat"] == pytest.approx(LAT0 + 10 * M_LAT)  # the reply echoes the request's own points
    assert call(env, "POST", "/v1/route", route_body((LAT0 + 300 * M_LAT, LON0)), h)[1]["routes_cached"] is False
    assert spy.n == 2
    clock[0] += routes.ROUTE_CACHE_TTL_S * 1000 + 1  # expired: the provider is asked again
    assert call(env, "POST", "/v1/route", route_body(), h)[1]["routes_cached"] is False and spy.n == 3


def test_route_rate_limit_429_per_token(env, monkeypatch):
    monkeypatch.setattr(routes, "ROUTE_CALLS_PER_HOUR", 3)
    clock = [1_800_000_000_000]
    monkeypatch.setattr(routes, "_now_ms", lambda: clock[0])
    h = bearer(env)
    for _ in range(3):
        assert call(env, "POST", "/v1/route", route_body(), h)[0] == 200
    st, hdrs, raw = routes.handle("POST", "/v1/route", {}, h, json.dumps(route_body()).encode(), ports=env)
    out = json.loads(raw)
    assert st == 429 and out["error"]["code"] == "rate_limited" and int(hdrs["retry-after"]) > 0
    clock[0] += 1000
    other = bearer(env)  # another login token has its own budget
    if other != h:
        assert call(env, "POST", "/v1/route", route_body(), other)[0] == 200
    clock[0] += 3_600_000  # an hour later the first token may call again
    assert call(env, "POST", "/v1/route", route_body(), h)[0] == 200


def test_route_rate_limit_per_ip_with_passcode(env, monkeypatch):
    monkeypatch.setenv("SBA_WRITE_PASSCODE", "pc-123")
    monkeypatch.setattr(routes, "ROUTE_CALLS_PER_HOUR", 2)
    ip1 = {"x-sba-passcode": "pc-123", routes.CLIENT_IP_HEADER: "10.0.0.1"}
    ip2 = {"x-sba-passcode": "pc-123", routes.CLIENT_IP_HEADER: "10.0.0.2"}
    assert [call(env, "POST", "/v1/route", route_body(), ip1)[0] for _ in range(3)] == [200, 200, 429]
    assert call(env, "POST", "/v1/route", route_body(), ip2)[0] == 200


def test_lambda_shim_sets_client_ip_from_the_connection(monkeypatch):
    from sba.api import lambda_http

    seen = {}
    monkeypatch.setattr(routes, "handle", lambda m, p, q, h, b: (seen.update(h), (200, {}, b"{}"))[1])
    lambda_http.handler({"requestContext": {"http": {"method": "GET", "sourceIp": "1.2.3.4"}}, "rawPath": "/v1/health",
                         "headers": {routes.CLIENT_IP_HEADER: "spoofed"}})
    assert seen[routes.CLIENT_IP_HEADER] == "1.2.3.4"
