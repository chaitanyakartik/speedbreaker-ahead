"""Fallback voice pack: the 53 English clips with macOS `say` (STACK-LOCAL §3.3, `make clips-local`). MACOS ONLY.

Use only if Amazon Polly is blocked (`make clips-polly` is the real pack). Same clip list (`tools/clip_list.py`), same
manifest shape (CONTRACTS §6), so the phone plays whichever pack the manifest names:

    say -v Rishi -o <tmp>.aiff "<text>"          (Rishi, en_IN; else another en_IN voice from `say -v '?'`)
    afconvert -f mp4f -d aac <tmp>.aiff <id>.m4a
    afinfo <id>.m4a                               (-> duration_ms)

Writes $SBA_DATA_DIR/public/voice/en-IN/<id>.m4a and $SBA_DATA_DIR/public/voice/manifest.json with
`"engine": "macos-say"` and mime `audio/mp4`; the app then labels the voice "local voice" (web/src/lib/audio.ts). This
pack never appears in the video (SPEC §7.6). It refuses to overwrite a Polly manifest unless `--force`.

The pure parts (voice choice, `afinfo` parsing, manifest building, the platform check) are tested on any OS in
tests/unit/test_clips_local.py.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from clip_list import english_clips  # noqa: E402

ENGINE = "macos-say"
MIME = "audio/mp4"
PREFERRED_VOICE = "Rishi"
TOOLS = ("say", "afconvert", "afinfo")

_VOICE_RE = re.compile(r"^(?P<name>\S.*?)\s+(?P<locale>[a-z]{2,3}[_-][A-Za-z0-9]{2,4})\s+#")
_DUR_RE = re.compile(r"estimated duration:\s*([0-9]+(?:\.[0-9]+)?)\s*sec", re.IGNORECASE)


class Refusal(Exception):
    """A clear reason not to run; main() prints it and exits 2."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def check_platform(platform: str | None = None) -> None:
    p = sys.platform if platform is None else platform
    if p != "darwin":
        raise Refusal(f"refusing: clips-local needs macOS (`say`, `afconvert`, `afinfo`); this is {p!r}. "
                      "Run it on the owner's Mac, or use `make clips-polly`.")


def parse_voices(say_list: str) -> list[tuple[str, str]]:
    """(name, locale) pairs from `say -v '?'` output, e.g. 'Rishi               en_IN    # Hello! My name is Rishi.'"""
    out = []
    for line in say_list.splitlines():
        m = _VOICE_RE.match(line.strip())
        if m:
            out.append((m.group("name").strip(), m.group("locale").replace("-", "_")))
    return out


def pick_voice(voices: list[tuple[str, str]], preferred: str = PREFERRED_VOICE) -> str | None:
    """The preferred voice if installed, else the first en_IN voice, else None (the caller refuses)."""
    for name, _ in voices:
        if name == preferred:
            return name
    for name, loc in voices:
        if loc.lower() == "en_in":
            return name
    return None


def parse_afinfo_duration_ms(afinfo_out: str) -> int:
    m = _DUR_RE.search(afinfo_out)
    if not m:
        raise ValueError("no 'estimated duration' line in afinfo output")
    return int(round(float(m.group(1)) * 1000))


def clip_entry(clip: dict, data: bytes, duration_ms: int, voice: str) -> dict:
    return {"id": clip["id"], "language": clip["language"], "text": clip["text"], "voice": voice, "engine": ENGINE,
            "duration_ms": duration_ms, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "file": f"voice/en-IN/{clip['id']}.m4a", "mime": MIME}


def build_manifest(entries: list[dict]) -> dict:
    return {"schema": "sba.voice/1", "engine": ENGINE, "clips": entries}


def existing_engine(manifest_path: Path) -> str | None:
    try:
        return json.loads(manifest_path.read_text()).get("engine")
    except (OSError, ValueError):
        return None


def _run(args: list[str]) -> str:
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Render the 53 English clips with macOS say (fallback voice pack).")
    ap.add_argument("--voice", default=PREFERRED_VOICE, help="preferred say voice (default Rishi)")
    ap.add_argument("--force", action="store_true", help="overwrite an existing Polly manifest")
    a = ap.parse_args(argv)
    try:
        check_platform()
        missing = [t for t in TOOLS if shutil.which(t) is None]
        if missing:
            raise Refusal(f"refusing: missing {', '.join(missing)} (these ship with macOS)")
        voices = parse_voices(_run(["say", "-v", "?"]))
        voice = pick_voice(voices, a.voice)
        if voice is None:
            raise Refusal(f"refusing: no {a.voice!r} voice and no en_IN voice installed. Add one in System Settings > "
                          "Accessibility > Spoken Content > System Voice > Manage Voices (English (India)).")
        from sba.config import data_dir  # imported late: the refusals above need no repo config

        out = data_dir() / "public" / "voice"
        man_path = out / "manifest.json"
        eng = existing_engine(man_path)
        if eng and eng != ENGINE and not a.force:
            raise Refusal(f"refusing: {man_path} is a {eng} pack; pass --force to replace it with the local voice")
    except Refusal as r:
        print(r.message, file=sys.stderr)
        return 2

    (out / "en-IN").mkdir(parents=True, exist_ok=True)
    if voice != a.voice:
        print(f"note: {a.voice!r} not installed; using {voice!r} (en_IN)")
    entries = []
    with tempfile.TemporaryDirectory() as td:
        for c in english_clips():
            aiff = Path(td) / f"{c['id']}.aiff"
            m4a = out / "en-IN" / f"{c['id']}.m4a"
            _run(["say", "-v", voice, "-o", str(aiff), c["text"]])
            _run(["afconvert", "-f", "mp4f", "-d", "aac", str(aiff), str(m4a)])
            dur = parse_afinfo_duration_ms(_run(["afinfo", str(m4a)]))
            entries.append(clip_entry(c, m4a.read_bytes(), dur, voice))
            print(f"{c['id']:<14} {dur:>5} ms  {c['text']}")
    man_path.write_text(json.dumps(build_manifest(entries), indent=1))
    longest = max(e["duration_ms"] for e in entries if e["id"][0] in "aeg")
    print(f"wrote {len(entries)} clips + manifest to {out} (engine {ENGINE}, voice {voice}); "
          f"longest first-call clip {longest} ms (t_clip). The app labels this pack 'local voice'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
