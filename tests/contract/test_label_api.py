"""Label routes + sync tool + prove's label reader, end to end on a SIMULATED drive (tmp dirs only).

The drive comes from sba.sim (a hump at a known time), with a SIMULATED double knuckle tap added while it stands still,
and a SIMULATED dashcam audio track that hears the taps with a known offset. The chain checked:
sync_drive (wav) -> sync.json -> PUT labels at a video time -> labels.csv t_ms -> prove.load_labels -> match_pass."""
import json
import sys
import wave
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "unit"))
import sync_drive  # noqa: E402
from test_sync import sim_audio, tap_shape  # noqa: E402

from sba.adapters.local.fs_storage import FsStorage  # noqa: E402
from sba.adapters.local.sqlite_store import SqliteStore  # noqa: E402
from sba.api import local_server  # noqa: E402
from sba.core.detect.run import detect_drive  # noqa: E402
from sba.core.model import drive_key  # noqa: E402
from sba.config import load_params  # noqa: E402
from sba.eval import labels as L  # noqa: E402
from sba.eval.match import match_pass  # noqa: E402
from sba.eval.prove import load_labels  # noqa: E402
from sba.sim.synth_drive import make_drive  # noqa: E402

PW = {"x-sba-passcode": "test-pass"}
OFFSET = -7.3  # SIMULATED truth: the dashcam started 7.3 s before the first IMU sample
TAPS = (1.5, 1.85)  # SIMULATED taps, drive seconds, while the car stands still (hold_start_s = 4)


def sim_drive_with_taps():
    drive, chunks, truth = make_drive({"route": [["straight", 300.0]], "speed_kmh": 25.0,
                                       "humps": [{"at_m": 150.0}], "clock_drift_ppm": 30.0}, 7)
    mono0 = chunks[0]["imu"]["t_mono_ms"][0]
    g = np.median(np.array([chunks[0]["imu"][k] for k in ("ax", "ay", "az")], dtype=float), axis=1)
    g /= np.linalg.norm(g)  # the tilted mount: the taps push along gravity
    for c in chunks:
        t = (np.asarray(c["imu"]["t_mono_ms"]) - mono0) / 1000.0
        tap = sum(8.0 * (0.85 if k else 1.0) * tap_shape(t - tt, 22.0, 0.015) for k, tt in enumerate(TAPS))
        for k, gk in zip(("ax", "ay", "az"), g):
            c["imu"][k] = [round(float(v), 4) for v in np.asarray(c["imu"][k], dtype=float) + gk * tap]
    drive["markers"] = [{"t_mono_ms": mono0 + 500.0, "type": "sync_tap", "phase": "start"}]
    return drive, chunks, truth


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SBA_DATA_DIR", str(tmp_path / "store"))
    monkeypatch.setenv("SBA_SQLITE_PATH", str(tmp_path / "store" / "sba.db"))
    monkeypatch.setenv("SBA_PROVE_DRIVES_DIR", str(tmp_path / "fixtures"))
    monkeypatch.setenv("SBA_WRITE_PASSCODE", "test-pass")
    drive, chunks, truth = sim_drive_with_taps()
    st = FsStorage(tmp_path / "store")
    did = drive["drive_id"]
    st.put_bytes(f"raw/{did}/drive.json", json.dumps(drive).encode())
    import gzip
    for c in chunks:
        st.put_bytes(f"raw/{did}/chunk-{c['seq']:05d}.json.gz", gzip.compress(json.dumps(c).encode()))
    store = SqliteStore(tmp_path / "store" / "sba.db")
    pk, sk = drive_key(did)
    store.put({"pk": pk, "sk": sk, **drive, "status": "uploaded",
               "summary": {"detections": 3, "hits": 1}})  # a summary the label routes must NOT leak
    store.close()
    return {"client": TestClient(local_server.app), "drive": drive, "chunks": chunks, "truth": truth, "tmp": tmp_path}


def write_wav(path, x, fs=8000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(fs)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def video_time_of(truth_t_ms, drive, chunks, sync):
    tb, _, _ = L.drive_timebase(drive, chunks)
    t_drive = float(tb.epoch_ms_to_drive_s(truth_t_ms))
    return (t_drive - sync["offset_s"]) / (1 + sync["drift_ppm"] * 1e-6)


def test_blind_drive_list_and_trace(env):
    c, did = env["client"], env["drive"]["drive_id"]
    r = c.get("/v1/label/drives")
    assert r.status_code == 200
    (d,) = r.json()["drives"]
    assert d["drive_id"] == did and d["frozen"] is False and d["has_sync"] is False and d["n_labels"] == 0
    assert d["simulated"] is True and not d["processed"]
    t = c.get(f"/v1/label/{did}/trace")
    assert t.status_code == 200, t.text
    tr = t.json()
    assert tr["source"] == "raw" and tr["rate_hz"] == 25.0 and tr["simulated"] is True
    assert len(tr["a"]) == len(tr["speed_kmh"]) == int(tr["duration_s"] * 25) + 1
    assert tr["path"] and tr["markers"][0]["phase"] == "start" and abs(tr["markers"][0]["t_s"] - 0.5) < 1e-3
    # the taps show in the display signal (max per 40 ms bin, not decimated away)
    i = int(TAPS[0] * 25)
    assert max(tr["a"][i - 2:i + 3]) > 5 * np.median([v for v in tr["a"][:75] if v is not None])
    # BLIND: no detection, hazard, summary or passenger-label keys anywhere
    for payload in (r.text, t.text, c.get(f"/v1/label/{did}/labels").text):
        for k in ("detection", "det_id", "hazard", "summary", "hits", "passenger_labels", "class_conf"):
            assert k not in payload, k


def test_trace_from_imu50_when_processed(env):
    """After `make process`, the trace uses derived/imu50.npz (|a_v_hp|), still without detections."""
    import io
    c, did = env["client"], env["drive"]["drive_id"]
    track, imu50, dets = detect_drive(env["drive"], env["chunks"], load_params())
    buf = io.BytesIO()
    np.savez_compressed(buf, **{k: np.asarray(v) for k, v in imu50.items()})
    FsStorage(env["tmp"] / "store").put_bytes(f"derived/{did}/imu50.npz", buf.getvalue())
    tr = c.get(f"/v1/label/{did}/trace").json()
    assert tr["source"] == "imu50"
    assert any(v is not None and v > 0 for v in tr["speed_kmh"])
    json.dumps(tr, allow_nan=False)


def test_sync_label_prove_chain(env, capsys):
    c, drive, chunks, truth = env["client"], env["drive"], env["chunks"], env["truth"]
    did = drive["drive_id"]
    # no sync yet: labels save with an empty t_ms and a loud warning
    r = c.put(f"/v1/label/{did}/labels", json={"pass_dir": "fwd", "rows": [
        {"t_video_s": 12.0, "class": "breaker", "rating": "2", "labeller": "owner", "catalog_id": "B01"}]},
        headers=PW)
    assert r.status_code == 200, r.text
    assert "no sync.json" in r.json()["warning"] and r.json()["rows"][0]["t_ms"] is None
    labels_csv = env["tmp"] / "store" / "labels" / did / "labels.csv"
    assert load_labels(labels_csv) == []  # prove skips rows without t_ms

    # the sync tool on a SIMULATED dashcam wav
    dur = (chunks[-1]["imu"]["t_mono_ms"][-1] - chunks[0]["imu"]["t_mono_ms"][0]) / 1000 - OFFSET + 2
    wav = env["tmp"] / "dashcam.wav"
    write_wav(wav, sim_audio(OFFSET, 0.0, taps=(TAPS,), duration_s=dur, knocks=False))
    assert sync_drive.main([did, str(wav)]) == 0
    out = capsys.readouterr().out
    assert "ACCEPTED" in out and "labels re-timed: 1" in out
    sync = json.loads((env["tmp"] / "store" / "labels" / did / "sync.json").read_text())
    assert sync["method"] == "xcorr" and abs(sync["offset_s"] - OFFSET) < 0.02 and sync["peak_ratio"] >= 3
    assert sync["video"] == "dashcam.wav"

    # label the hump at its video time; t_ms must land on the truth (the detector's clock)
    (hump,) = [t for t in truth if t["class"] == "breaker"]
    tv = video_time_of(hump["t_ms"], drive, chunks, {"offset_s": OFFSET, "drift_ppm": 0.0})
    r = c.put(f"/v1/label/{did}/labels", json={"pass_dir": "fwd", "rows": [
        {"t_video_s": tv, "class": "breaker", "rating": 2, "labeller": "owner", "catalog_id": "B01"},
        {"t_video_s": tv + 20, "class": "other", "labeller": "owner", "note": "manhole, left track"}]}, headers=PW)
    assert r.status_code == 200 and "warning" not in r.json()
    rows = load_labels(labels_csv)
    assert [x["class"] for x in rows] == ["breaker", "other"] and rows[0]["pass_dir"] == "fwd"
    assert abs(rows[0]["t_ms"] - hump["t_ms"]) < 30
    m = match_pass([{"t_ms": hump["t_ms"], "class": "breaker"}], rows)
    assert m["tp"] == 1 and m["fp"] == 0 and m["fn"] == 0
    # and against the real detector on the same chunks (its t_ms uses the same clock fit)
    _, _, dets = detect_drive(drive, chunks, load_params())
    assert match_pass(dets, rows)["tp"] == 1
    header = labels_csv.read_text().splitlines()[0]
    assert header == "drive_id,pass_dir,t_video_s,t_ms,catalog_id,class,rating,labeller,note"

    # a manual nudge (+0.1 s) rewrites sync.json and re-times labels.csv
    r = c.put(f"/v1/label/{did}/sync", json={"offset_s": sync["offset_s"] + 0.1, "drift_ppm": 0}, headers=PW)
    assert r.status_code == 200 and r.json()["labels_retimed"] == 2
    s2 = r.json()["sync"]
    assert s2["method"] == "manual" and s2["peak_ratio"] is None and s2["from_xcorr_offset_s"] == sync["offset_s"]
    rows2 = load_labels(labels_csv)
    assert abs((rows2[0]["t_ms"] - rows[0]["t_ms"]) - 100) <= 2


def test_writes_need_passcode_and_valid_rows(env, monkeypatch):
    c, did = env["client"], env["drive"]["drive_id"]
    assert c.put(f"/v1/label/{did}/labels", json={"rows": []}).status_code == 401
    assert c.put(f"/v1/label/{did}/sync", json={"offset_s": 1}).status_code == 401
    bad = c.put(f"/v1/label/{did}/labels", json={"rows": [{"t_video_s": 1, "class": "speedbump"}]}, headers=PW)
    assert bad.status_code == 400 and "class" in bad.json()["error"]["message"]
    bad = c.put(f"/v1/label/{did}/labels", json={"rows": [{"t_video_s": 1, "class": "breaker", "rating": 5}]},
                headers=PW)
    assert bad.status_code == 400
    assert c.put(f"/v1/label/{did}/sync", json={"offset_s": "x"}, headers=PW).status_code == 400
    assert c.get("/v1/label/01JF8Q0000000000000000000Z/trace").status_code == 404
    assert c.get("/v1/label/not-a-ulid/trace").status_code == 400
    monkeypatch.setenv("SBA_WRITE_PASSCODE", "")
    r = c.put(f"/v1/label/{did}/labels", json={"rows": []}, headers=PW)
    assert r.status_code == 403 and r.json()["error"]["code"] == "writes_disabled"


def test_frozen_drive_labels_go_to_fixtures(env):
    """Once data/drives/<id>/drive.json exists, labels.csv and sync.json live beside it (what `make prove` reads)."""
    c, drive, chunks = env["client"], env["drive"], env["chunks"]
    did = drive["drive_id"]
    fx = env["tmp"] / "fixtures" / did
    fx.mkdir(parents=True)
    (fx / "drive.json").write_text(json.dumps(drive))
    assert c.put(f"/v1/label/{did}/sync", json={"offset_s": -7.0}, headers=PW).status_code == 200
    r = c.put(f"/v1/label/{did}/labels", json={"pass_dir": "rev", "rows": [{"t_video_s": 20, "class": "rumble"}]},
              headers=PW)
    assert r.status_code == 200
    assert (fx / "labels.csv").exists() and (fx / "sync.json").exists()
    assert not (env["tmp"] / "store" / "labels" / did).exists()
    d = c.get("/v1/label/drives").json()["drives"][0]
    assert d["frozen"] and d["labels_in"] == "data/drives" and d["n_labels"] == 1 and d["sync_method"] == "manual"
    rows = load_labels(fx / "labels.csv")
    tb, _, _ = L.drive_timebase(drive, chunks)
    assert rows[0]["t_ms"] == int(round(float(tb.drive_s_to_epoch_ms(-7.0 + 20))))


def test_sync_tool_manual_and_refusals(env, capsys, monkeypatch):
    did = env["drive"]["drive_id"]
    assert sync_drive.main([did, "--manual", "-3.25"]) == 0
    s = json.loads((env["tmp"] / "store" / "labels" / did / "sync.json").read_text())
    assert s["offset_s"] == -3.25 and s["method"] == "manual" and s["peak_ratio"] is None and s["drift_ppm"] == 0
    assert sync_drive.main(["01JF8Q0000000000000000000Z", "--manual", "1"]) == 1
    quiet = env["tmp"] / "quiet.wav"
    write_wav(quiet, sim_audio(OFFSET, 0.0, taps=(), duration_s=60, knocks=False))
    assert sync_drive.main([did, str(quiet)]) == 1
    assert "REFUSED" in capsys.readouterr().out
    assert json.loads((env["tmp"] / "store" / "labels" / did / "sync.json").read_text())["offset_s"] == -3.25
    monkeypatch.setattr(sync_drive.shutil, "which", lambda _: None)
    (env["tmp"] / "lap.mp4").write_bytes(b"\0")
    assert sync_drive.main([did, str(env["tmp"] / "lap.mp4")]) == 1
    err = capsys.readouterr().err
    assert "brew install ffmpeg" in err and "-ar 8000" in err


def test_owner_workflow_freeze_sync_label_prove(env, capsys):
    """The Friday sequence on one lap: freeze-fixture -> sync -> label (PUT) -> make prove DRIVE=<id>.
    The drive is SIMULATED; it is re-marked `real` only inside this tmp dir, because freeze-fixture and prove refuse
    SIMULATED drives by design."""
    import freeze_fixture
    from sba.eval import prove

    c, drive, chunks, truth = env["client"], env["drive"], env["chunks"], env["truth"]
    did = drive["drive_id"]
    st = FsStorage(env["tmp"] / "store")
    real = {k: v for k, v in drive.items() if k != "simulated"}
    real.update(provenance="real", source="pwa")
    st.put_bytes(f"raw/{did}/drive.json", json.dumps(real).encode())
    lat0, lon0 = 12.9716, 77.5946
    poly = env["tmp"] / "route_polygon.geojson"
    poly.write_text(json.dumps({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {},
        "geometry": {"type": "Polygon", "coordinates": [[[lon0 - 0.01, lat0 - 0.01], [lon0 + 0.01, lat0 - 0.01],
                                                          [lon0 + 0.01, lat0 + 0.01], [lon0 - 0.01, lat0 + 0.01],
                                                          [lon0 - 0.01, lat0 - 0.01]]]}}]}))
    assert freeze_fixture.main([did, "--polygon", str(poly)]) == 0
    fx = env["tmp"] / "fixtures" / did
    assert (fx / "drive.json").exists()

    dur = (chunks[-1]["imu"]["t_mono_ms"][-1] - chunks[0]["imu"]["t_mono_ms"][0]) / 1000 - OFFSET + 2
    wav = env["tmp"] / "dashcam.wav"
    write_wav(wav, sim_audio(OFFSET, 0.0, taps=(TAPS,), duration_s=dur, knocks=False))
    assert sync_drive.main([did, str(wav)]) == 0
    assert (fx / "sync.json").exists()

    (hump,) = [t for t in truth if t["class"] == "breaker"]
    tv = video_time_of(hump["t_ms"], drive, chunks, {"offset_s": OFFSET, "drift_ppm": 0.0})
    r = c.put(f"/v1/label/{did}/labels", json={"pass_dir": "fwd", "rows": [
        {"t_video_s": tv, "class": "breaker", "rating": 2, "labeller": "owner", "catalog_id": "B01"}]}, headers=PW)
    assert r.status_code == 200 and r.json()["written"].endswith(f"{did}/labels.csv")
    capsys.readouterr()
    assert prove.main(["--drives-dir", str(env["tmp"] / "fixtures"), "--drive", did,
                       "--out", str(env["tmp"] / "prove-out"), "--expected", str(env["tmp"] / "none.json")]) == 0
    out = capsys.readouterr().out
    assert f"REAL drive {did}" in out and "-> tp label=breaker" in out, out
    assert "breaker recall    1.000 (1/1" in out, out


def test_label_routes_are_laptop_only(monkeypatch):
    """On AWS (SBA_STORAGE != local) they answer 404 before importing sba.eval (not in the Lambda zip)."""
    from sba.api import routes
    monkeypatch.setenv("SBA_STORAGE", "s3")
    monkeypatch.setitem(sys.modules, "sba.api.label", None)  # importing it would now fail, as on Lambda
    st, _, body = routes.handle("GET", "/v1/label/drives", ports=object())
    assert st == 404 and json.loads(body)["error"]["code"] == "laptop_only"
