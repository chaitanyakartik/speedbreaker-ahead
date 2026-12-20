"""Render the 53 English clips with Amazon Polly (neural Kajal, en-IN) from the laptop. THE OWNER RUNS THIS.

`make clips-polly` (STACK-LOCAL §3.3). Uses only AWS_PROFILE=winterhacks, AWS_REGION=ap-south-1 (CLAUDE.md).
Writes $SBA_DATA_DIR/public/voice/en-IN/<id>.mp3 and $SBA_DATA_DIR/public/voice/manifest.json
(served at /voice/... by the local API). `make voice-aws` uploads the same files later.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from clip_list import english_clips  # noqa: E402

from sba.config import data_dir  # noqa: E402


def mp3_duration_ms(data: bytes) -> int:
    """Duration of a CBR/VBR MP3 by walking MPEG frame headers (no extra dependency)."""
    rates = {1: [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320],  # MPEG-1 layer III
             2: [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160]}     # MPEG-2/2.5 layer III
    srs = {3: [44100, 48000, 32000], 2: [22050, 24000, 16000], 0: [11025, 12000, 8000]}
    i, samples, sr = 0, 0, None
    if data[:3] == b"ID3":
        i = 10 + ((data[6] << 21) | (data[7] << 14) | (data[8] << 7) | data[9])
    while i + 4 <= len(data):
        if data[i] != 0xFF or (data[i + 1] & 0xE0) != 0xE0:
            i += 1
            continue
        ver = (data[i + 1] >> 3) & 3
        br_i = data[i + 2] >> 4
        sr_i = (data[i + 2] >> 2) & 3
        pad = (data[i + 2] >> 1) & 1
        if ver == 1 or br_i in (0, 15) or sr_i == 3:
            i += 1
            continue
        sr = srs[ver][sr_i]
        br = rates[1 if ver == 3 else 2][br_i] * 1000
        spf = 1152 if ver == 3 else 576
        flen = (spf // 8) * br // sr + pad
        samples += spf
        i += max(flen, 1)
    return int(round(1000 * samples / sr)) if sr else 0


def main() -> int:
    if os.environ.get("AWS_PROFILE") != "winterhacks" or os.environ.get("AWS_REGION") != "ap-south-1":
        print("refusing: run via `make clips-polly` (AWS_PROFILE=winterhacks AWS_REGION=ap-south-1)")
        return 2
    import boto3  # laptop only

    voice = os.environ.get("SBA_POLLY_VOICE", "Kajal")
    engine = os.environ.get("SBA_POLLY_ENGINE", "neural")
    polly = boto3.Session(profile_name="winterhacks", region_name="ap-south-1").client("polly")
    out = data_dir() / "public" / "voice"
    (out / "en-IN").mkdir(parents=True, exist_ok=True)
    manifest = {"schema": "sba.voice/1", "engine": f"polly-{engine}", "clips": []}
    for c in english_clips():
        r = polly.synthesize_speech(Text=c["text"], VoiceId=voice, Engine=engine, LanguageCode="en-IN",
                                    OutputFormat="mp3", SampleRate="24000")
        audio = r["AudioStream"].read()
        rel = f"voice/en-IN/{c['id']}.mp3"
        (out / "en-IN" / f"{c['id']}.mp3").write_bytes(audio)
        manifest["clips"].append({**{k: c[k] for k in ("id", "language", "text")}, "voice": voice,
                                  "engine": f"polly-{engine}", "duration_ms": mp3_duration_ms(audio),
                                  "bytes": len(audio), "sha256": hashlib.sha256(audio).hexdigest(),
                                  "file": rel, "mime": "audio/mpeg"})
        print(f"{c['id']:<14} {manifest['clips'][-1]['duration_ms']:>5} ms  {c['text']}")
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
    longest = max(x["duration_ms"] for x in manifest["clips"] if x["id"][0] in "aeg")
    print(f"wrote {len(manifest['clips'])} clips + manifest to {out}; longest first-call clip {longest} ms (t_clip)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
