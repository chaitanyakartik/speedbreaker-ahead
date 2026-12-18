import gzip
import json
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))
import import_drive as imp  # noqa: E402
from pipeline_helpers import chunk_bytes, fake_ports  # noqa: E402

DID = "01JF8Q0000000000000000000A"


def make_zip(tmp_path, n=2, drive_over=None, skip=(), folder=""):
    drive = {"schema": "sba.drive/1", "drive_id": DID, "source": "pwa", "provenance": "real", "n_chunks": n,
             "started_at": 1797530000000}
    drive.update(drive_over or {})
    p = tmp_path / f"{DID}.sba.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr(folder + "drive.json", json.dumps(drive))
        for i in range(n):
            if i not in skip:
                z.writestr(folder + f"chunk-{i:05d}.json.gz", chunk_bytes(DID, i))
    return p


def test_import_and_reimport_is_noop(tmp_path):
    ports = fake_ports(tmp_path / "data")
    p = make_zip(tmp_path)
    r = imp.import_zip(p, ports)
    assert r["drive_id"] == DID and r["files_written"] == 3 and r["drive_item_created"]
    assert ports.storage.list(f"raw/{DID}/") == [f"raw/{DID}/chunk-00000.json.gz", f"raw/{DID}/chunk-00001.json.gz",
                                                 f"raw/{DID}/drive.json"]
    item = ports.store.get(f"DRIVE#{DID}", "META")
    assert item["status"] == "uploaded" and item["source"] == "pwa"
    ports.store.update(f"DRIVE#{DID}", "META", {"status": "done"})
    r2 = imp.import_zip(p, ports)
    assert r2["files_written"] == 0 and not r2["drive_item_created"]
    assert ports.store.get(f"DRIVE#{DID}", "META")["status"] == "done"


def test_folder_inside_zip_ok(tmp_path):
    ports = fake_ports(tmp_path / "data")
    assert imp.import_zip(make_zip(tmp_path, folder="export/"), ports)["n_chunks"] == 2


@pytest.mark.parametrize("over,skip,msg", [
    ({"schema": "x"}, (), "schema"),
    ({"drive_id": "nope"}, (), "ULID"),
    ({}, (1,), "missing [1]"),
    ({"n_chunks": 1}, (), "beyond [1]"),
])
def test_refusals(tmp_path, over, skip, msg):
    ports = fake_ports(tmp_path / "data")
    with pytest.raises(imp.ImportError_, match=msg.replace("[", r"\[").replace("]", r"\]")):
        imp.import_zip(make_zip(tmp_path, drive_over=over, skip=skip), ports)


def test_bad_chunk_header(tmp_path):
    p = tmp_path / "x.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("drive.json", json.dumps({"schema": "sba.drive/1", "drive_id": DID, "n_chunks": 1}))
        z.writestr("chunk-00000.json.gz", gzip.compress(json.dumps({"seq": 3, "imu": {}, "gps": {}}).encode()))
    with pytest.raises(imp.ImportError_, match="seq=3"):
        imp.import_zip(p, fake_ports(tmp_path / "data"))


def test_main_prints_next_step(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SBA_DATA_DIR", str(tmp_path / "d"))
    monkeypatch.setenv("SBA_SQLITE_PATH", str(tmp_path / "d" / "sba.db"))
    assert imp.main([str(make_zip(tmp_path))]) == 0
    out = capsys.readouterr().out
    assert DID in out and f"next: make process DRIVE={DID}" in out


def test_import_keeps_stage_and_device_name(tmp_path):
    ports = fake_ports(tmp_path / "data")
    imp.import_zip(make_zip(tmp_path, drive_over={"stage": "warn", "device_name": "Pixel", "listing": {"km": 1}}),
                   ports)
    item = ports.store.get(f"DRIVE#{DID}", "META")
    assert item["stage"] == "warn" and item["device_name"] == "Pixel" and "listing" not in item
    assert json.loads(ports.storage.get_bytes(f"raw/{DID}/drive.json"))["stage"] == "warn"
