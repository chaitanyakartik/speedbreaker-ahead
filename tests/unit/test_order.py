"""STACK-LOCAL §10 Order row: the same 4 drives processed in 2 orders give identical hazards and passes after
rebuild. Plus: re-processing a drive changes nothing. SIMULATED drives, fake detector."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402
import pytest  # noqa: E402
from fake_drives import BASE, offset, straight_drive  # noqa: E402
from pipeline_helpers import FAKE_OUTPUT, fake_detect_drive, fake_ports, ingest, process  # noqa: E402

from sba.pipeline import steps as S  # noqa: E402
from sba.pipeline.rebuild import rebuild  # noqa: E402


@pytest.fixture(autouse=True)
def _fake_detector(monkeypatch):
    monkeypatch.setattr(S, "DETECTOR_OVERRIDE", fake_detect_drive)

T0 = 1_797_530_000_000
H = 3_600_000


def four_drives():
    east_start = offset(BASE[0], BASE[1], 600.0, 0.0)
    br = ((200.0, 4.0), (400.0, 7.0))
    return [
        straight_drive(T0 + 0 * H, tag=1, length_m=600, breakers=br, detect=[True, True]),
        straight_drive(T0 + 1 * H, tag=2, length_m=600, breakers=br, detect=[True, False], lateral_m=2.0),
        straight_drive(T0 + 2 * H, tag=3, length_m=600, breakers=br, detect=[False, True], speed_mps=4.0),
        # the opposite direction: its own hazards, and no passes over the eastbound ones
        straight_drive(T0 + 3 * H, tag=4, heading_deg=270.0, start=east_start, length_m=600,
                       breakers=((200.0, 5.0),), detect=[True]),
    ]


def snapshot(ports):
    hz = sorted(({k: v for k, v in it.items() if k != "version"} for it in ports.store.scan_prefix("CELL#")),
                key=lambda x: x["sk"])
    ps = sorted(ports.store.scan_prefix("HZ#"), key=lambda x: (x["pk"], x["sk"]))
    return hz, ps


def test_two_orders_identical_after_rebuild(tmp_path):
    drives = four_drives()
    snaps = []
    for name, order in (("a", [0, 1, 2, 3]), ("b", [3, 1, 2, 0])):
        ports = fake_ports(tmp_path / name)
        for i in order:
            ingest(ports, *drives[i])
            assert process(ports, drives[i][0]["drive_id"])["status"] == "SUCCEEDED"
        rebuild(ports, now_ms=T0 + 10 * H)
        snaps.append(snapshot(ports))
    (hz_a, ps_a), (hz_b, ps_b) = snaps
    assert hz_a == hz_b and ps_a == ps_b
    assert len(hz_a) == 3  # two eastbound breakers + one westbound
    by_class = {h["heading_deg"] > 180: h for h in hz_a}
    assert by_class[True]["n_hit"] == 1 and by_class[True]["state"] == "unconfirmed"
    east = sorted((h for h in hz_a if h["heading_deg"] < 180), key=lambda h: h["lon"])
    # first breaker: hits by drives 1, 2; clean by drive 3 (14.4 km/h) -> s = 1, ever confirmed -> fading
    assert [east[0]["n_hit"], east[0]["n_clean"]] == [2, 1] and east[0]["state"] == "fading"
    # second breaker: hits by drives 1, 3; drive 2 missed it at speed -> clean, in time order -> fading
    assert [east[1]["n_hit"], east[1]["n_clean"]] == [2, 1]
    assert all(h["provenance"] == "SIMULATED" for h in hz_a)


def test_rebuild_backfills_clean_passes_and_upto(tmp_path):
    drives = four_drives()
    ports = fake_ports(tmp_path)
    for i in (2, 1, 0):  # drive 3 first: it saw only breaker 2, so it has no pass over breaker 1 yet
        ingest(ports, *drives[i])
        process(ports, drives[i][0]["drive_id"])
    d3 = drives[2][0]["drive_id"]
    before = [p for p in ports.store.scan_prefix("HZ#") if p["drive_id"] == d3]
    rebuild(ports, now_ms=T0 + 10 * H)
    after = [p for p in ports.store.scan_prefix("HZ#") if p["drive_id"] == d3]
    assert len(before) == 1 and len(after) == 2
    r = rebuild(ports, upto=drives[0][0]["drive_id"], now_ms=T0 + 10 * H)
    assert r["drives"] == [drives[0][0]["drive_id"]] and r["hazards"] == 2


def test_reprocessing_a_drive_changes_nothing(tmp_path):
    drives = four_drives()
    ports = fake_ports(tmp_path)
    for d in drives[:3]:
        ingest(ports, *d)
        process(ports, d[0]["drive_id"])
    s1 = snapshot(ports)
    v1 = {it["sk"]: it["version"] for it in ports.store.scan_prefix("CELL#")}
    process(ports, drives[1][0]["drive_id"])
    process(ports, drives[0][0]["drive_id"])
    assert snapshot(ports) == s1
    assert {it["sk"]: it["version"] for it in ports.store.scan_prefix("CELL#")} == v1  # not even rewritten


def test_cli_process_and_rebuild(tmp_path, monkeypatch, capsys):
    from sba.pipeline import cli

    monkeypatch.setenv("SBA_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SBA_SQLITE_PATH", str(tmp_path / "sba.db"))
    monkeypatch.setenv("SBA_WORKFLOW", "deferred")  # `make process` must work whatever the workflow mode
    ports = fake_ports(tmp_path)
    d = four_drives()[0]
    ingest(ports, *d)
    assert cli.main(["process", d[0]["drive_id"]]) == 0
    out = capsys.readouterr().out
    assert "SUCCEEDED" in out and "detections: 2" in out and "new hazards: 2" in out
    assert str(tmp_path / "public" / "packs" / "blr" / "latest.json") in out
    assert cli.main(["rebuild"]) == 0
    assert "hazards: 2" in capsys.readouterr().out
    assert cli.main(["process", "01" + "0" * 24]) == 1  # unknown drive: fails cleanly


def test_numpy_detector_output_is_written_as_json(tmp_path):
    """The real detector builds its dicts from numpy: np.bool_, np.int64, np.float32 and NaN must not break detect."""
    ports = fake_ports(tmp_path)
    drive, track, imu50, dets = straight_drive(T0, tag=9)
    track = dict(track, level=np.int64(1), orient_ok=np.bool_(True),
                 fixes=[[np.int64(f[0]), np.float64(f[1]), np.float64(f[2]), np.float32(f[3]),
                         np.float32(f[4]) if i % 7 else float("nan"), np.float32(f[5]), np.bool_(f[6]),
                         np.bool_(f[7])] for i, f in enumerate(track["fixes"])])
    dets = [dict(d, t_ms=np.int64(d["t_ms"]), gps_ok=np.bool_(True), speed_mps=np.float32(8.0),
                 features={"jolt_front": np.float32(4.0), "hf_frac": float("nan")}) for d in dets]
    imu50 = {"t_ms": np.asarray(imu50["t_ms"]).astype(np.int64), "a_v_hp": imu50["a_v_hp"].astype(np.float32),
             "mask": np.zeros(len(imu50["t_ms"]), dtype=np.uint8)}
    ingest(ports, drive, track, imu50, dets)
    run = process(ports, drive["drive_id"])
    assert run["status"] == "SUCCEEDED", run.get("error")
    assert run["event"]["summaries"]["merge"]["hits"] == 1
    FAKE_OUTPUT.pop(drive["drive_id"])


def test_level0_drive_says_why_it_has_no_passes(tmp_path):
    ports = fake_ports(tmp_path)
    d = straight_drive(T0, tag=10, level=0, det_class="bump")
    ingest(ports, *d)
    sm = process(ports, d[0]["drive_id"])["event"]["summaries"]["merge"]
    assert sm["passes"] == 0 and sm["new_hazards"] == 1 and "level 0" in sm["no_pass_reason"]
