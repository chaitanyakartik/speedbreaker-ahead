"""The Sensor Logger importer on HAND-MADE zips.

MADE-UP FIXTURE, NOT A REAL EXPORT: the files, column names and units below were written by hand to exercise the
header-driven importer. No real Sensor Logger export has been checked yet (SPEC §8.1: DAY-1 MEASURE).
"""
import gzip
import json
import math
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))
import import_sensorlogger as sl  # noqa: E402
from import_drive import validate  # noqa: E402
from pipeline_helpers import fake_ports  # noqa: E402

T0_NS = 1_797_530_000_000_000_000  # made-up start time, epoch ns


def made_up_zip(tmp_path, accel_unit="g", total=True, seconds=130, gyro_header="x", loc=True, name="sl.zip"):
    """MADE-UP FIXTURE, NOT A REAL EXPORT."""
    g = 1.0 if accel_unit == "g" else 9.80665
    acc, grav, gyr, locs = [], [], [], []
    for i in range(seconds * 50):  # 50 Hz
        t = T0_NS + i * 20_000_000
        bump = 0.3 * g if i % 500 == 0 else 0.0
        if total:
            acc.append(f"{t},{i * 0.02:.2f},{-1.0 * g + bump:.5f},{0.01 * g:.5f},{0.02 * g:.5f}")
        else:
            acc.append(f"{t},{i * 0.02:.2f},{bump:.5f},{0.0:.5f},{0.0:.5f}")
            grav.append(f"{t},{i * 0.02:.2f},{-1.0 * g:.5f},{0.0:.5f},{0.0:.5f}")
        gyr.append(f"{t},{i * 0.02:.2f},0.01,0.02,0.03")
    for s in range(seconds):
        t = T0_NS + s * 1_000_000_000
        locs.append(f"{t},{s},{12.97 + s * 1e-5:.7f},{77.59:.7f},5.0,{8.0 if s else -1.0},{0.0 if s else -1.0}")
    p = tmp_path / name
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("README-made-up.txt", "MADE-UP FIXTURE, NOT A REAL EXPORT")
        if total:
            z.writestr("TotalAcceleration.csv", "time,seconds_elapsed,z,y,x\n" + "\n".join(acc))
        else:
            z.writestr("Accelerometer.csv", "time,seconds_elapsed,z,y,x\n" + "\n".join(acc))
            z.writestr("Gravity.csv", "time,seconds_elapsed,z,y,x\n" + "\n".join(grav))
        z.writestr("Gyroscope.csv", f"time,seconds_elapsed,z,y,{gyro_header}\n" + "\n".join(gyr))
        if loc:
            z.writestr("Location.csv", "time,seconds_elapsed,latitude,longitude,horizontalAccuracy,speed,bearing\n"
                       + "\n".join(locs))
    return p


@pytest.mark.parametrize("unit", ["g", "m/s2"])
def test_converts_and_detects_units(tmp_path, unit):
    drive, files = sl.convert(made_up_zip(tmp_path, accel_unit=unit), {"car": {"wheelbase_m": 2.45}})
    validate(files)
    assert drive["source"] == "sensor_logger" and drive["n_chunks"] == 3
    assert drive["client_log"][0]["accel_unit"] == unit
    assert drive["imu_rate_hz_measured"] == 50.0 and drive["vehicle"]["wheelbase_m"] == 2.45
    c0 = json.loads(gzip.decompress(files["chunk-00000.json.gz"]))
    assert len(c0["imu"]["t_mono_ms"]) == 3000 and len(c0["gps"]["lat"]) == 60
    mag = math.sqrt(c0["imu"]["ax"][1] ** 2 + c0["imu"]["ay"][1] ** 2 + c0["imu"]["az"][1] ** 2)
    assert abs(mag - 9.80665) < 0.01
    assert c0["gps"]["speed_mps"][0] is None and c0["gps"]["heading_deg"][0] is None  # negatives -> null
    assert c0["gps"]["t_epoch_ms"][1] - c0["gps"]["t_epoch_ms"][0] == 1000
    assert c0["imu"]["gx"] is None  # gyro unit not in the header -> left out
    assert "unit not stated" in drive["client_log"][0]["gyro"]


def test_accelerometer_plus_gravity_and_gyro_with_unit(tmp_path):
    drive, files = sl.convert(made_up_zip(tmp_path, total=False, gyro_header="x (rad/s)"))
    assert drive["client_log"][0]["accel_source"] == "Accelerometer + Gravity"
    c0 = json.loads(gzip.decompress(files["chunk-00000.json.gz"]))
    # header order is z, y, x: x = 0.03 rad/s
    assert c0["imu"]["gx"][0] == pytest.approx(math.degrees(0.03), abs=1e-3)
    assert c0["imu"]["gz"][0] == pytest.approx(math.degrees(0.01), abs=1e-3)


def test_deterministic_id_and_idempotent_import(tmp_path):
    p = made_up_zip(tmp_path)
    d1, f1 = sl.convert(p)
    d2, f2 = sl.convert(p)
    assert d1["drive_id"] == d2["drive_id"] and f1 == f2
    from import_drive import write_drive

    ports = fake_ports(tmp_path / "data")
    assert write_drive(ports, d1, f1)["files_written"] == 4
    assert write_drive(ports, d2, f2)["files_written"] == 0
    assert ports.store.get(f"DRIVE#{d1['drive_id']}", "META")["status"] == "uploaded"


def test_refuses_unknown_layout_listing_files(tmp_path):
    p = tmp_path / "odd.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("Magnetometer.csv", "time,x,y,z\n1,2,3,4\n")
    with pytest.raises(sl.Refused, match=r"Magnetometer\.csv \[time, x, y, z\]"):
        sl.convert(p)


def test_refuses_unknown_units(tmp_path):
    drive_zip = made_up_zip(tmp_path, accel_unit="g")
    # rescale to a magnitude that is neither g nor m/s2
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(drive_zip) as zin, zipfile.ZipFile(bad, "w") as zout:
        for n in zin.namelist():
            data = zin.read(n)
            if n == "TotalAcceleration.csv":
                lines = data.decode().splitlines()
                out = [lines[0]] + [",".join(r.split(",")[:2] + [str(float(v) * 4) for v in r.split(",")[2:]])
                                     for r in lines[1:]]
                data = "\n".join(out).encode()
            zout.writestr(n, data)
    with pytest.raises(sl.Refused, match="neither"):
        sl.convert(bad)


def test_refuses_without_location(tmp_path):
    with pytest.raises(sl.Refused, match="no Location.csv"):
        sl.convert(made_up_zip(tmp_path, loc=False))
