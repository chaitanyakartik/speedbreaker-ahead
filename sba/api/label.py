"""Label routes (laptop only; docs/CONTRACTS.md §11). Imported lazily by sba.api.routes, because `make bundle` leaves
sba/eval out of the Lambda zip.

BLIND (SPEC §13.2): nothing here reads or returns detections, hazards, passes, drive summaries or passenger-pad labels.
The trace is a signal (|a_v_hp| or band-passed |a|) and the GPS path, nothing derived from the detector's decisions.
"""
from __future__ import annotations

import io
import json
import math

import numpy as np
from scipy import signal

from sba import config
from sba.core.model import strip_keys
from sba.eval import labels as L

TRACE_HZ = 25.0
RAW_HP_HZ = 0.5  # display only: the detector's high-pass floor (SPEC §8.4); knuckle taps ring above 20 Hz


class LabelError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def laptop_only() -> None:
    if config.env("SBA_STORAGE", "local") != "local":
        raise LabelError(404, "laptop_only", "the label routes run on the laptop's local API only")


def _num(x, nd=3):
    if x is None:
        return None
    x = float(x)
    return round(x, nd) if math.isfinite(x) else None


def _load(ports, drive_id: str):
    try:
        return L.load_drive_files(drive_id, ports.storage)
    except KeyError:
        raise LabelError(404, "not_found", f"drive {drive_id} is neither imported nor frozen") from None


# ---------------- GET /v1/label/drives ----------------
def list_drives(ports) -> dict:
    laptop_only()
    seen: dict[str, dict] = {}
    for it in ports.store.scan_prefix("DRIVE#"):
        d = strip_keys(it)
        if d.get("drive_id"):
            seen[d["drive_id"]] = {"drive_id": d["drive_id"], "status": d.get("status"),
                                   "started_at": d.get("started_at"), "source": d.get("source"),
                                   "provenance": d.get("provenance"), "simulated": bool(d.get("simulated"))}
    fx = L.fixtures_dir()
    if fx.is_dir():
        for p in sorted(fx.iterdir()):
            if (p / "drive.json").is_file() and p.name not in seen:
                d = json.loads((p / "drive.json").read_text())
                seen[p.name] = {"drive_id": p.name, "status": "frozen_only", "started_at": d.get("started_at"),
                                "source": d.get("source"), "provenance": d.get("provenance"),
                                "simulated": bool(d.get("simulated"))}
    out = []
    for did, d in seen.items():
        home = L.label_home(did)
        sync = L.read_sync(did)
        rows = L.read_labels_csv(home / "labels.csv")
        out.append({**d, "frozen": L.is_frozen(did),
                    "processed": ports.storage.exists(f"derived/{did}/imu50.npz"),
                    "has_sync": sync is not None, "sync_method": (sync or {}).get("method"),
                    "n_labels": len(rows), "labels_in": "data/drives" if L.is_frozen(did) else "local"})
    out.sort(key=lambda d: (d.get("started_at") or 0, d["drive_id"]), reverse=True)
    return {"drives": out}


# ---------------- GET /v1/label/{id}/trace ----------------
def _bin_max_abs(t: np.ndarray, a: np.ndarray, t0: float, n: int) -> np.ndarray:
    idx = np.floor((t - t0) * TRACE_HZ).astype(np.int64)
    ok = (idx >= 0) & (idx < n) & np.isfinite(a)
    out = np.full(n, np.nan)
    np.fmax.at(out, idx[ok], np.abs(a[ok]))
    return out


def _raw_signal(t_s: np.ndarray, imu: dict) -> np.ndarray:
    """|high-passed a| at the IMU's own (measured) rate, back on the sample times: each axis is high-passed before the
    norm, so motion across gravity counts in full."""
    axes = np.stack([imu["ax"], imu["ay"], imu["az"]], axis=1)
    dt = np.diff(t_s)
    fs = 1.0 / float(np.median(dt[dt > 0])) if (dt > 0).any() else 50.0
    tg = np.arange(t_s[0], t_s[-1], 1.0 / fs)
    if len(tg) < 32:
        return np.linalg.norm(axes - np.median(axes, axis=0), axis=1)
    sos = signal.butter(2, RAW_HP_HZ, btype="high", fs=fs, output="sos")
    y = signal.sosfiltfilt(sos, np.stack([np.interp(tg, t_s, axes[:, k]) for k in range(3)], axis=1), axis=0)
    return np.interp(t_s, tg, np.linalg.norm(y, axis=1))


def trace(ports, drive_id: str) -> dict:
    laptop_only()
    drive, chunks, where = _load(ports, drive_id)
    tb, imu, gps = L.drive_timebase(drive, chunks)
    t_imu = tb.mono_to_drive_s(imu["t_mono_ms"])
    duration = float(t_imu[-1])
    n = int(math.floor(duration * TRACE_HZ)) + 1
    t_bins = np.arange(n) / TRACE_HZ
    speed = np.full(n, np.nan)
    key = f"derived/{drive_id}/imu50.npz"
    if ports.storage.exists(key):
        with np.load(io.BytesIO(ports.storage.get_bytes(key)), allow_pickle=False) as z:
            t5 = tb.epoch_ms_to_drive_s(z["t_ms"].astype(float))
            a = _bin_max_abs(t5, z["a_v_hp"].astype(float), 0.0, n)
            sp = z["speed_mps"].astype(float)
            ok = np.isfinite(sp)
            if ok.sum() >= 2:
                speed = np.interp(t_bins, t5[ok], sp[ok], left=np.nan, right=np.nan)
        source, sig = "imu50", "|a_v_hp| (m/s², vertical, high-passed; max per 40 ms)"
    else:
        a = _bin_max_abs(t_imu, _raw_signal(t_imu, imu), 0.0, n)
        source, sig = "raw", "|high-passed a| (m/s², each axis > 0.5 Hz; max per 40 ms; not processed yet)"
    tg = tb.epoch_ms_to_drive_s(gps["t_epoch_ms"]) if len(gps["t_epoch_ms"]) else np.zeros(0)
    if source == "raw" and len(tg):
        sp = gps["speed_mps"]
        ok = np.isfinite(sp)
        if ok.sum() >= 2:
            speed = np.interp(t_bins, tg[ok], sp[ok], left=np.nan, right=np.nan)
    path = [[_num(t, 2), _num(la, 7), _num(lo, 7)] for t, la, lo in zip(tg, gps["lat"], gps["lon"])
            if math.isfinite(la) and math.isfinite(lo)]
    markers = []
    for m in drive.get("markers") or []:
        if m.get("type") == "sync_tap" and m.get("t_mono_ms") is not None:
            markers.append({"type": "sync_tap", "phase": m.get("phase"),
                            "t_s": _num(tb.mono_to_drive_s(m["t_mono_ms"]), 3)})
    return {"drive_id": drive_id, "from": where, "source": source, "signal": sig, "rate_hz": TRACE_HZ,
            "t0_s": 0.0, "duration_s": _num(duration, 3), "provenance": drive.get("provenance"),
            "simulated": bool(drive.get("simulated")), "t_zero": "first_imu_sample",
            "a": [_num(x, 2) for x in a], "speed_kmh": [_num(s * 3.6, 1) for s in speed],
            "path": path, "markers": markers}


# ---------------- labels and sync ----------------
def get_labels(ports, drive_id: str) -> dict:
    laptop_only()
    _load(ports, drive_id)
    home = L.label_home(drive_id)
    return {"drive_id": drive_id, "frozen": L.is_frozen(drive_id),
            "path": _show(home / "labels.csv"), "rows": L.read_labels_csv(home / "labels.csv"),
            "sync": L.read_sync(drive_id)}


def _show(p) -> str:
    try:
        return p.resolve().relative_to(config.REPO_ROOT).as_posix()
    except ValueError:
        return str(p)


def put_labels(ports, drive_id: str, body: dict) -> dict:
    laptop_only()
    drive, chunks, _ = _load(ports, drive_id)
    rows_in = body.get("rows")
    if not isinstance(rows_in, list):
        raise LabelError(400, "bad_rows", "body must be {\"rows\": [...]}")
    pass_dir = body.get("pass_dir")
    try:
        rows = [L.normalise_row(drive_id, r if isinstance(r, dict) else {}, pass_dir) for r in rows_in]
    except ValueError as e:
        raise LabelError(400, "bad_row", str(e)) from None
    sync = L.read_sync(drive_id)
    tb = L.drive_timebase(drive, chunks)[0]
    p = L.write_labels(drive_id, rows, sync, tb)
    out = get_labels(ports, drive_id)
    out["written"] = _show(p)
    if sync is None:
        out["warning"] = ("no sync.json yet: t_ms is empty, so `make prove` skips these rows; run `make sync` or "
                          "align on the page (t), then save again")
    return out


def put_sync(ports, drive_id: str, body: dict) -> dict:
    laptop_only()
    drive, chunks, _ = _load(ports, drive_id)
    try:
        off = float(body.get("offset_s"))
        drift = float(body.get("drift_ppm") or 0.0)
    except (TypeError, ValueError):
        raise LabelError(400, "bad_sync", "offset_s (and optional drift_ppm) must be numbers") from None
    if not (math.isfinite(off) and math.isfinite(drift)):
        raise LabelError(400, "bad_sync", "offset_s and drift_ppm must be finite")
    tb = L.drive_timebase(drive, chunks)[0]
    prev = L.read_sync(drive_id) or {}
    sync = {"offset_s": off, "drift_ppm": drift, "method": "manual", "peak_ratio": None,
            "mono0_ms": round(tb.mono0_ms, 3)}
    if prev.get("method") == "xcorr":
        sync["from_xcorr_offset_s"] = prev.get("offset_s")
    elif prev.get("from_xcorr_offset_s") is not None:
        sync["from_xcorr_offset_s"] = prev["from_xcorr_offset_s"]
    L.write_sync(drive_id, sync)
    n = L.retime_existing(drive_id, tb)
    return {"drive_id": drive_id, "sync": L.read_sync(drive_id), "labels_retimed": n}
