"""The local API end to end (STACK-LOCAL §7) with a fake detector and SIMULATED drives."""
import gzip
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fake_drives import straight_drive  # noqa: E402
from pipeline_helpers import FAKE_OUTPUT, chunk_bytes, fake_detect_drive  # noqa: E402

from sba.api import local_server  # noqa: E402
from sba.pipeline import steps as S  # noqa: E402

T0 = 1_797_530_000_000
PW = {"x-sba-passcode": "test-pass"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SBA_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SBA_SQLITE_PATH", str(tmp_path / "sba.db"))
    monkeypatch.setenv("SBA_WRITE_PASSCODE", "test-pass")
    monkeypatch.setenv("SBA_WORKFLOW", "inproc")
    monkeypatch.setenv("SBA_WORKFLOW_SYNC", "1")
    monkeypatch.setattr(S, "DETECTOR_OVERRIDE", fake_detect_drive)
    return TestClient(local_server.app)


def upload(client, drive, n_chunks=2, attempt=1):
    did = drive["drive_id"]
    rec = {k: v for k, v in drive.items() if k != "n_chunks"}
    r = client.put(f"/v1/drives/{did}", json=rec, headers=PW)
    assert r.status_code in (200, 201), r.text
    for seq in range(n_chunks):
        r = client.post(f"/v1/drives/{did}/chunks/{seq}/url", json={"content_type": "application/gzip"},
                        headers=PW)
        assert r.status_code == 200
        u = r.json()
        assert u["url"] == f"/v1/_blob/raw/{did}/chunk-{seq:05d}.json.gz" and u["expires_in"] == 900
        r = client.put(u["url"], content=chunk_bytes(did, seq), headers={**PW, **u["headers"]})
        assert r.status_code == 200, r.text
    return client.post(f"/v1/drives/{did}/complete", json={"n_chunks": n_chunks, "ended_at": T0 + 1,
                                                          "attempt": attempt}, headers=PW)


def test_health_and_config(client):
    h = client.get("/v1/health").json()
    assert h["ok"] and h["adapters"] == {"storage": "local", "store": "sqlite", "workflow": "inproc"}
    assert h["params_version"] == "p1-default"
    c = client.get("/v1/config").json()
    assert c["pack_url"] == "/packs/blr/latest.json" and c["thresholds"] == {"speak": 1.5, "chime": 0.5}
    assert c["map"]["provider"] == "osm" and "OpenStreetMap" in c["map"]["attribution"]


def test_full_upload_flow(client):
    d1 = straight_drive(T0, tag=1)
    d2 = straight_drive(T0 + 3_600_000, tag=2)
    for d in (d1, d2):
        FAKE_OUTPUT[d[0]["drive_id"]] = d[1:]
    did = d1[0]["drive_id"]

    r = client.put(f"/v1/drives/{did}", json=d1[0], headers=PW)
    assert r.status_code == 201 and r.json() == {"drive_id": did, "chunk_prefix": f"raw/{did}/"}
    assert client.put(f"/v1/drives/{did}", json=d1[0], headers=PW).status_code == 200  # identical repeat
    # complete before the chunks: 409 lists them
    r = client.post(f"/v1/drives/{did}/complete", json={"n_chunks": 2, "attempt": 1}, headers=PW)
    assert r.status_code == 409 and r.json()["error"]["missing"] == [0, 1]

    r = upload(client, d1[0])
    assert r.status_code == 202, r.text
    run = r.json()
    assert run["run_id"] == f"{did}-a1" and run["workflow"] == "inproc"
    # idempotent: the same attempt again is the same run
    assert client.post(f"/v1/drives/{did}/complete", json={"n_chunks": 2, "attempt": 1},
                       headers=PW).json()["run_id"] == f"{did}-a1"

    st = client.get(f"/v1/runs/{did}-a1").json()
    assert st["status"] == "SUCCEEDED" and [s["name"] for s in st["steps"]] == ["detect", "merge", "publish",
                                                                                 "finish"]
    assert all(s["status"] == "ok" for s in st["steps"])
    dr = client.get(f"/v1/drives/{did}", headers=PW).json()
    assert dr["status"] == "done" and dr["run_id"] == f"{did}-a1"
    assert dr["summary"]["detections"] == 1 and dr["summary"]["hits"] == 1 and dr["summary"]["new_hazards"] == 1
    assert dr["quality"]["level"] == 1 and dr["quality"]["gps_acc_p50"] == 5.0

    hz = client.get("/v1/hazards").json()
    assert hz["type"] == "FeatureCollection" and len(hz["features"]) == 1
    f = hz["features"][0]
    assert f["properties"]["state"] == "unconfirmed" and f["properties"]["advised_speed_kmh"] is None
    assert f["geometry"]["coordinates"][0] > 77 and f["properties"]["provenance"] == "SIMULATED"

    assert upload(client, d2[0]).status_code == 202
    hz = client.get("/v1/hazards", params={"min_state": "confirmed"}).json()["features"]
    assert len(hz) == 1 and hz[0]["properties"]["state"] == "confirmed"
    # J = 4.0 at 28.8 km/h scales to 4.0 * 20 / 28.8 = 2.78 < J* -> grade 1 -> 25 km/h
    assert hz[0]["properties"]["advised_speed_kmh"] == 25 and hz[0]["properties"]["grade"] == 1
    hid = hz[0]["properties"]["id"]
    det = client.get(f"/v1/hazards/{hid}").json()
    assert det["hazard_id"] == hid and len(det["passes"]) == 2
    assert [p["outcome"] for p in det["passes"]] == ["hit", "hit"]
    assert det["severity"]["method"] == "table" and det["severity"]["advised_speed_kmh"] == 25

    # bbox that misses, and decay far into the future (SIMULATED TIME)
    assert client.get("/v1/hazards", params={"bbox": "0,0,1,1"}).json()["features"] == []
    later = client.get("/v1/hazards", params={"now": str(T0 + 400 * 86_400_000)}).json()["features"]
    assert later[0]["properties"]["state"] == "candidate"
    assert client.get("/v1/hazards", params={"now": str(T0 + 400 * 86_400_000),
                                             "min_state": "unconfirmed"}).json()["features"] == []

    pack = client.get("/packs/blr/latest.json")
    assert pack.status_code == 200 and pack.json()["provenance"] == "SIMULATED"
    assert pack.json()["hazards"][0]["id"] == hid
    assert client.get("/packs/../sba.db").status_code == 404
    assert client.get("/v1/eval/latest").status_code == 404


def test_write_guards(client, monkeypatch):
    d = straight_drive(T0, tag=5)[0]
    did = d["drive_id"]
    assert client.put(f"/v1/drives/{did}", json=d).status_code == 401
    assert client.put(f"/v1/drives/{did}", json=d, headers={"x-sba-passcode": "nope"}).status_code == 401
    assert client.put("/v1/drives/not-a-ulid", json=d, headers=PW).status_code == 400
    assert client.post(f"/v1/drives/{did}/chunks/0/url", json={}, headers=PW).status_code == 404
    client.put(f"/v1/drives/{did}", json=d, headers=PW)
    assert client.put(f"/v1/_blob/pub/packs/blr/latest.json", content=b"x", headers=PW).status_code == 400
    assert client.put(f"/v1/_blob/raw/{did}/chunk-00000.json.gz", content=b"plain", headers=PW).status_code == 400
    assert client.put(f"/v1/_blob/raw/{did}/chunk-00000.json.gz", content=gzip.compress(b"{}")).status_code == 401
    monkeypatch.setenv("SBA_WRITE_PASSCODE", "")
    r = client.put(f"/v1/drives/{did}", json=d, headers=PW)
    assert r.status_code == 403 and "SBA_WRITE_PASSCODE" in r.json()["error"]["message"]


def test_failed_run_and_retry(client):
    d = straight_drive(T0, tag=6)
    did = d[0]["drive_id"]
    FAKE_OUTPUT.pop(did, None)  # the fake detector raises KeyError: the run fails
    assert upload(client, d[0], n_chunks=1).status_code == 202
    assert client.get(f"/v1/runs/{did}-a1").json()["status"] == "FAILED"
    assert client.get(f"/v1/drives/{did}", headers=PW).json()["status"] == "failed"
    FAKE_OUTPUT[did] = d[1:]
    r = client.post(f"/v1/drives/{did}/complete", json={"n_chunks": 1, "attempt": 2}, headers=PW)
    assert r.status_code == 202 and r.json()["run_id"] == f"{did}-a2"
    assert client.get(f"/v1/drives/{did}", headers=PW).json()["status"] == "done"


def test_stale_running_run_does_not_block(client):
    from sba.api.routes import get_ports

    ports = get_ports()
    ports.store.put({"pk": "RUN#old-a1", "sk": "META", "run_id": "old-a1", "drive_id": "01" + "0" * 24,
                     "status": "RUNNING", "steps": []})
    d = straight_drive(T0, tag=7)
    FAKE_OUTPUT[d[0]["drive_id"]] = d[1:]
    assert upload(client, d[0], n_chunks=1).status_code == 202
    assert ports.store.get("RUN#old-a1", "META")["status"] == "FAILED"
    json.dumps(client.get("/v1/runs/old-a1").json())
