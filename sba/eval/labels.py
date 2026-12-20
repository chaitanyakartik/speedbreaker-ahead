"""Ground-truth files (SPEC §14.8) and the video → drive clock mapping (docs/CONTRACTS.md §10).

Where the files live (one rule for the tools and the API):
- a drive frozen with `freeze-fixture` has `<fixtures>/<drive_id>/drive.json`; its `labels.csv` and `sync.json` live
  beside it (`<fixtures>` = `$SBA_PROVE_DRIVES_DIR`, default `data/drives`, the directory `make prove` reads);
- otherwise they live in `$SBA_DATA_DIR/labels/<drive_id>/` (local only, never committed).

sync.json semantics (CONTRACTS §10):
    t_drive_s = offset_s + t_video_s * (1 + drift_ppm * 1e-6)
    t_drive_s = (t_mono_ms - mono0_ms) / 1000, mono0_ms = the drive's first IMU sample (after chunk assembly)
    t_ms      = clock.to_epoch(t_mono_ms)  (sba.core.detect.clocks.fit_clock, the same fit the detector uses)
so a label's `t_ms` is on the same clock as a detection's `t_ms`.
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import math
import os
from pathlib import Path

import numpy as np

from sba.config import REPO_ROOT, data_dir, env
from sba.core.detect.clocks import ClockFit, fit_clock
from sba.core.detect.resample import assemble

LABEL_COLUMNS = ("drive_id", "pass_dir", "t_video_s", "t_ms", "catalog_id", "class", "rating", "labeller", "note")
CLASSES = ("breaker", "pothole", "rumble", "other", "seen_not_crossed")
PASS_DIRS = ("fwd", "rev")


# ---------------- paths ----------------
def fixtures_dir() -> Path:
    p = Path(env("SBA_PROVE_DRIVES_DIR", str(REPO_ROOT / "data" / "drives")))
    return p if p.is_absolute() else REPO_ROOT / p


def route_polygon_path() -> Path:
    p = Path(env("SBA_ROUTE_POLYGON", str(REPO_ROOT / "data" / "route" / "route_polygon.geojson")))
    return p if p.is_absolute() else REPO_ROOT / p


def is_frozen(drive_id: str) -> bool:
    return (fixtures_dir() / drive_id / "drive.json").is_file()


def label_home(drive_id: str) -> Path:
    """Directory holding labels.csv and sync.json for this drive."""
    if is_frozen(drive_id):
        return fixtures_dir() / drive_id
    return data_dir() / "labels" / drive_id


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    tmp.write_bytes(data)
    os.replace(tmp, path)


# ---------------- sync.json ----------------
def read_sync(drive_id: str) -> dict | None:
    p = label_home(drive_id) / "sync.json"
    if not p.is_file():
        return None
    return json.loads(p.read_text())


def write_sync(drive_id: str, sync: dict) -> Path:
    for k in ("offset_s", "drift_ppm", "method"):
        if k not in sync:
            raise ValueError(f"sync.json needs {k}")
    if sync["method"] not in ("xcorr", "manual"):
        raise ValueError("method must be xcorr or manual")
    if not math.isfinite(float(sync["offset_s"])) or not math.isfinite(float(sync["drift_ppm"])):
        raise ValueError("offset_s and drift_ppm must be finite numbers")
    sync = {"offset_s": round(float(sync["offset_s"]), 4), "drift_ppm": round(float(sync["drift_ppm"]), 2),
            "method": sync["method"], "peak_ratio": sync.get("peak_ratio"),
            **{k: v for k, v in sync.items() if k not in ("offset_s", "drift_ppm", "method", "peak_ratio")}}
    sync.setdefault("t_zero", "first_imu_sample")
    p = label_home(drive_id) / "sync.json"
    _atomic_write(p, (json.dumps(sync, indent=2) + "\n").encode())
    return p


# ---------------- the drive's clock ----------------
class Timebase:
    """The drive's time axis for sync and labels: seconds of WALL time since the first IMU sample.

    Wall (epoch) time, not the phone's monotonic clock: iOS can stop `performance.now()` while the page is suspended,
    but the dashcam keeps running on wall time, so a mono-based axis put every label after a pause late by the whole
    pause (second overnight review; SIMULATED 20 s pause: 1 TP 2 FP 2 FN before, 3 TP after). The epoch mapping uses the
    detector's own piecewise clock fit, so labels and detections share one clock."""

    def __init__(self, mono0_ms: float, clock: ClockFit):
        self.mono0_ms = float(mono0_ms)
        self.clock = clock
        self.e0_ms = float(clock.to_epoch(self.mono0_ms))

    def drive_s_to_epoch_ms(self, t_drive_s):
        return self.e0_ms + 1000.0 * np.asarray(t_drive_s, dtype=float)

    def epoch_ms_to_drive_s(self, t_epoch_ms):
        return (np.asarray(t_epoch_ms, dtype=float) - self.e0_ms) / 1000.0

    def mono_to_drive_s(self, t_mono_ms):
        return (self.clock.to_epoch(np.asarray(t_mono_ms, dtype=float)) - self.e0_ms) / 1000.0


def timebase(drive: dict, imu_t_mono_ms: np.ndarray) -> Timebase:
    if len(imu_t_mono_ms) == 0:
        raise ValueError("drive has no IMU samples")
    mono0 = float(imu_t_mono_ms[0])
    fb = (float(drive["started_at"]), mono0) if drive.get("started_at") else None  # same fallback as detect/run.py
    return Timebase(mono0, fit_clock(drive.get("clock_pairs") or [], fallback=fb))


def video_to_drive_s(t_video_s, sync: dict):
    return float(sync["offset_s"]) + np.asarray(t_video_s, dtype=float) * (1.0 + float(sync.get("drift_ppm") or 0)
                                                                            * 1e-6)


def video_to_t_ms(t_video_s, sync: dict, tb: Timebase):
    return tb.drive_s_to_epoch_ms(video_to_drive_s(t_video_s, sync))


# ---------------- drive sources ----------------
def load_drive_files(drive_id: str, storage=None) -> tuple[dict, list[dict], str]:
    """(drive.json, decoded chunks, where) from the local raw store, else the frozen fixture. KeyError if neither."""
    if storage is not None and storage.exists(f"raw/{drive_id}/drive.json"):
        drive = json.loads(storage.get_bytes(f"raw/{drive_id}/drive.json"))
        keys = [k for k in storage.list(f"raw/{drive_id}/chunk-") if k.endswith(".json.gz")]
        chunks = [json.loads(gzip.decompress(storage.get_bytes(k))) for k in keys]
        return drive, chunks, "raw-store"
    d = fixtures_dir() / drive_id
    if (d / "drive.json").is_file():
        drive = json.loads((d / "drive.json").read_text())
        chunks = []
        for f in sorted(d.glob("chunk-*.json.gz")):
            with gzip.open(f, "rt") as fh:
                chunks.append(json.load(fh))
        return drive, chunks, "fixture"
    raise KeyError(drive_id)


def drive_timebase(drive: dict, chunks: list[dict]) -> tuple[Timebase, dict, dict]:
    imu, gps = assemble(chunks)
    return timebase(drive, imu["t_mono_ms"]), imu, gps


# ---------------- labels.csv ----------------
def _fmt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.3f}".rstrip("0").rstrip(".") if math.isfinite(v) else ""
    return str(v)


def normalise_row(drive_id: str, r: dict, pass_dir: str | None = None) -> dict:
    """Validate one label row (from the page or the CSV) into the SPEC §14.8 columns. Raises ValueError."""
    cls = str(r.get("class") or "").strip()
    if cls not in CLASSES:
        raise ValueError(f"class must be one of {CLASSES}, got {cls!r}")
    try:
        tv = float(r.get("t_video_s"))
    except (TypeError, ValueError):
        raise ValueError(f"t_video_s must be a number, got {r.get('t_video_s')!r}") from None
    if not math.isfinite(tv) or tv < 0:
        raise ValueError(f"t_video_s must be >= 0, got {tv}")
    pd = str(pass_dir if pass_dir is not None else (r.get("pass_dir") or "")).strip()
    if pd not in PASS_DIRS + ("",):
        raise ValueError(f"pass_dir must be fwd or rev, got {pd!r}")
    rating = r.get("rating")
    rating = "" if rating in (None, "") else str(rating).strip()
    if rating not in ("", "1", "2", "3"):
        raise ValueError(f"rating must be 1, 2, 3 or empty, got {rating!r}")
    clean = {k: " ".join(str(r.get(k) or "").split()) for k in ("catalog_id", "labeller", "note")}
    return {"drive_id": drive_id, "pass_dir": pd, "t_video_s": round(tv, 3), "t_ms": r.get("t_ms"),
            "catalog_id": clean["catalog_id"], "class": cls, "rating": rating, "labeller": clean["labeller"],
            "note": clean["note"]}


def read_labels_csv(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with open(path, newline="") as fh:
        rows = list(csv.DictReader(fh))
    out = []
    for r in rows:
        t_ms = (r.get("t_ms") or "").strip()
        out.append({**{k: (r.get(k) or "") for k in LABEL_COLUMNS},
                    "t_video_s": float(r["t_video_s"]) if (r.get("t_video_s") or "").strip() else None,
                    "t_ms": int(float(t_ms)) if t_ms else None})
    return out


def labels_csv_bytes(rows: list[dict]) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(LABEL_COLUMNS), lineterminator="\n")
    w.writeheader()
    for r in sorted(rows, key=lambda r: (r["t_video_s"] is None, r["t_video_s"] or 0.0)):
        w.writerow({k: _fmt(r.get(k)) for k in LABEL_COLUMNS})
    return buf.getvalue().encode()


def retime(rows: list[dict], sync: dict | None, tb: Timebase | None) -> list[dict]:
    """Fill t_ms from t_video_s (empty when there is no sync: `make prove` then skips the row)."""
    out = []
    for r in rows:
        t = None
        if sync is not None and tb is not None and r.get("t_video_s") is not None:
            t = int(round(float(video_to_t_ms(float(r["t_video_s"]), sync, tb))))
        out.append({**r, "t_ms": t})
    return out


def write_labels(drive_id: str, rows: list[dict], sync: dict | None, tb: Timebase | None) -> Path:
    p = label_home(drive_id) / "labels.csv"
    _atomic_write(p, labels_csv_bytes(retime(rows, sync, tb)))
    return p


def retime_existing(drive_id: str, tb: Timebase) -> int:
    """After sync.json changes: recompute t_ms in an existing labels.csv. Returns the number of rows."""
    p = label_home(drive_id) / "labels.csv"
    if not p.is_file():
        return 0
    rows = read_labels_csv(p)
    write_labels(drive_id, rows, read_sync(drive_id), tb)
    return len(rows)
