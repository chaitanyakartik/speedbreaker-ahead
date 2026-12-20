"""Write one SIMULATED drive as an .sba.zip (docs/CONTRACTS.md §2 layout) and print its path.

    python tools/synth_drive.py [OUT_DIR_OR_ZIP] [--seed N] [--spec JSON]
Default output: ./.sba-data/synth/<drive_id>.sba.zip. The drive says SIMULATED everywhere; `make prove` refuses it.
"""
from __future__ import annotations

import argparse
import gzip
import io
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sba.sim.synth_drive import make_drive  # noqa: E402

DEFAULT_SPEC = {
    "route": [["straight", 300.0], ["turn", 90.0, 15.0], ["straight", 250.0]],
    "speed_kmh": 25.0,
    "humps": [{"at_m": 150.0}, {"at_m": 450.0}],
    "others": [{"at_m": 220.0, "len_m": 0.5, "height_m": -0.04}],
}


def write_zip(drive: dict, chunks: list[dict], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as z:
        z.writestr("drive.json", json.dumps(drive, indent=1))
        for ch in chunks:
            buf = io.BytesIO()
            with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as g:
                g.write(json.dumps(ch, separators=(",", ":")).encode())
            z.writestr(f"chunk-{ch['seq']:05d}.json.gz", buf.getvalue())
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Write one SIMULATED drive (.sba.zip)")
    ap.add_argument("out", nargs="?", default="./.sba-data/synth")
    ap.add_argument("--seed", type=int, default=17)
    ap.add_argument("--spec", default=None, help="JSON spec overriding the default (see sba/sim/synth_drive.py)")
    a = ap.parse_args(argv)
    spec = json.loads(a.spec) if a.spec else DEFAULT_SPEC
    drive, chunks, _truth = make_drive(spec, a.seed)
    out = Path(a.out)
    path = out if out.suffix == ".zip" else out / f"{drive['drive_id']}.sba.zip"
    write_zip(drive, chunks, path)
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
