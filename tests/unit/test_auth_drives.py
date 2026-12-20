"""Login, bearer tokens, the drives list/detail and the packs route (docs/CONTRACTS.md §14), on local ports."""
import gzip
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fake_drives import drive_id_for, straight_drive  # noqa: E402
from pipeline_helpers import fake_detect_drive, fake_ports, ingest, process  # noqa: E402

from sba.api import auth as A  # noqa: E402
from sba.api import routes  # noqa: E402
from sba.core import drives as DV  # noqa: E402
from sba.pipeline import steps as S  # noqa: E402

T0 = 1_797_530_000_000
PW = {"x-sba-passcode": "test-pass"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SBA_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SBA_SQLITE_PATH", str(tmp_path / "sba.db"))
    monkeypatch.setenv("SBA_WRITE_PASSCODE", "test-pass")
    monkeypatch.setenv("SBA_LOGIN_USER", "admin123")
    monkeypatch.setenv("SBA_LOGIN_PASS", "admin123")
    monkeypatch.setenv("SBA_AUTH_SECRET", "unit-test-secret")
    for k in ("SBA_LOGIN_PARAM", "SBA_AUTH_SECRET_PARAM", "AWS_LAMBDA_FUNCTION_NAME", "SBA_PASSCODE_PARAM",
              "SBA_LOGIN_USERS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(S, "DETECTOR_OVERRIDE", fake_detect_drive)
    ports = fake_ports(tmp_path)
    return ports


def call(ports, method, path, body=None, headers=None, query=None):
    raw = json.dumps(body).encode() if body is not None and not isinstance(body, bytes) else (body or b"")
    st, hdrs, out = routes.handle(method, path, query or {}, headers or {}, raw, ports=ports)
    try:
        return st, json.loads(out), hdrs
    except ValueError:
        return st, out, hdrs


def login(ports, u="admin123", p="admin123"):
    return call(ports, "POST", "/v1/auth/login", {"username": u, "password": p})


def bearer(ports):
    st, out, _ = login(ports)
    assert st == 200
    return {"Authorization": f"Bearer {out['token']}"}


# ---------------- login + tokens ----------------
def test_login_ok_and_401(env):
    st, out, _ = login(env)
    assert st == 200 and out["user"] == "admin123" and out["token"].count(".") == 1
    assert out["expires_at_ms"] - A.TOKEN_TTL_MS > 0
    assert A.verify_token(out["token"]) == "admin123"
    for u, p in (("admin123", "nope"), ("admin", "admin123"), ("", ""), (None, None)):
        st, out, _ = login(env, u, p)
        assert st == 401 and out["error"]["code"] == "bad_login"
    assert call(env, "POST", "/v1/auth/login", b"not json")[0] == 400
    assert call(env, "GET", "/v1/auth/login")[0] == 405


def test_login_reads_env_credentials(env, monkeypatch):
    monkeypatch.setenv("SBA_LOGIN_USER", "someone")
    monkeypatch.setenv("SBA_LOGIN_PASS", "s3cret")
    assert login(env)[0] == 401
    assert login(env, "someone", "s3cret")[0] == 200


def test_lambda_without_params_refuses_login(env, monkeypatch):
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "sba-api")  # inside Lambda: no admin123 default, no random secret
    st, out, _ = login(env)
    assert st == 503 and out["error"]["code"] == "auth_not_configured"


def test_token_expiry_and_tamper(env):
    tok, exp = A.make_token("admin123", now_ms=T0)
    assert A.verify_token(tok, now_ms=T0 + 1) == "admin123"
    assert exp == T0 + 30 * 24 * 3600 * 1000
    assert A.verify_token(tok, now_ms=exp) is None  # expired at exp
    seg, sig = tok.split(".")
    forged_seg = A._b64e(json.dumps({"u": "admin123", "exp": exp + 10**12}).encode())
    bad = [f"{forged_seg}.{sig}", f"{seg}.{sig[:-2]}AA", f"{seg}.", f".{sig}", seg, f"{seg}.{sig}.x", "", "é.é",
           f"{A._b64e(b'not json')}.{A._sign(A._b64e(b'not json'))}",
           f"{A._b64e(b'[1]')}.{A._sign(A._b64e(b'[1]'))}", None, 123]
    for t in bad:
        assert A.verify_token(t, now_ms=T0 + 1) is None, t
    # a different secret invalidates every token
    import os
    os.environ["SBA_AUTH_SECRET"] = "another"
    try:
        assert A.verify_token(tok, now_ms=T0 + 1) is None
    finally:
        os.environ["SBA_AUTH_SECRET"] = "unit-test-secret"


def test_expired_token_gets_401_over_http(env):
    tok, _ = A.make_token("admin123", now_ms=1000)
    st, out, _ = call(env, "GET", "/v1/drives", headers={"authorization": f"Bearer {tok}"})
    assert st == 401 and out["error"]["code"] == "auth_required"
    st, _, _ = call(env, "GET", "/v1/drives", headers={"authorization": "Bearer garbage"})
    assert st == 401
    st, _, _ = call(env, "GET", "/v1/drives", headers={"authorization": "Basic abc"})
    assert st == 401


# ---------------- auth on reads and writes ----------------
def test_auth_required_on_drive_reads(env):
    d = straight_drive(T0, tag=1)
    ingest(env, *d)
    did = d[0]["drive_id"]
    for path in ("/v1/drives", f"/v1/drives/{did}"):
        st, out, _ = call(env, "GET", path)
        assert st == 401 and out["error"]["code"] == "auth_required"
        assert call(env, "GET", path, headers={"x-sba-passcode": "wrong"})[0] == 401
        assert call(env, "GET", path, headers=bearer(env))[0] == 200
        assert call(env, "GET", path, headers=PW)[0] == 200  # the uploader polls with the passcode
    # health, hazards, config stay public
    assert call(env, "GET", "/v1/health")[0] == 200
    assert call(env, "GET", "/v1/hazards")[0] == 200


def test_writes_accept_token_or_passcode(env, monkeypatch):
    def put(did, headers):
        return call(env, "PUT", f"/v1/drives/{did}", {"schema": "sba.drive/1", "drive_id": did}, headers)

    a, b, c = (drive_id_for(T0, t) for t in (11, 12, 13))
    assert put(a, PW)[0] == 201
    assert put(b, bearer(env))[0] == 201
    st, out, _ = put(c, {})
    assert st == 401 and out["error"]["code"] == "bad_passcode"
    assert put(c, {"authorization": "Bearer nope"})[0] == 401
    # no passcode configured: the token still works, nothing else does
    monkeypatch.setenv("SBA_WRITE_PASSCODE", "")
    assert put(c, PW)[0] == 403
    assert put(c, bearer(env))[0] == 201
    st, out, _ = call(env, "POST", f"/v1/drives/{c}/chunks/0/url", {}, bearer(env))
    assert st == 200 and out["url"].endswith(f"raw/{c}/chunk-00000.json.gz")


# ---------------- list ----------------
def _put_drive(ports, tag, t0, **extra):
    drive, track, imu50, dets = straight_drive(t0, tag=tag)
    drive.update(extra)
    ingest(ports, drive, track, imu50, dets)
    return drive["drive_id"], drive


def test_list_filters_and_devices(env):
    a, _ = _put_drive(env, 1, T0, device_id="d_me", device_name="Pixel 7", stage="survey",
                      passenger_labels=[{"t_mono_ms": 5000, "type": "breaker"}, {"t_mono_ms": 9000, "type": "pothole"},
                                        {"t_mono_ms": 12000, "type": "road_bad"}])
    b, _ = _put_drive(env, 2, T0 + 3_600_000, device_id="d_me", device_name="Pixel 7 (car)", stage="warn")
    c, _ = _put_drive(env, 3, T0 + 7_200_000, device_id="d_mate", device_name=None, stage="map",
                      client_log=[{"type": "live_event", "t_mono_ms": 3000, "t_epoch_ms": T0 + 7_200_009,
                                   "kind": "breaker", "grade": 2, "notable": True, "lat": None, "lon": None},
                                  {"type": "page_hidden", "t_mono_ms": 1, "t_epoch_ms": 1}])
    h = bearer(env)
    st, out, _ = call(env, "GET", "/v1/drives", headers=h)
    assert st == 200
    assert [r["drive_id"] for r in out["drives"]] == [c, b, a]  # newest first
    by = {r["drive_id"]: r for r in out["drives"]}
    assert by[a]["n_labels"] == {"breaker": 1, "pothole": 1, "road_good": 0, "road_bad": 1}
    assert by[c]["n_live_events"] == 1 and by[a]["n_live_events"] == 0
    assert by[a]["vehicle"] == "car" and by[a]["mount"] == "rigid" and by[a]["simulated"] is True
    assert by[a]["status"] == "uploaded" and by[a]["n_detections"] is None and by[a]["km"] is None
    assert by[a]["minutes"] == round((by[a]["ended_at"] - by[a]["started_at"]) / 60000, 2)
    assert set(by[a]) == {"drive_id", "device_id", "device_name", "stage", "vehicle", "mount", "started_at",
                          "ended_at", "minutes", "km", "n_labels", "n_live_events", "n_detections", "status",
                          "simulated"}
    devs = {d["device_id"]: d for d in out["devices"]}
    assert devs["d_me"] == {"device_id": "d_me", "device_name": "Pixel 7 (car)", "n_drives": 2}  # latest name
    assert devs["d_mate"] == {"device_id": "d_mate", "device_name": None, "n_drives": 1}

    q = lambda **kw: [r["drive_id"] for r in call(env, "GET", "/v1/drives", headers=h, query=kw)[1]["drives"]]  # noqa
    assert q(device_id="d_me") == [b, a]
    assert q(device_id="d_mate") == [c]
    assert q(stage="survey") == [a]
    assert q(stage="warn", device_id="d_me") == [b]
    assert q(stage="map", device_id="d_me") == []
    assert q(limit="1") == [c]
    assert call(env, "GET", "/v1/drives", headers=h, query={"stage": "nope"})[0] == 400
    assert call(env, "GET", "/v1/drives", headers=h, query={"limit": "x"})[0] == 400


def test_legacy_drives_without_stage_or_device_name(env):
    a, _ = _put_drive(env, 4, T0, passenger_labels=[{"t_mono_ms": 1000, "type": "breaker"}])
    b, _ = _put_drive(env, 5, T0 + 1000)  # passenger_labels == [] (the phone always writes the key)
    c, _ = _put_drive(env, 6, T0 + 2000, stage="bogus", device_name=42)  # unknown values normalised at read
    out = call(env, "GET", "/v1/drives", headers=bearer(env))[1]
    by = {r["drive_id"]: r for r in out["drives"]}
    assert by[a]["stage"] == "survey" and by[a]["device_name"] is None
    assert by[b]["stage"] == "map" and by[b]["device_name"] is None
    assert by[c]["stage"] == "map" and by[c]["device_name"] is None
    assert DV.stage_of({}) == "map"


def test_put_drive_keeps_stage_and_device_name(env):
    did = drive_id_for(T0, 21)
    rec = {"schema": "sba.drive/1", "drive_id": did, "device_id": "d_x", "stage": "warn", "device_name": "Moto G",
           "started_at": T0, "listing": {"km": 999}}
    assert call(env, "PUT", f"/v1/drives/{did}", rec, PW)[0] == 201
    raw = json.loads(env.storage.get_bytes(f"raw/{did}/drive.json"))
    assert raw["stage"] == "warn" and raw["device_name"] == "Moto G" and "listing" not in raw
    row = call(env, "GET", "/v1/drives", headers=PW)[1]["drives"][0]
    assert row["stage"] == "warn" and row["device_name"] == "Moto G" and row["status"] == "uploading"
    assert row["km"] is None  # a client cannot set the server-computed listing


def test_processed_drive_gets_km_and_counts(env):
    a, _ = _put_drive(env, 7, T0)
    process(env, a)
    it = env.store.get(f"DRIVE#{a}", "META")
    assert it["status"] == "done" and it["listing"]["n_detections"]["breaker"] == 1
    row = call(env, "GET", "/v1/drives", headers=PW)[1]["drives"][0]
    assert row["status"] == "processed"
    assert row["n_detections"] == {"breaker": 1, "bump_unknown": 0, "rough_stretch": 0, "rumble": 0, "bump": 0}
    # straight_drive: fixes 8 m apart -> (n_fix - 1) * 8 m
    track = json.loads(env.storage.get_bytes(S.derived_key(a, "track.json")))
    assert row["km"] == pytest.approx((len(track["fixes"]) - 1) * 8 / 1000, abs=1e-3)


def test_lazy_listing_for_drives_processed_before_merge_wrote_it(env):
    a, _ = _put_drive(env, 8, T0)
    process(env, a)
    env.store.update(f"DRIVE#{a}", "META", set_={"listing": None})
    row = call(env, "GET", "/v1/drives", headers=PW)[1]["drives"][0]
    assert row["n_detections"]["breaker"] == 1 and row["km"] is not None
    assert env.store.get(f"DRIVE#{a}", "META")["listing"]["n_detections"]["breaker"] == 1  # cached


# ---------------- detail ----------------
def test_drive_detail_shape_and_fill(env):
    did = drive_id_for(T0, 31)
    n = 3000  # more fixes than the 2000-point cap
    fixes = [[T0 + i * 1000, 12.9 + i * 1e-5, 77.6, 5.0, 10.0, 90.0, True, False] for i in range(n)]
    track = {"schema": "sba.track/1", "drive_id": did, "fixes": fixes}
    dets = [{"t_ms": T0 + 100_000, "class": "breaker", "lat": 12.901, "lon": 77.6, "features": {"jolt_peak": 4.2, "hit_len_m": 1.9, "hf_frac": 0.06}}]
    drive = {"schema": "sba.drive/1", "drive_id": did, "device_id": "d_me", "provenance": "real",
             "vehicle": {"class": "auto"}, "mount": "seat", "started_at": T0, "ended_at": T0 + n * 1000,
             "clock_pairs": [[T0, 0.0], [T0 + 2_000_000, 2_000_000.0]], "n_chunks": 1, "stage": "survey",
             "passenger_labels": [{"t_mono_ms": 50_000.0, "type": "breaker"},             # -> fix 50
                                  {"t_mono_ms": 60_400.0, "type": "pothole", "lat": 1.0, "lon": 2.0},  # stored wins
                                  {"t_mono_ms": 10_000_000.0, "type": "road_end"}],       # no fix within 3 s
             "client_log": [{"type": "live_event", "t_mono_ms": 70_000.0, "t_epoch_ms": T0 + 99_999_999,
                             "kind": "breaker", "grade": 2, "notable": True, "lat": None, "lon": None}]}
    env.storage.put_bytes(f"raw/{did}/drive.json", json.dumps(drive).encode(), "application/json")
    env.storage.put_bytes(S.derived_key(did, "track.json"), json.dumps(track).encode(), "application/json")
    env.storage.put_bytes(S.derived_key(did, "detections.json"), json.dumps(dets).encode(), "application/json")
    env.store.put({"pk": f"DRIVE#{did}", "sk": "META", **drive, "status": "done"})

    st, out, _ = call(env, "GET", f"/v1/drives/{did}", headers=bearer(env))
    assert st == 200
    assert out["drive"]["drive_id"] == did and out["drive"]["status"] == "processed"
    assert out["drive"]["stage"] == "survey" and out["drive"]["simulated"] is False
    assert len(out["track"]) == 2000
    assert out["track"][0] == [0.0, 12.9, 77.6, 36.0]  # t_s from started_at, speed 10 m/s = 36 km/h
    assert out["track"][-1][0] == (n - 1) * 1.0
    labels = out["labels"]
    assert labels[0] == {"t_s": 50.0, "type": "breaker", "lat": round(12.9 + 50 * 1e-5, 7), "lon": 77.6}
    assert labels[1] == {"t_s": 60.4, "type": "pothole", "lat": 1.0, "lon": 2.0}
    assert labels[2]["lat"] is None and labels[2]["lon"] is None and labels[2]["t_s"] == 10_000.0
    ev = out["live_events"][0]
    # the event's own t_mono_ms (through the clock fit) wins over the log entry's t_epoch_ms
    assert ev == {"t_s": 70.0, "kind": "breaker", "grade": 2, "notable": True,
                  "lat": round(12.9 + 70 * 1e-5, 7), "lon": 77.6,
                  "hit_len_m": None, "hf_frac": None}
    assert out["detections"] == [{"t_s": 100.0, "class": "breaker", "lat": 12.901, "lon": 77.6, "jolt_peak": 4.2,
                                  "hit_len_m": 1.9, "hf_frac": 0.06, "ml_p": None, "ml_version": None}]
    # legacy fields the phone's uploader reads
    assert out["status"] == "done" and "summary" in out and out["drive_id"] == did


def test_drive_detail_unprocessed_uses_raw_chunk_gps(env):
    did = drive_id_for(T0, 32)
    drive = {"schema": "sba.drive/1", "drive_id": did, "device_id": "d", "started_at": T0, "n_chunks": 1,
             "clock_pairs": [], "passenger_labels": [{"t_mono_ms": 1.0, "type": "breaker"}]}
    chunk = {"schema": "sba.chunk/1", "drive_id": did, "seq": 0, "imu": {},
             "gps": {"t_epoch_ms": [T0 + 1000, T0 + 2000, T0 + 3000], "lat": [12.0, None, 12.2],
                     "lon": [77.0, 77.1, 77.2], "speed_mps": [1.0, 2.0, None]}}
    env.storage.put_bytes(f"raw/{did}/drive.json", json.dumps(drive).encode(), "application/json")
    env.storage.put_bytes(S.chunk_key(did, 0), gzip.compress(json.dumps(chunk).encode()), "application/gzip")
    env.store.put({"pk": f"DRIVE#{did}", "sk": "META", **drive, "status": "uploading"})
    # the uploader's status poll never reads the raw chunks; the drive-detail page asks with ?track=raw
    assert call(env, "GET", f"/v1/drives/{did}", headers=PW)[1]["track"] == []
    out = call(env, "GET", f"/v1/drives/{did}", headers=PW, query={"track": "raw"})[1]
    assert out["track"] == [[1.0, 12.0, 77.0, 3.6], [3.0, 12.2, 77.2, None]]
    assert out["detections"] == [] and out["drive"]["status"] == "uploading"
    assert out["labels"] == [{"t_s": None, "type": "breaker", "lat": None, "lon": None}]  # no clock pairs
    assert call(env, "GET", f"/v1/drives/{drive_id_for(T0, 33)}", headers=PW)[0] == 404


def test_drive_item_drops_growing_arrays(env):
    """client_log / passenger_labels / clock_pairs stay in raw drive.json; the item keeps counts (DynamoDB 400 KB)."""
    did = drive_id_for(T0, 34)
    log = [{"type": "live_event", "t_mono_ms": 1000 * i, "kind": "breaker", "notable": True, "lat": 12.0, "lon": 77.0}
           for i in range(3)] + [{"type": "page_hidden", "t_mono_ms": 1}]
    rec = {"schema": "sba.drive/1", "drive_id": did, "device_id": "d", "started_at": T0, "clock_pairs": [[T0, 0]],
           "passenger_labels": [{"t_mono_ms": 5, "type": "pothole"}], "client_log": log}
    assert call(env, "PUT", f"/v1/drives/{did}", rec, PW)[0] == 201
    it = env.store.get(f"DRIVE#{did}", "META")
    assert not any(it.get(k) for k in ("client_log", "passenger_labels", "clock_pairs"))
    assert it["counts"]["n_live_events"] == 3 and it["counts"]["n_labels"]["pothole"] == 1
    assert json.loads(env.storage.get_bytes(f"raw/{did}/drive.json"))["client_log"] == log
    row = call(env, "GET", "/v1/drives", headers=PW)[1]["drives"][0]
    assert row["stage"] == "survey" and row["n_live_events"] == 3 and row["n_labels"]["pothole"] == 1
    det = call(env, "GET", f"/v1/drives/{did}", headers=PW)[1]
    assert len(det["live_events"]) == 3 and det["labels"][0]["type"] == "pothole"
    v = it["version"]
    assert call(env, "PUT", f"/v1/drives/{did}", rec, PW)[0] == 200
    assert env.store.get(f"DRIVE#{did}", "META")["version"] == v  # the same body again is a no-op
    # an item written before the slimming (arrays on it) is cleaned on the next PUT
    env.store.put({**it, "client_log": log})
    assert call(env, "PUT", f"/v1/drives/{did}", rec, PW)[0] == 200
    assert env.store.get(f"DRIVE#{did}", "META").get("client_log") is None


def test_passcode_read_failure_is_503_not_500(env, monkeypatch):
    def boom():
        raise RuntimeError("AccessDenied")
    monkeypatch.setattr(routes.config, "write_passcode", boom)
    st, out, _ = call(env, "GET", "/v1/drives", headers=PW)
    assert st == 503 and out["error"]["code"] == "passcode_unavailable"
    assert call(env, "GET", "/v1/drives", headers={})[0] == 401  # no passcode sent: never touches SSM
    assert call(env, "GET", "/v1/drives", headers=bearer(env))[0] == 200


def test_decimate_keeps_ends():
    rows = list(range(10_001))
    d = DV.decimate(rows, 2000)
    assert len(d) == 2000 and d[0] == 0 and d[-1] == 10_000 and d == sorted(d)
    assert DV.decimate([1, 2], 2000) == [1, 2]


# ---------------- packs ----------------
def test_packs_route(env):
    env.storage.put_bytes("pub/packs/blr/latest.json", b'{"version": 3}', "application/json")
    env.storage.put_bytes("pub/packs/blr/v3.json", b'{"hazards": []}', "application/json")
    st, out, hdrs = call(env, "GET", "/v1/packs/blr/latest.json")  # no auth: public files
    assert st == 200 and out == {"version": 3}
    assert hdrs["content-type"] == "application/json" and hdrs["cache-control"] == "no-cache"
    st, out, hdrs = call(env, "GET", "/v1/packs/blr/v3.json")
    assert st == 200 and "cache-control" not in hdrs
    assert call(env, "GET", "/v1/packs/blr/missing.json")[0] == 404
    assert call(env, "GET", "/v1/packs/../raw/x/drive.json")[0] == 404
    assert call(env, "GET", "/v1/packs/blr/../../sba.db")[0] == 404
    assert call(env, "PUT", "/v1/packs/blr/latest.json")[0] == 405
