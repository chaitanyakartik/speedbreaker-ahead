"""Import a phone export `<drive_id>.sba.zip` (CONTRACTS §2): validate, write `raw/<drive_id>/` through the Storage
port, put the Drive item with status `uploaded`. Re-importing the same zip is a no-op.

usage: python tools/import_drive.py path/to/<drive_id>.sba.zip     (make import-drive ZIP=...)
"""
from __future__ import annotations

import gzip
import json
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sba.core.drives import item_fields  # noqa: E402
from sba.core.model import drive_key  # noqa: E402
from sba.core.ulid import is_ulid  # noqa: E402

CHUNK_RE = re.compile(r"^chunk-(\d{5})\.json\.gz$")
IGNORED = re.compile(r"(^|/)(__MACOSX/|\.DS_Store$|\._)")


class ImportError_(Exception):
    pass


def read_zip_files(path: str | Path) -> dict[str, bytes]:
    """{basename: bytes} for the drive files. Accepts the files at the root or all inside one folder."""
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if not n.endswith("/") and not IGNORED.search(n)]
        dirs = {n.rsplit("/", 1)[0] if "/" in n else "" for n in names}
        if len(dirs) > 1:
            raise ImportError_(f"expected the drive files at the zip root (CONTRACTS §2), found folders: "
                               f"{sorted(dirs)}")
        return {n.rsplit("/", 1)[-1]: z.read(n) for n in names}


def validate(files: dict[str, bytes]) -> tuple[dict, list[int]]:
    if "drive.json" not in files:
        raise ImportError_(f"no drive.json in the zip (found: {sorted(files)})")
    try:
        drive = json.loads(files["drive.json"])
    except ValueError as e:
        raise ImportError_(f"drive.json is not JSON: {e}") from None
    if drive.get("schema") != "sba.drive/1":
        raise ImportError_(f"drive.json schema is {drive.get('schema')!r}, expected 'sba.drive/1'")
    did = drive.get("drive_id")
    if not is_ulid(did):
        raise ImportError_(f"drive_id {did!r} is not a ULID")
    extra = [n for n in files if n != "drive.json" and not CHUNK_RE.match(n)]
    if extra:
        raise ImportError_(f"unexpected files in the zip: {sorted(extra)}")
    seqs = sorted(int(CHUNK_RE.match(n).group(1)) for n in files if CHUNK_RE.match(n))
    n = drive.get("n_chunks")
    if n is None:
        n = len(seqs)
    if not isinstance(n, int) or n < 1:
        raise ImportError_(f"n_chunks {n!r} is not a positive integer (or there are no chunks)")
    missing = [i for i in range(n) if i not in seqs]
    beyond = [i for i in seqs if i >= n]
    if missing or beyond:
        raise ImportError_(f"chunk sequence does not match n_chunks={n}: missing {missing}, beyond {beyond}")
    for i in seqs:
        name = f"chunk-{i:05d}.json.gz"
        try:
            c = json.loads(gzip.decompress(files[name]))
        except (OSError, ValueError) as e:
            raise ImportError_(f"{name}: not gzipped JSON ({e})") from None
        if c.get("seq", i) != i or c.get("drive_id", did) != did:
            raise ImportError_(f"{name}: header says seq={c.get('seq')} drive_id={c.get('drive_id')}")
        if not isinstance(c.get("imu"), dict) or not isinstance(c.get("gps"), dict):
            raise ImportError_(f"{name}: missing the imu or gps block")
    drive["n_chunks"] = n
    return drive, seqs


def write_drive(ports, drive: dict, files: dict[str, bytes]) -> dict:
    """Write raw/<id>/ files (skipping identical ones) and put the Drive item if absent. Returns what changed."""
    did = drive["drive_id"]
    written = 0
    if files.get("drive.json") is not None and json.loads(files["drive.json"]).get("n_chunks") != drive["n_chunks"]:
        files = {**files, "drive.json": json.dumps(drive).encode()}
    for name in sorted(files):
        key = f"raw/{did}/{name}"
        data = files[name]
        if ports.storage.exists(key) and ports.storage.get_bytes(key) == data:
            continue
        ctype = "application/json" if name.endswith(".json") else "application/gzip"
        ports.storage.put_bytes(key, data, ctype)
        written += 1
    pk, sk = drive_key(did)
    # every other drive.json field is kept as is, including the optional stage / device_name (CONTRACTS §14)
    rec = {k: v for k, v in drive.items() if k not in ("status", "run_id", "summary", "quality", "error",
                                                       "version", "listing")}
    # the growing arrays (client_log, passenger_labels, clock_pairs) stay in raw drive.json only (DynamoDB 400 KB)
    created = ports.store.put({"pk": pk, "sk": sk, **item_fields(rec), "status": "uploaded", "version": 1},
                              if_absent=True)
    return {"drive_id": did, "files_written": written, "drive_item_created": created}


def import_zip(path: str | Path, ports) -> dict:
    files = read_zip_files(path)
    drive, seqs = validate(files)
    return {**write_drive(ports, drive, files), "n_chunks": len(seqs), "source": drive.get("source"),
            "provenance": drive.get("provenance")}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: python tools/import_drive.py <drive_id>.sba.zip", file=sys.stderr)
        return 2
    from sba.config import make_ports

    try:
        r = import_zip(argv[0], make_ports())
    except (ImportError_, zipfile.BadZipFile, FileNotFoundError) as e:
        print(f"import refused: {e}", file=sys.stderr)
        return 1
    state = "imported" if r["files_written"] or r["drive_item_created"] else "already imported (no change)"
    print(f"{r['drive_id']}: {state}; {r['n_chunks']} chunks, source {r['source']}, provenance {r['provenance']}")
    print(f"next: make process DRIVE={r['drive_id']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
