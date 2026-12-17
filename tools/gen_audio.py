"""Synthesise the non-voice sounds (SPEC §7.2, §7.6 "Non-voice"; STACK-LOCAL §13: made by us).

Writes `web/public/audio/{beep,tick,chime}.wav`: 24 kHz, mono, 16-bit PCM, with short raised-cosine fades so no
sound starts or ends with a click. Stdlib `wave` + numpy only, no randomness, so the bytes are deterministic and
`tests/unit/test_gen_audio.py` checks that regenerating reproduces the committed files exactly.

- beep : 880 Hz, 80 ms (SPEC §7.2 beeps).
- tick : 440 Hz, 30 ms, quieter (SPEC §7.2 "soft 440 Hz tick").
- chime: two sine notes, 660 Hz then 880 Hz 160 ms later, each with a fast attack and an exponential decay (the
  Unconfirmed / Fading chime, SPEC §7.4; the same two notes `web/src/lib/audio.ts` synthesises with oscillators).

`silent.mp3` (STACK-LOCAL §3.1) is not made here: there is no MP3 encoder in the toolchain, and audio.ts unlocks Web
Audio with a 1-sample silent buffer instead. The levels below are design choices, not measurements.

Amplitudes are EVEN integer sample values (not fractions of 32767): 880 Hz at 24 kHz hits sin = ±1 exactly, and a
fractional peak such as 0.5 * 32767 = 16383.5 sits on a rounding tie that a 1-ulp difference in another machine's sin
would flip, breaking the byte-for-byte test.

Run: `uv run --python 3.12 python tools/gen_audio.py` (or `--out DIR`).
"""
from __future__ import annotations

import argparse
import io
import wave
from pathlib import Path

import numpy as np

SR = 24_000
FADE_S = 0.005
OUT_DIR = Path(__file__).resolve().parent.parent / "web" / "public" / "audio"


def _fade(n: int, fade_n: int) -> np.ndarray:
    """1.0 with raised-cosine ramps of fade_n samples at both ends."""
    env = np.ones(n, dtype=np.float64)
    k = min(fade_n, n // 2)
    if k > 0:
        ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(k, dtype=np.float64) / k)
        env[:k] = ramp
        env[n - k:] = ramp[::-1]
    return env


def tone(freq_hz: float, dur_s: float, amp: int) -> np.ndarray:
    """amp in 16-bit sample units."""
    n = int(round(dur_s * SR))
    t = np.arange(n, dtype=np.float64) / SR
    return amp * np.sin(2.0 * np.pi * freq_hz * t) * _fade(n, int(round(FADE_S * SR)))


def beep() -> np.ndarray:
    return tone(880.0, 0.080, 16000)


def tick() -> np.ndarray:
    return tone(440.0, 0.030, 8000)


def chime() -> np.ndarray:
    total_s, note_s, attack_s, tau_s = 0.45, 0.27, 0.02, 0.06
    n = int(round(total_s * SR))
    out = np.zeros(n, dtype=np.float64)
    for f, start_s in ((660.0, 0.0), (880.0, 0.16)):
        m = int(round(note_s * SR))
        t = np.arange(m, dtype=np.float64) / SR
        env = np.where(t < attack_s, t / attack_s, np.exp(-(t - attack_s) / tau_s))
        note = 11000 * np.sin(2.0 * np.pi * f * t) * env * _fade(m, int(round(FADE_S * SR)))
        i = int(round(start_s * SR))
        out[i:i + m] += note[: n - i]
    return out * _fade(n, int(round(FADE_S * SR)))


def wav_bytes(x: np.ndarray) -> bytes:
    pcm = np.clip(np.round(x), -32768, 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


SOUNDS = {"beep": beep, "tick": tick, "chime": chime}


def render() -> dict[str, bytes]:
    return {f"{name}.wav": wav_bytes(fn()) for name, fn in SOUNDS.items()}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=OUT_DIR, help=f"output directory (default {OUT_DIR})")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    for name, data in render().items():
        (a.out / name).write_bytes(data)
        print(f"{name:<10} {len(data):>6} bytes  {(len(data) - 44) / 2 / SR * 1000:.0f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
