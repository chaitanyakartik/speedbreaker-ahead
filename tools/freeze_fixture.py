"""`make freeze-fixture DRIVE=<id>`: copy an imported REAL drive into `data/drives/<id>/`, cropped to the route polygon.

    python tools/freeze_fixture.py DRIVE_ID [--polygon FILE] [--out-dir DIR] [--force]

Reads `raw/<id>/drive.json` + `chunk-*.json.gz` from the local store (`$SBA_DATA_DIR/raw-store/`, FsStorage) and
writes the docs/CONTRACTS.md §9 layout that `make prove` reads: `<out-dir>/<id>/drive.json` + `chunk-*.json.gz`.

Privacy crop (SPEC §3.5): every GPS fix whose position lies outside the route polygon gets `lat`, `lon`, `speed_mps`
and `heading_deg` set to null. The fix's time and accuracy stay, the IMU is untouched, every array keeps its length
(CONTRACTS §1 allows null positions). Point-in-polygon is plain even-odd ray casting on (lon, lat) (no shapely);
holes are honoured.

Refuses: a missing polygon, a SIMULATED (or non-`real`) drive, and a crop that keeps no fix at all (a wrong or
swapped polygon). Never touches an existing `labels.csv` or `sync.json` in the target folder; if the target has none
but `$SBA_DATA_DIR/labels/<id>/` does (labelled or synced before the freeze), they are copied in, since from now on
the tools and the label page read them beside the frozen drive.

Paths are injectable for tests: `--polygon` / `SBA_ROUTE_POLYGON`, `--out-dir` / `SBA_PROVE_DRIVES_DIR`,
`SBA_DATA_DIR`.
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sba.eval.labels import fixtures_dir, route_polygon_path  # noqa: E402
from sba.eval.prove import is_real  # noqa: E402

DRAW_HELP = """Draw it once (5 min):
  1. open https://geojson.io and zoom to the test loop;
  2. draw ONE polygon (the pentagon tool) around the whole loop, with ~50 m of margin, so that it does not
     reach your home or the start/end points you want private;
  3. Save -> GeoJSON, and save the file as  data/route/route_polygon.geojson  in the repo;
  4. commit it, then run make freeze-fixture DRIVE=<id> again."""


class FixtureError(Exception):
    pass


# ---------------- polygon ----------------
def load_polygon(path: Path) -> list[np.ndarray]:
    """The rings ([lon, lat] arrays, outer first) of the ONE Polygon in a GeoJSON file
    (a bare Polygon, a Feature or a FeatureCollection, as geojson.io saves)."""
    if not Path(path).is_file():
        raise FixtureError(f"route polygon not found: {path}\n{DRAW_HELP}")
    try:
        gj = json.loads(Path(path).read_text())
    except ValueError as e:
        raise FixtureError(f"{path} is not JSON: {e}") from None
    geoms = []

    def walk(o):
        if not isinstance(o, dict):
            return
        t = o.get("type")
        if t == "FeatureCollection":
            for f in o.get("features") or []:
                walk(f)
        elif t == "Feature":
            walk(o.get("geometry"))
        elif t == "GeometryCollection":
            for g in o.get("geometries") or []:
                walk(g)
        elif t is not None:
            geoms.append(o)

    walk(gj)
    polys = [g for g in geoms if g.get("type") == "Polygon"]
    if len(polys) != 1 or len(geoms) != 1:
        raise FixtureError(f"{path} must hold exactly one Polygon; found {[g.get('type') for g in geoms]}\n{DRAW_HELP}")
    rings = [np.asarray(r, dtype=float)[:, :2] for r in polys[0].get("coordinates") or []]
    if not rings or len(rings[0]) < 4:
        raise FixtureError(f"{path}: the polygon has no outer ring of at least 3 points")
    lon, lat = rings[0][:, 0], rings[0][:, 1]
    if not (np.all(np.abs(lat) <= 90) and np.all(np.abs(lon) <= 180)):
        raise FixtureError(f"{path}: coordinates out of range (GeoJSON is [lon, lat])")
    return rings


def inside(rings: list[np.ndarray], lat, lon) -> np.ndarray:
    """Even-odd ray casting over every ring (so holes are excluded). NaN positions are never inside."""
    lat = np.asarray(lat, dtype=float)
    lon = np.asarray(lon, dtype=float)
    res = np.zeros(lat.shape, dtype=bool)
    for ring in rings:
        x, y = ring[:, 0], ring[:, 1]
        x1, y1 = np.roll(x, -1), np.roll(y, -1)
        for xa, ya, xb, yb in zip(x, y, x1, y1):
            if ya == yb:
                continue
            cond = (ya > lat) != (yb > lat)
            with np.errstate(invalid="ignore", divide="ignore"):
                xcross = xa + (lat - ya) * (xb - xa) / (yb - ya)
            res ^= cond & (lon < xcross)
    return res & np.isfinite(lat) & np.isfinite(lon)


# ---------------- crop ----------------
def crop_chunk(chunk: dict, rings) -> tuple[dict, int, int]:
    """A copy of the chunk with outside fixes' positions nulled. Returns (chunk, kept, nulled)."""
    c = json.loads(json.dumps(chunk))
    g = c.get("gps") or {}
    lat = g.get("lat") or []
    lon = g.get("lon") or []
    n = len(lat)
    if len(lon) != n:
        raise FixtureError(f"chunk {c.get('seq')}: gps lat/lon lengths differ")
    la = np.array([np.nan if v is None else v for v in lat], dtype=float)
    lo = np.array([np.nan if v is None else v for v in lon], dtype=float)
    ok = inside(rings, la, lo)
    had = np.isfinite(la) & np.isfinite(lo)
    # Only positions are cropped: speed and heading are not a place, and nulling them changed the detector's slow and
    # stationary masks at the drive's ends (second overnight review, finding 2).
    for k in ("lat", "lon"):
        arr = g.get(k)
        if arr is None:
            continue
        if len(arr) != n:
            raise FixtureError(f"chunk {c.get('seq')}: gps {k} length {len(arr)} != {n}")
        g[k] = [v if ok[i] else None for i, v in enumerate(arr)]
    return c, int(ok.sum()), int((had & ~ok).sum())


def gz(obj) -> bytes:
    return gzip.compress(json.dumps(obj, separators=(",", ":")).encode(), mtime=0)


def freeze_fixture(drive_id: str, storage, polygon: Path, out_dir: Path, force: bool = False,
                   local_labels: Path | None = None) -> dict:
    rings = load_polygon(polygon)
    if not storage.exists(f"raw/{drive_id}/drive.json"):
        raise FixtureError(f"drive {drive_id} is not in the local store ({storage.root}/raw-store/raw/{drive_id}/); "
                           f"import it first: make import-drive ZIP=<{drive_id}.sba.zip>")
    drive = json.loads(storage.get_bytes(f"raw/{drive_id}/drive.json"))
    ok, why = is_real(drive)
    if not ok:
        raise FixtureError(f"refused {drive_id}: {why} (only REAL drives are frozen as test fixtures)")
    keys = sorted(k for k in storage.list(f"raw/{drive_id}/chunk-") if k.endswith(".json.gz"))
    if not keys:
        raise FixtureError(f"drive {drive_id} has no chunks in the local store")
    n_chunks = drive.get("n_chunks")
    if isinstance(n_chunks, int) and n_chunks != len(keys):
        raise FixtureError(f"drive {drive_id}: n_chunks {n_chunks} but {len(keys)} chunk files")
    target = Path(out_dir) / drive_id
    old_chunks = sorted(target.glob("chunk-*.json.gz")) if target.is_dir() else []
    if (target / "drive.json").exists() and not force:
        raise FixtureError(f"{target} already holds a frozen drive; pass --force to re-freeze it "
                           "(labels.csv and sync.json are kept)")
    chunks_out, kept, nulled = [], 0, 0
    for k in keys:
        c, a, b = crop_chunk(json.loads(gzip.decompress(storage.get_bytes(k))), rings)
        chunks_out.append((k.rsplit("/", 1)[1], c))
        kept += a
        nulled += b
    if kept == 0:
        raise FixtureError(f"the crop keeps no GPS fix of {drive_id} ({nulled} fixes nulled): is the polygon around "
                           f"this route, and is it [lon, lat] (GeoJSON order)? Nothing written.")
    drive_out = {k: v for k, v in drive.items() if k not in ("status", "run_id", "summary", "quality", "error",
                                                            "version", "pk", "sk")}
    drive_out["fixture"] = {"cropped_to": "data/route/route_polygon.geojson", "fixes_kept": kept,
                            "fixes_nulled": nulled}
    target.mkdir(parents=True, exist_ok=True)
    for f in old_chunks:
        f.unlink()
    for name, c in chunks_out:
        (target / name).write_bytes(gz(c))
    (target / "drive.json").write_text(json.dumps(drive_out, indent=2) + "\n")
    copied = []
    if local_labels is not None:
        for name in ("labels.csv", "sync.json"):
            src = Path(local_labels) / name
            if src.is_file() and not (target / name).exists():
                (target / name).write_bytes(src.read_bytes())
                copied.append(name)
    return {"copied_from_local": copied, "drive_id": drive_id, "dir": str(target), "n_chunks": len(chunks_out), "fixes_kept": kept,
            "fixes_nulled": nulled, "has_labels": (target / "labels.csv").exists(),
            "has_sync": (target / "sync.json").exists()}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python tools/freeze_fixture.py")
    ap.add_argument("drive_id")
    ap.add_argument("--polygon", default=None, help="default: $SBA_ROUTE_POLYGON or data/route/route_polygon.geojson")
    ap.add_argument("--out-dir", default=None, help="default: $SBA_PROVE_DRIVES_DIR or data/drives")
    ap.add_argument("--force", action="store_true", help="re-freeze a drive already in the out dir")
    a = ap.parse_args(argv)
    from sba.adapters.local.fs_storage import FsStorage
    from sba.config import data_dir

    polygon = Path(a.polygon) if a.polygon else route_polygon_path()
    out_dir = Path(a.out_dir) if a.out_dir else fixtures_dir()
    try:
        r = freeze_fixture(a.drive_id, FsStorage(data_dir()), polygon, out_dir, a.force,
                           local_labels=data_dir() / "labels" / a.drive_id)
    except FixtureError as e:
        print(f"freeze-fixture refused: {e}", file=sys.stderr)
        return 1
    print(f"{r['drive_id']}: frozen into {r['dir']}: {r['n_chunks']} chunks; GPS fixes kept {r['fixes_kept']}, "
          f"nulled outside the route polygon {r['fixes_nulled']}")
    if r["copied_from_local"]:
        print(f"copied {', '.join(r['copied_from_local'])} from $SBA_DATA_DIR/labels/{r['drive_id']}/ (made before the freeze)")
    print(f"next: make sync DRIVE={r['drive_id']} VIDEO=<dashcam file>   then   make label DRIVE={r['drive_id']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
