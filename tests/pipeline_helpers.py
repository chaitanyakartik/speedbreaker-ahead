"""Test-only helpers: local ports in a tmp dir, a fake detector, and SIMULATED drive ingestion."""
from __future__ import annotations

import gzip
import json

from sba.adapters.local.fs_storage import FsStorage
from sba.adapters.local.inproc_workflow import InprocWorkflow, run_pipeline
from sba.adapters.local.sqlite_store import SqliteStore
from sba.config import Ports, load_params
from sba.core.model import drive_key
from sba.pipeline import steps as S

FAKE_OUTPUT: dict[str, tuple] = {}  # drive_id -> (track, imu50, detections)


def fake_detect_drive(drive: dict, chunks: list[dict], params: dict):
    assert chunks and all(c["drive_id"] == drive["drive_id"] for c in chunks)
    return FAKE_OUTPUT[drive["drive_id"]]


def fake_ports(root, sync=True) -> Ports:
    """Local ports in `root`. Tests that run the pipeline must also install the fake detector with
    monkeypatch.setattr(S, "DETECTOR_OVERRIDE", fake_detect_drive), so it never leaks into other tests."""
    root.mkdir(parents=True, exist_ok=True)
    ports = Ports(storage=FsStorage(root), store=SqliteStore(root / "sba.db"), workflow=None, params=load_params())
    ports.workflow = InprocWorkflow(ports, sync=sync)
    return ports


def chunk_bytes(drive_id: str, seq: int = 0) -> bytes:
    c = {"schema": "sba.chunk/1", "drive_id": drive_id, "seq": seq, "t0_mono_ms": 0.0, "t1_mono_ms": 60000.0,
         "imu": {"t_mono_ms": [], "ax": [], "ay": [], "az": [], "lax": None, "lay": None, "laz": None,
                 "gx": None, "gy": None, "gz": None, "interval_ms": []},
         "gps": {"t_epoch_ms": [], "t_recv_mono_ms": [], "lat": [], "lon": [], "acc_m": [], "speed_mps": [],
                 "heading_deg": []}}
    return gzip.compress(json.dumps(c).encode())


def ingest(ports, drive, track, imu50, dets, status="uploaded"):
    """Write a SIMULATED drive as if imported, and register its fake detector output."""
    did = drive["drive_id"]
    FAKE_OUTPUT[did] = (track, imu50, dets)
    ports.storage.put_bytes(f"raw/{did}/drive.json", json.dumps(drive).encode(), "application/json")
    ports.storage.put_bytes(S.chunk_key(did, 0), chunk_bytes(did), "application/gzip")
    pk, sk = drive_key(did)
    ports.store.put({"pk": pk, "sk": sk, **drive, "status": status})


def process(ports, drive_id):
    return run_pipeline(ports, drive_id, f"{drive_id}-cli")
