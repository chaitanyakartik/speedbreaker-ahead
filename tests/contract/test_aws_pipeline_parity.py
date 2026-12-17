"""The heart of `make parity` comparison (2), under moto: the same SIMULATED drives through detect -> merge -> publish
-> finish (fake detector) on local disk + SQLite and on S3 + DynamoDB give the same hazards and passes, incrementally
and after a rebuild; `tools/parity.py` reports EQUAL (and DIFF when they differ)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from aws_helpers import restore_environ, TABLE, aws_ports, create_resources, fake_aws_env  # noqa: E402
from fake_drives import BASE, offset, straight_drive  # noqa: E402
from pipeline_helpers import fake_detect_drive, fake_ports, ingest  # noqa: E402

import parity  # noqa: E402
from sba.adapters.local.inproc_workflow import run_pipeline  # noqa: E402
from sba.pipeline import steps as S  # noqa: E402
from sba.pipeline.rebuild import rebuild  # noqa: E402

T0 = 1_797_530_000_000
H = 3_600_000


@pytest.fixture(autouse=True)
def _restore_environ():
    yield from restore_environ()


def four_drives():
    east_start = offset(BASE[0], BASE[1], 600.0, 0.0)
    br = ((200.0, 4.0), (400.0, 7.0))
    return [
        straight_drive(T0 + 0 * H, tag=1, length_m=600, breakers=br, detect=[True, True]),
        straight_drive(T0 + 1 * H, tag=2, length_m=600, breakers=br, detect=[True, False], lateral_m=2.0),
        straight_drive(T0 + 2 * H, tag=3, length_m=600, breakers=br, detect=[False, True], speed_mps=4.0),
        straight_drive(T0 + 3 * H, tag=4, heading_deg=270.0, start=east_start, length_m=600,
                       breakers=((200.0, 5.0),), detect=[True]),
    ]


@pytest.fixture
def both(tmp_path, monkeypatch):
    from moto import mock_aws

    monkeypatch.setattr(S, "DETECTOR_OVERRIDE", fake_detect_drive)
    fake_aws_env(monkeypatch, tmp_path, profile=True)
    with mock_aws():
        create_resources()
        local, aws = fake_ports(tmp_path / "local"), aws_ports()
        drives = four_drives()
        for ports in (local, aws):
            for d in drives:
                ingest(ports, *d)
                run = run_pipeline(ports, d[0]["drive_id"], f"{d[0]['drive_id']}-a1", {"now_ms": T0 + 10 * H})
                assert run["status"] == "SUCCEEDED", run.get("error")
        yield local, aws, drives


def _pack(ports):
    return json.loads(ports.storage.get_bytes("pub/packs/blr/latest.json"))


def test_incremental_runs_equal(both):
    local, aws, drives = both
    r = parity.compare(local.store, aws.store)
    assert r["equal"], parity.format_report(r, "local", "aws")
    assert r["hazards"] == (3, 3) and r["passes"][0] == r["passes"][1] > 0
    # the pack: equal numbers (the version hash may differ: DynamoDB returns 2.0 as 2; docs/LEARNINGS.md)
    pl, pa = _pack(local), _pack(aws)
    assert pl["hazards"] == pa["hazards"] and pl["generated_at"] == pa["generated_at"]
    for d in drives:
        did = d[0]["drive_id"]
        for p in (local, aws):
            assert p.store.get(f"DRIVE#{did}", "META")["status"] == "done"
        assert local.store.get(f"DRIVE#{did}", "META")["summary"] == aws.store.get(f"DRIVE#{did}", "META")["summary"]
    for k in ("track.json", "detections.json"):
        key = f"derived/{drives[0][0]['drive_id']}/{k}"
        assert json.loads(local.storage.get_bytes(key)) == json.loads(aws.storage.get_bytes(key))


def test_rebuild_equal(both):
    local, aws, _ = both
    rl, ra = rebuild(local, now_ms=T0 + 10 * H), rebuild(aws, now_ms=T0 + 10 * H)
    assert (rl["hazards"], rl["passes"]) == (ra["hazards"], ra["passes"])
    r = parity.compare(local.store, aws.store)
    assert r["equal"], parity.format_report(r, "local", "aws")
    assert _pack(local)["hazards"] == _pack(aws)["hazards"]


def test_incremental_replay_against_dynamodb(both, tmp_path):
    """Comparison (1): a local replay of the drives done in DynamoDB, in started_at order, equals DynamoDB."""
    _, aws, drives = both
    ports, ids = parity.replay_incremental(aws.store, aws.storage, tmp_path / "replay")
    assert ids == [d[0]["drive_id"] for d in drives]
    r = parity.compare(ports.store, aws.store)
    assert r["equal"], parity.format_report(r, "replay", "aws")


def test_parity_cli_equal_and_diff(both, tmp_path, capsys):
    local, aws, _ = both
    db = str(local.store.path)
    assert parity.main(["--a", f"sqlite:{db}", "--b", f"dynamodb:{TABLE}"]) == 0
    out = capsys.readouterr().out
    assert "EQUAL" in out and "hazards A 3  B 3" in out
    hz = next(it for it in aws.store.scan_prefix("CELL#") if it["sk"].startswith("HZ#"))
    aws.store.put({**hz, "lat": hz["lat"] + 2e-6, "version": 99})
    assert parity.main(["--a", f"sqlite:{db}", "--b", f"dynamodb:{TABLE}"]) == 1
    out = capsys.readouterr().out
    assert "DIFF (1 difference(s))" in out and ".lat:" in out
    aws.store.put({**hz, "lat": hz["lat"] + 5e-7})  # within 1e-6
    assert parity.main(["--a", f"sqlite:{db}", "--b", f"dynamodb:{TABLE}"]) == 0
    aws.store.delete(hz["pk"], hz["sk"])
    assert parity.main(["--a", f"sqlite:{db}", "--b", f"dynamodb:{TABLE}"]) == 1
    assert "only in A" in capsys.readouterr().out


def test_parity_refuses_without_profile(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    with pytest.raises(SystemExit) as e:
        parity.main(["--b", "dynamodb:sba"])
    assert e.value.code == 2 and "refusing" in capsys.readouterr().err
    monkeypatch.setenv("AWS_PROFILE", "default")
    with pytest.raises(SystemExit):
        parity.main(["--mode", "incremental", "--dry-run"])
    monkeypatch.setenv("AWS_PROFILE", "winterhacks")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    with pytest.raises(SystemExit):
        parity.main(["--b", "dynamodb:sba", "--dry-run"])
    # two SQLite stores need no AWS at all
    from sba.adapters.local.sqlite_store import SqliteStore

    for n in ("a", "b"):
        SqliteStore(tmp_path / f"{n}.db").put({"pk": "CELL#x", "sk": "HZ#1", "lat": 1.0})
    assert parity.main(["--a", f"sqlite:{tmp_path / 'a.db'}", "--b", f"sqlite:{tmp_path / 'b.db'}"]) == 0


def test_parity_dry_run_makes_no_calls(monkeypatch, capsys):
    monkeypatch.setenv("AWS_PROFILE", "winterhacks")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setattr(parity.aws_guard, "load_env_aws", lambda *a, **k: {})
    monkeypatch.setattr(parity, "open_store", lambda *a: pytest.fail("dry run opened a store"))
    assert parity.main(["--mode", "incremental", "--dry-run"]) == 0
    assert "would:" in capsys.readouterr().out


def test_diff_values_types():
    out = []
    parity.diff_values({"a": True, "b": [1, 2.0], "c": None, "version": 1},
                       {"a": 1, "b": [1.0000001, 2], "c": None, "version": 2}, "x", 1e-6, out)
    assert out == ["x.a: True != 1"]
