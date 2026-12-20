"""GET /v1/metrics (docs/CONTRACTS.md §16): pure compute + the route's auth and store reads, on the local adapters."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline_helpers import fake_ports  # noqa: E402

from sba.api import routes  # noqa: E402
from sba.core import metrics as MT  # noqa: E402
from sba.core.detect import ml as ML  # noqa: E402
from sba.core.model import drive_key, run_key  # noqa: E402

T0 = 1_797_530_000_000


def drive(did, status, km=None, minutes=10.0, provenance="real"):
    pk, sk = drive_key(did)
    it = {"pk": pk, "sk": sk, "drive_id": did, "device_id": "dev1", "started_at": T0,
          "ended_at": T0 + int(minutes * 60000), "status": status, "provenance": provenance}
    if km is not None:
        it["listing"] = {"km": km, "n_detections": None}
    return it


def run(rid, status):
    pk, sk = run_key(rid)
    return {"pk": pk, "sk": sk, "run_id": rid, "drive_id": rid.split("-")[0], "status": status}


PACK = {"version": "v1", "provenance": "real", "generated_at": "2026-12-20T00:00:00Z",
        "hazards": [{"id": "a", "t": "breaker", "st": "confirmed"}, {"id": "b", "t": "breaker", "st": "unconfirmed"}, {"id": "d", "t": "breaker", "st": "candidate"},
                    {"id": "c", "t": "pothole", "st": "confirmed"}]}


def test_compute_counts_real_apart_from_simulated():
    items = [drive("A", "done", km=3.5, minutes=30), drive("B", "done", minutes=6), drive("C", "failed", minutes=12),
             drive("D", "uploading", minutes=0), drive("S", "done", km=9.0, minutes=60, provenance="SIMULATED")]
    runs = [run("A-a1", "SUCCEEDED"), run("B-a1", "SUCCEEDED"), run("C-a1", "FAILED"), run("C-a2", "RUNNING")]
    out = MT.compute(items, runs, PACK, {"evaluation": {"rule": {}, "model": {}}, "version": "v"})
    d = out["drives"]
    assert d == {"drives": 4, "drives_processed": 2, "drives_failed": 1, "km": 3.5, "km_missing": 1, "hours": 0.8}
    assert out["simulated_drives"]["km"] == 9.0 and out["simulated_drives"]["drives"] == 1
    assert out["pipeline_runs"] == {"succeeded": 2, "failed": 1, "running": 1, "other": 0, "total": 4}
    assert out["map"]["breakers"] == 2 and out["map"]["breakers_all"] == 3 and out["map"]["hazards"] == 4
    assert out["map"]["breakers_by_state"] == {"confirmed": 1, "unconfirmed": 1, "candidate": 1}
    assert out["evaluation"]["model_version"] == "v"


def test_compute_without_pack_or_model_gives_nulls():
    out = MT.compute([], [], None, None)
    assert out["map"] is None and out["evaluation"] is None and out["drives"]["drives"] == 0


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SBA_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SBA_SQLITE_PATH", str(tmp_path / "sba.db"))
    monkeypatch.setenv("SBA_WRITE_PASSCODE", "test-pass")
    monkeypatch.setenv("SBA_AUTH_SECRET", "unit-test-secret")
    for k in ("SBA_LOGIN_PARAM", "SBA_AUTH_SECRET_PARAM", "AWS_LAMBDA_FUNCTION_NAME", "SBA_PASSCODE_PARAM",
              "SBA_LOGIN_USERS", "SBA_LOGIN_USER", "SBA_LOGIN_PASS"):
        monkeypatch.delenv(k, raising=False)
    return fake_ports(tmp_path)


def call(ports, path, headers=None, method="GET", body=b""):
    st, _, out = routes.handle(method, path, {}, headers or {}, body, ports=ports)
    return st, json.loads(out)


def token(ports, u):
    st, out = call(ports, "/v1/auth/login", method="POST", body=json.dumps({"username": u, "password": u}).encode())
    assert st == 200
    return {"Authorization": f"Bearer {out['token']}"}


def test_route_needs_a_login_and_serves_user_and_admin(env):
    env.store.put(drive("01AAAAAAAAAAAAAAAAAAAAAAAA", "done", km=2.25, minutes=15))
    env.store.put(run("01AAAAAAAAAAAAAAAAAAAAAAAA-a1", "SUCCEEDED"))
    env.storage.put_bytes("pub/packs/blr/latest.json", json.dumps(PACK).encode(), "application/json")
    assert call(env, "/v1/metrics")[0] == 401
    for u in ("user123", "admin123"):
        st, out = call(env, "/v1/metrics", token(env, u))
        assert st == 200
        assert out["drives"]["km"] == 2.25 and out["drives"]["hours"] == 0.25
        assert out["pipeline_runs"]["succeeded"] == 1 and out["map"]["breakers"] == 2
        assert out["evaluation"] == {**ML.load_model()["evaluation"], "model_version": ML.load_model()["version"],
                                     "trained_on": ML.load_model()["trained_on"], "created": "2026-12-20"}
    assert call(env, "/v1/metrics", method="POST")[0] == 405


def test_route_without_pack_is_200_with_null_map(env):
    st, out = call(env, "/v1/metrics", {"x-sba-passcode": "test-pass"})
    assert st == 200 and out["map"] is None and out["drives"]["drives"] == 0


def test_route_fills_missing_listing_once_from_the_track(env):
    did = "01BBBBBBBBBBBBBBBBBBBBBBBB"
    env.store.put(drive(did, "done", minutes=5))  # processed before the merge step wrote `listing`
    fixes = [[T0, 12.9, 77.6, 5, 10, 0, True, False], [T0 + 1000, 12.91, 77.6, 5, 10, 0, True, False]]
    env.storage.put_bytes(f"derived/{did}/track.json", json.dumps({"fixes": fixes}).encode(), "application/json")
    st, out = call(env, "/v1/metrics", {"x-sba-passcode": "test-pass"})
    assert st == 200 and out["drives"]["km_missing"] == 0 and 1.0 < out["drives"]["km"] < 1.2
    assert isinstance(env.store.get(*drive_key(did)).get("listing"), dict)  # cached on the Drive item


def test_breakers_mapped_decay_to_now_like_the_road_map():
    """Same rule as web/src/lib/trust.ts stateAt + roadmap.ts: s decays from tl with half-life H, then speak/chime."""
    day = 86_400_000
    pack = {"thresholds": {"speak": 1.5, "chime": 0.5}, "hazards": [
        {"id": "a", "t": "breaker", "st": "confirmed", "s": 2.0, "tl": T0, "H": 120.0, "ec": True},
        {"id": "b", "t": "breaker", "st": "unconfirmed", "s": 1.0, "tl": T0, "H": 120.0, "ec": False},
        {"id": "c", "t": "breaker", "st": "confirmed", "s": 1.6, "tl": T0, "H": 120.0, "ec": True}]}
    at_build = MT.compute([], [], pack, None, now_ms=T0)["map"]
    assert at_build["breakers"] == 3 and at_build["breakers_by_state"] == {"confirmed": 2, "unconfirmed": 1}
    later = MT.compute([], [], pack, None, now_ms=T0 + 120 * day)["map"]  # one half-life: 1.0, 0.5, 0.8
    assert later["breakers_by_state"] == {"fading": 2, "unconfirmed": 1} and later["breakers"] == 3
    much_later = MT.compute([], [], pack, None, now_ms=T0 + 360 * day)["map"]  # 0.25, 0.125, 0.2
    assert much_later["breakers"] == 0 and much_later["breakers_by_state"] == {"candidate": 3}
    assert MT.compute([], [], pack, None, now_ms=T0 - day)["map"]["breakers"] == 3  # dt clamped at 0
