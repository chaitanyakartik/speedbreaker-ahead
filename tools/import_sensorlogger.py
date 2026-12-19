"""Convert a Sensor Logger export (zip of CSVs) into the raw drive format (CONTRACTS §1) and import it like
`import-drive`, with `"source": "sensor_logger"`. The backup recorder path (SPEC §8.1).

UNVERIFIED: no real Sensor Logger export has been seen yet. The column names and units below are a header-driven guess,
so the importer reads the headers, uses only what it recognises, and refuses anything else with a list of the files and
headers it found. Recognised (file stem, case-insensitive; columns case-insensitive):
- acceleration including gravity: `TotalAcceleration` (x, y, z); or `Accelerometer` + `Gravity` summed; or
  `Accelerometer` alone when its magnitude already includes gravity.
- `Gyroscope` (x, y, z): used only when the header states the unit (`rad/s` or `deg/s`, e.g. `x (rad/s)`);
  otherwise left out (gx/gy/gz null) and logged.
- `Location`: latitude, longitude, and optionally horizontalAccuracy | accuracy, speed, bearing | course | heading.
- time: a `time` column in epoch s / ms / us / ns (the unit is chosen by magnitude).
Acceleration units (SPEC §8.1): median |a| near 1.0 means g, near 9.8 means m/s²; anything else is refused.

usage: python tools/import_sensorlogger.py export.zip [--mount rigid] [--vehicle car]
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import re
import sys
import zipfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from import_drive import ImportError_, validate, write_drive  # noqa: E402

from sba.core.ulid import ulid_from  # noqa: E402

G = 9.80665  # standard gravity, m/s² (definition)
G_BAND = (0.8, 1.2)  # median |a| in g units: a design tolerance, not a measurement
MPS2_BAND = (G_BAND[0] * G, G_BAND[1] * G)
CHUNK_MS = 60_000.0  # SPEC §14.2: 60 s chunks


class Refused(ImportError_):
    pass


def _norm(h: str) -> str:
    return re.sub(r"\s+", "", h.strip().lower())


def _unit_hint(h: str) -> str | None:
    m = re.search(r"\(([^)]+)\)", h)
    return m.group(1).strip().lower().replace(" ", "") if m else None


def read_csvs(path: str | Path) -> dict[str, tuple[list[str], list[list[str]], str]]:
    """{file stem (lower): (header, rows, file name)} for every CSV in the zip."""
    out = {}
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            base = n.rsplit("/", 1)[-1]
            if n.endswith("/") or "__MACOSX" in n or base.startswith("._") or not base.lower().endswith(".csv"):
                continue
            text = z.read(n).decode("utf-8-sig")
            rows = list(csv.reader(io.StringIO(text)))
            if rows:
                out[base[:-4].lower()] = (rows[0], rows[1:], base)
    return out


def _describe(found) -> str:
    if not found:
        return "no CSV files"
    return "; ".join(f"{v[2]} [{', '.join(v[0])}]" for _, v in sorted(found.items()))


def _col(header: list[str], *names: str) -> int | None:
    norm = [re.sub(r"\(.*?\)", "", _norm(h)) for h in header]
    for nm in names:
        if nm.lower() in norm:
            return norm.index(nm.lower())
    return None


def _floats(rows, idx) -> np.ndarray:
    out = np.full(len(rows), np.nan)
    if idx is None:
        return out
    for i, r in enumerate(rows):
        try:
            out[i] = float(r[idx]) if idx < len(r) and r[idx] != "" else np.nan
        except ValueError:
            out[i] = np.nan
    return out


def epoch_ms(raw: np.ndarray) -> np.ndarray:
    """Epoch time in ms from s / ms / us / ns, chosen by magnitude (dates 2001-2286 in each unit)."""
    med = float(np.nanmedian(raw))
    for scale, lo in ((1e-6, 1e18), (1e-3, 1e15), (1.0, 1e12), (1e3, 1e9)):
        if lo <= med < lo * 10:
            return raw * scale
    raise Refused(f"cannot tell the unit of the time column (median {med:g}); expected epoch s/ms/us/ns")


def _xyz_block(found, stem):
    header, rows, _ = found[stem]
    it = _col(header, "time")
    ix, iy, iz = _col(header, "x"), _col(header, "y"), _col(header, "z")
    if it is None or None in (ix, iy, iz):
        return None
    t = epoch_ms(_floats(rows, it))
    xyz = np.stack([_floats(rows, ix), _floats(rows, iy), _floats(rows, iz)], axis=1)
    ok = np.isfinite(t) & np.all(np.isfinite(xyz), axis=1)
    order = np.argsort(t[ok], kind="stable")
    hint = _unit_hint(header[ix])
    return t[ok][order], xyz[ok][order], hint


def accel_with_gravity(found) -> tuple[np.ndarray, np.ndarray, str, str]:
    """(t_ms, xyz m/s², source description, unit found)."""
    def unit_of(xyz):
        med = float(np.median(np.linalg.norm(xyz, axis=1)))
        if G_BAND[0] <= med <= G_BAND[1]:
            return "g", G, med
        if MPS2_BAND[0] <= med <= MPS2_BAND[1]:
            return "m/s2", 1.0, med
        return None, None, med

    if "totalacceleration" in found:
        b = _xyz_block(found, "totalacceleration")
        if b is not None and len(b[0]):
            unit, k, med = unit_of(b[1])
            if unit is None:
                raise Refused(f"TotalAcceleration median |a| = {med:.3f}: neither ~1 g nor ~9.8 m/s²; refused")
            return b[0], b[1] * k, "TotalAcceleration", unit
    if "accelerometer" in found:
        b = _xyz_block(found, "accelerometer")
        if b is not None and len(b[0]):
            unit, k, med = unit_of(b[1])
            if unit is not None:
                return b[0], b[1] * k, "Accelerometer (already includes gravity)", unit
            if "gravity" in found:
                g = _xyz_block(found, "gravity")
                if g is not None and len(g[0]) >= 2:
                    gi = np.stack([np.interp(b[0], g[0], g[1][:, j]) for j in range(3)], axis=1)
                    tot = b[1] + gi
                    unit, k, med2 = unit_of(tot)
                    if unit is None:
                        raise Refused(f"Accelerometer + Gravity median |a| = {med2:.3f}: neither ~1 g nor "
                                      f"~9.8 m/s²; refused")
                    return b[0], tot * k, "Accelerometer + Gravity", unit
            raise Refused(f"Accelerometer median |a| = {med:.3f} (gravity removed?) and no usable Gravity.csv")
    raise Refused("no acceleration file with time, x, y, z columns")


def gyro(found, t_imu) -> tuple[list | None, str]:
    if "gyroscope" not in found:
        return None, "no Gyroscope.csv"
    b = _xyz_block(found, "gyroscope")
    if b is None or len(b[0]) < 2:
        return None, "Gyroscope.csv without time, x, y, z"
    t, xyz, hint = b
    if hint in ("rad/s", "rads-1", "radians/s"):
        k = 180.0 / np.pi
    elif hint in ("deg/s", "°/s", "dps"):
        k = 1.0
    else:
        return None, f"Gyroscope.csv unit not stated in the header ({hint!r}); gyro left out (gx/gy/gz null)"
    g = np.stack([np.interp(t_imu, t, xyz[:, j]) for j in range(3)], axis=1) * k
    return g, f"Gyroscope.csv in {hint}"


def location(found) -> dict:
    if "location" not in found:
        raise Refused("no Location.csv")
    header, rows, _ = found["location"]
    it, ila, ilo = _col(header, "time"), _col(header, "latitude", "lat"), _col(header, "longitude", "lon", "lng")
    if None in (it, ila, ilo):
        raise Refused(f"Location.csv needs time, latitude, longitude columns; header is {header}")
    t = epoch_ms(_floats(rows, it))
    lat, lon = _floats(rows, ila), _floats(rows, ilo)
    acc = _floats(rows, _col(header, "horizontalaccuracy", "accuracy", "horizontal_accuracy"))
    spd = _floats(rows, _col(header, "speed"))
    hd = _floats(rows, _col(header, "bearing", "course", "heading"))
    ok = np.isfinite(t) & np.isfinite(lat) & np.isfinite(lon)
    order = np.argsort(t[ok], kind="stable")

    def clean(a, neg_null=True):
        a = a[ok][order]
        return [None if (not np.isfinite(v) or (neg_null and v < 0)) else float(v) for v in a]

    return {"t": t[ok][order], "lat": lat[ok][order].tolist(), "lon": lon[ok][order].tolist(),
            "acc": clean(acc), "speed": clean(spd), "heading": clean(hd)}


def convert(path: str | Path, params_vehicles: dict | None = None, mount: str = "rigid",
            vehicle: str = "car") -> tuple[dict, dict[str, bytes]]:
    """Returns (drive record, {file name: bytes}) in the CONTRACTS §2 layout."""
    found = read_csvs(path)
    try:
        t_imu, acc, acc_src, unit = accel_with_gravity(found)
        gps = location(found)
    except Refused as e:
        raise Refused(f"{e}. Unrecognised Sensor Logger layout; found: {_describe(found)}") from None
    if len(t_imu) < 2 or len(gps["t"]) < 1:
        raise Refused(f"too little data (imu {len(t_imu)}, gps {len(gps['t'])}); found: {_describe(found)}")
    gyr, gyro_note = gyro(found, t_imu)
    t0 = float(min(t_imu[0], gps["t"][0]))
    mono_imu = t_imu - t0
    mono_gps = gps["t"] - t0
    dts = np.diff(t_imu)
    dt_med = float(np.median(dts))
    zip_hash = hashlib.sha256(Path(path).read_bytes()).digest()
    did = ulid_from(int(t0), zip_hash)
    n = int(max(mono_imu[-1], mono_gps[-1]) // CHUNK_MS) + 1
    files: dict[str, bytes] = {}
    for seq in range(n):
        lo, hi = seq * CHUNK_MS, (seq + 1) * CHUNK_MS
        si = (mono_imu >= lo) & (mono_imu < hi)
        sg = (mono_gps >= lo) & (mono_gps < hi)
        idx = np.nonzero(si)[0]
        gidx = np.nonzero(sg)[0]
        intervals = np.diff(t_imu, prepend=t_imu[0] - dt_med)[idx]
        chunk = {"schema": "sba.chunk/1", "drive_id": did, "seq": seq, "t0_mono_ms": lo, "t1_mono_ms": hi,
                 "imu": {"t_mono_ms": mono_imu[idx].round(3).tolist(),
                         "ax": acc[idx, 0].round(5).tolist(), "ay": acc[idx, 1].round(5).tolist(),
                         "az": acc[idx, 2].round(5).tolist(), "lax": None, "lay": None, "laz": None,
                         "gx": None if gyr is None else gyr[idx, 0].round(4).tolist(),
                         "gy": None if gyr is None else gyr[idx, 1].round(4).tolist(),
                         "gz": None if gyr is None else gyr[idx, 2].round(4).tolist(),
                         "interval_ms": intervals.round(3).tolist()},
                 "gps": {"t_epoch_ms": [int(round(gps["t"][i])) for i in gidx],
                         "t_recv_mono_ms": [round(float(mono_gps[i]), 3) for i in gidx],
                         "lat": [gps["lat"][i] for i in gidx], "lon": [gps["lon"][i] for i in gidx],
                         "acc_m": [gps["acc"][i] for i in gidx], "speed_mps": [gps["speed"][i] for i in gidx],
                         "heading_deg": [gps["heading"][i] for i in gidx]}}
        files[f"chunk-{seq:05d}.json.gz"] = gzip.compress(json.dumps(chunk, allow_nan=False).encode(), mtime=0)
    wb = (params_vehicles or {}).get(vehicle, {}).get("wheelbase_m")
    drive = {"schema": "sba.drive/1", "drive_id": did, "device_id": "d_sensorlogger_" + zip_hash.hex()[:8],
             "source": "sensor_logger", "provenance": "real", "platform": "sensor-logger", "app_version": None,
             "accel_sign": 1, "vehicle": {"class": vehicle, "wheelbase_m": wb, "label": None}, "mount": mount,
             "started_at": int(t0), "ended_at": int(round(max(t_imu[-1], gps["t"][-1]))),
             "imu_rate_hz_measured": round(1000.0 / dt_med, 2) if dt_med > 0 else None,
             "imu_interval_ms_median": round(dt_med, 3), "clock_pairs": [[int(t0), 0.0]], "n_chunks": n,
             "markers": [], "privacy_trim_m": 0, "passenger_labels": [],
             "client_log": [{"type": "import_sensorlogger", "accel_source": acc_src, "accel_unit": unit,
                             "gyro": gyro_note, "files": sorted(v[2] for v in found.values()),
                             "note": "columns and units UNVERIFIED against a real export; accel_sign assumed 1; "
                                     "clock = the export's own epoch time column; no privacy trim applied"}]}
    files["drive.json"] = json.dumps(drive, allow_nan=False).encode()
    return drive, files


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="import_sensorlogger")
    ap.add_argument("zip")
    ap.add_argument("--mount", default="rigid", choices=["rigid", "seat", "hand", "unknown"])
    ap.add_argument("--vehicle", default="car", choices=["car", "auto", "two-wheeler", "bus"])
    a = ap.parse_args(argv)
    from sba.config import load_params, make_ports

    try:
        drive, files = convert(a.zip, load_params()["vehicles"], a.mount, a.vehicle)
        validate(files)
        r = write_drive(make_ports(), drive, files)
    except (ImportError_, zipfile.BadZipFile, FileNotFoundError) as e:
        print(f"import refused: {e}", file=sys.stderr)
        return 1
    log = drive["client_log"][0]
    state = "imported" if r["files_written"] or r["drive_item_created"] else "already imported (no change)"
    print(f"{drive['drive_id']}: {state}; {drive['n_chunks']} chunks, source sensor_logger, accel from "
          f"{log['accel_source']} in {log['accel_unit']}, motion rate {drive['imu_rate_hz_measured']} Hz")
    print(f"  gyro: {log['gyro']}")
    print(f"next: make process DRIVE={drive['drive_id']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
