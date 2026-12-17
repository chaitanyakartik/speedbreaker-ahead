"""`make voice-aws` (AWS-MIGRATION §3.2, §6, M3): upload the laptop-rendered clips and manifest
(`$SBA_DATA_DIR/public/voice/**`, from `make clips-polly`) to the public bucket under `voice/`, with correct content
types, through the Storage port (`pub/voice/...` keys). Keys are deterministic, so a re-render overwrites in place.

THE OWNER RUNS THIS:  AWS_PROFILE=winterhacks AWS_REGION=ap-south-1 uv run python tools/voice_aws.py [--dry-run]
A `macos-say` pack (the labelled fallback) is uploaded only with `--allow-say`: the video never publishes it.
Every file the manifest lists must exist locally, or nothing is uploaded.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import aws_guard  # noqa: E402

TYPES = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav", ".json": "application/json",
         ".ogg": "audio/ogg"}
KEY_OK = re.compile(r"^[A-Za-z0-9._\-/]+$")


class Refused(Exception):
    pass


def plan(voice_dir: Path, allow_say: bool = False) -> list[tuple[Path, str, str]]:
    """[(file, storage key, content type)], manifest last (so a phone never sees a manifest before its clips)."""
    man = voice_dir / "manifest.json"
    if not man.is_file():
        raise Refused(f"no {man}: run `make clips-polly` first")
    m = json.loads(man.read_text())
    engine = m.get("engine", "")
    if engine != "polly-neural" and not allow_say:
        raise Refused(f"manifest engine is {engine!r}, not 'polly-neural': pass --allow-say to upload a fallback pack")
    missing = [c["file"] for c in m.get("clips") or [] if not (voice_dir.parent / c["file"]).is_file()]
    if missing:
        raise Refused(f"{len(missing)} clip(s) in the manifest are missing locally, e.g. {missing[0]}")
    out = []
    for f in sorted(p for p in voice_dir.rglob("*") if p.is_file() and p != man):
        rel = f.relative_to(voice_dir).as_posix()
        ext = f.suffix.lower()
        if ext not in TYPES or not KEY_OK.match(rel):
            continue
        out.append((f, f"pub/voice/{rel}", TYPES[ext]))
    out.append((man, "pub/voice/manifest.json", "application/json"))
    return out


def main(argv=None, storage=None) -> int:
    ap = argparse.ArgumentParser(description="upload the voice clips + manifest to the public bucket")
    ap.add_argument("--voice-dir", help="default: $SBA_DATA_DIR/public/voice")
    ap.add_argument("--allow-say", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    aws_guard.require_profile("voice_aws")
    aws_guard.load_env_aws()
    from sba.config import data_dir

    vdir = Path(a.voice_dir) if a.voice_dir else data_dir() / "public" / "voice"
    try:
        files = plan(vdir, a.allow_say)
    except Refused as e:
        print(f"refusing: {e}", file=sys.stderr)
        return 2
    if a.dry_run:
        for f, key, ct in files:
            print(f"would put {key} ({ct}, {f.stat().st_size} bytes)")
        return 0
    storage = storage or aws_guard.aws_ports().storage
    for f, key, ct in files:
        storage.put_bytes(key, f.read_bytes(), ct)
    print(f"uploaded {len(files)} file(s) to the public bucket under voice/ (manifest last)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
