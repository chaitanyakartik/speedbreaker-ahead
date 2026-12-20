"""freeze-fixture (SIMULATED drives in tmp dirs; the real data/ is only read, by the committed-fixture scan)."""
import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import freeze_fixture as ff  # noqa: E402

from sba.adapters.local.fs_storage import FsStorage  # noqa: E402

DID = "01JF8Q0000000000000000000B"
LAT0, LON0 = 12.9716, 77.5946


def poly_file(tmp_path, ring, wrap="fc", holes=()):
    geom = {"type": "Polygon", "coordinates": [ring, *holes]}
    obj = {"fc": {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": geom}]},
           "feature": {"type": "Feature", "properties": {}, "geometry": geom}, "bare": geom}[wrap]
    p = tmp_path / "route_polygon.geojson"
    p.write_text(json.dumps(obj))
    return p


def box(lon0, lat0, lon1, lat1):
    return [[lon0, lat0], [lon1, lat0], [lon1, lat1], [lon0, lat1], [lon0, lat0]]


def put_drive(storage, provenance="real", n_chunks=2, simulated=None):
    """SIMULATED test data (labelled `real` only so the refusal check lets it through; it lives in a tmp dir)."""
    drive = {"schema": "sba.drive/1", "drive_id": DID, "source": "pwa", "provenance": provenance,
             "n_chunks": n_chunks, "started_at": 1797530000000, "clock_pairs": [[1797530000000, 0.0]],
             "markers": [{"t_mono_ms": 1000.0, "type": "sync_tap", "phase": "start"}], "status": "uploaded"}
    if simulated is not None:
        drive["simulated"] = simulated
    storage.put_bytes(f"raw/{DID}/drive.json", json.dumps(drive).encode())
    for seq in range(n_chunks):
        m = 10
        lon = [LON0 + 0.001 * (seq * m + i) for i in range(m)]  # walks east, 0.001 deg per fix
        lon[3] = None  # an already-trimmed fix
        c = {"schema": "sba.chunk/1", "drive_id": DID, "seq": seq,
             "imu": {"t_mono_ms": [seq * 60000.0 + i * 20 for i in range(5)], "ax": [0.0] * 5, "ay": [0.0] * 5,
                     "az": [9.8] * 5, "lax": None, "lay": None, "laz": None, "gx": None, "gy": None, "gz": None,
                     "interval_ms": [20] * 5},
             "gps": {"t_epoch_ms": [1797530000000 + (seq * m + i) * 1000 for i in range(m)],
                     "t_recv_mono_ms": [(seq * m + i) * 1000.0 for i in range(m)],
                     "lat": [LAT0] * m, "lon": lon, "acc_m": [5.0] * m, "speed_mps": [8.0] * m,
                     "heading_deg": [90.0] * m}}
        storage.put_bytes(f"raw/{DID}/chunk-{seq:05d}.json.gz", gzip.compress(json.dumps(c).encode()))
    return drive


def read_chunks(d):
    return [json.loads(gzip.decompress(f.read_bytes())) for f in sorted(d.glob("chunk-*.json.gz"))]


@pytest.mark.parametrize("wrap", ["fc", "feature", "bare"])
def test_crop_nulls_outside_keeps_lengths(tmp_path, wrap):
    st = FsStorage(tmp_path / "store")
    put_drive(st)
    # covers fixes 0..9 of the 20 (lon LON0 .. LON0+0.0095)
    poly = poly_file(tmp_path, box(LON0 - 0.0005, LAT0 - 0.001, LON0 + 0.0095, LAT0 + 0.001), wrap)
    out = tmp_path / "drives"
    r = ff.freeze_fixture(DID, st, poly, out)
    assert r["fixes_kept"] == 9 and r["fixes_nulled"] == 9  # fix 3 of each chunk was already null
    chunks = read_chunks(out / DID)
    assert len(chunks) == 2
    for c in chunks:
        g = c["gps"]
        assert len({len(g[k]) for k in g}) == 1
        assert c["imu"]["az"] == [9.8] * 5
    g1 = chunks[1]["gps"]
    assert g1["lat"] == [None] * 10 and g1["lon"] == [None] * 10  # positions cropped
    assert None not in g1["speed_mps"] and None not in g1["heading_deg"]  # speed and heading kept (not a place)
    assert g1["acc_m"] == [5.0] * 10 and g1["t_epoch_ms"][0] == 1797530010000
    drive = json.loads((out / DID / "drive.json").read_text())
    assert "status" not in drive and drive["fixture"]["fixes_nulled"] == 9
    assert drive["markers"][0]["phase"] == "start"
    rings = ff.load_polygon(poly)
    for c in chunks:
        la = np.array([np.nan if v is None else v for v in c["gps"]["lat"]], dtype=float)
        lo = np.array([np.nan if v is None else v for v in c["gps"]["lon"]], dtype=float)
        has = np.isfinite(la)
        assert ff.inside(rings, la[has], lo[has]).all()


def test_refusals(tmp_path):
    st = FsStorage(tmp_path / "store")
    out = tmp_path / "drives"
    with pytest.raises(ff.FixtureError, match="geojson.io"):
        ff.freeze_fixture(DID, st, tmp_path / "missing.geojson", out)
    poly = poly_file(tmp_path, box(LON0 - 1, LAT0 - 1, LON0 + 1, LAT0 + 1))
    with pytest.raises(ff.FixtureError, match="import it first"):
        ff.freeze_fixture(DID, st, poly, out)
    put_drive(st, provenance="SIMULATED", simulated=True)
    with pytest.raises(ff.FixtureError, match="simulated"):
        ff.freeze_fixture(DID, st, poly, out)
    put_drive(st)
    far = poly_file(tmp_path, box(0, 0, 1, 1))
    with pytest.raises(ff.FixtureError, match="keeps no GPS fix"):
        ff.freeze_fixture(DID, st, far, out)
    assert not (out / DID).exists()


def test_refreeze_needs_force_and_keeps_labels(tmp_path):
    st = FsStorage(tmp_path / "store")
    put_drive(st)
    poly = poly_file(tmp_path, box(LON0 - 1, LAT0 - 1, LON0 + 1, LAT0 + 1))
    out = tmp_path / "drives"
    ff.freeze_fixture(DID, st, poly, out)
    (out / DID / "labels.csv").write_text("drive_id\n")
    (out / DID / "sync.json").write_text("{}")
    with pytest.raises(ff.FixtureError, match="--force"):
        ff.freeze_fixture(DID, st, poly, out)
    r = ff.freeze_fixture(DID, st, poly, out, force=True)
    assert r["has_labels"] and r["has_sync"]
    assert (out / DID / "labels.csv").read_text() == "drive_id\n"


def test_copies_labels_made_before_the_freeze(tmp_path):
    st = FsStorage(tmp_path / "store")
    put_drive(st)
    poly = poly_file(tmp_path, box(LON0 - 1, LAT0 - 1, LON0 + 1, LAT0 + 1))
    local = tmp_path / "store" / "labels" / DID
    local.mkdir(parents=True)
    (local / "sync.json").write_text('{"offset_s": -3.0}')
    r = ff.freeze_fixture(DID, st, poly, tmp_path / "drives", local_labels=local)
    assert r["copied_from_local"] == ["sync.json"]
    assert (tmp_path / "drives" / DID / "sync.json").read_text() == '{"offset_s": -3.0}'


def test_polygon_shapes(tmp_path):
    p = tmp_path / "two.geojson"
    p.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [box(0, 0, 1, 1)]}},
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [0, 0]}}]}))
    with pytest.raises(ff.FixtureError, match="exactly one Polygon"):
        ff.load_polygon(p)
    # a hole is excluded; a concave (L-shaped) ring works
    hole = poly_file(tmp_path, box(0, 0, 10, 10), "bare", holes=[box(4, 4, 6, 6)])
    rings = ff.load_polygon(hole)
    assert ff.inside(rings, [1, 5, 9], [1, 5, 9]).tolist() == [True, False, True]
    ell = poly_file(tmp_path, [[0, 0], [10, 0], [10, 2], [2, 2], [2, 10], [0, 10], [0, 0]], "bare")
    rings = ff.load_polygon(ell)
    # (lat, lon): inside the foot, inside the leg, in the notch
    assert ff.inside(rings, [1, 8, 8], [8, 1, 8]).tolist() == [True, True, False]
    assert not ff.inside(rings, [np.nan], [1]).any()


def test_cli_uses_env_paths(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SBA_DATA_DIR", str(tmp_path / "store"))
    monkeypatch.setenv("SBA_PROVE_DRIVES_DIR", str(tmp_path / "drives"))
    monkeypatch.setenv("SBA_ROUTE_POLYGON", str(tmp_path / "nope.geojson"))
    assert ff.main([DID]) == 1
    assert "data/route/route_polygon.geojson" in capsys.readouterr().err
    put_drive(FsStorage(tmp_path / "store"))
    monkeypatch.setenv("SBA_ROUTE_POLYGON", str(poly_file(tmp_path, box(LON0 - 1, LAT0 - 1, LON0 + 1, LAT0 + 1))))
    assert ff.main([DID]) == 0
    assert (tmp_path / "drives" / DID / "chunk-00001.json.gz").exists()


def test_committed_fixtures_inside_route_polygon():
    """SPEC §3.5: no committed GPS fix lies outside data/route/route_polygon.geojson."""
    drives = ROOT / "data" / "drives"
    chunk_files = sorted(drives.glob("*/chunk-*.json.gz"))
    poly = ROOT / "data" / "route" / "route_polygon.geojson"
    if not chunk_files:
        return  # nothing committed yet: vacuously true
    if not poly.exists():
        pytest.fail(f"{len(chunk_files)} committed chunk file(s) but no {poly.relative_to(ROOT)}: "
                    "commit the route polygon (freeze-fixture crops to it)")
    rings = ff.load_polygon(poly)
    bad = []
    for f in chunk_files:
        g = json.loads(gzip.decompress(f.read_bytes())).get("gps") or {}
        la = np.array([np.nan if v is None else v for v in g.get("lat") or []], dtype=float)
        lo = np.array([np.nan if v is None else v for v in g.get("lon") or []], dtype=float)
        has = np.isfinite(la) | np.isfinite(lo)
        n_out = int((has & ~ff.inside(rings, la, lo)).sum())
        if n_out:
            bad.append(f"{f.relative_to(ROOT)}: {n_out} fix(es) outside")
    assert not bad, "\n".join(bad)
