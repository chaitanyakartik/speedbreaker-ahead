import io
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import gen_audio  # noqa: E402

COMMITTED = ROOT / "web" / "public" / "audio"


def test_regenerating_reproduces_committed_files_byte_for_byte(tmp_path):
    assert gen_audio.main(["--out", str(tmp_path)]) == 0
    for name in ("beep.wav", "tick.wav", "chime.wav"):
        assert (tmp_path / name).read_bytes() == (COMMITTED / name).read_bytes(), name


def _read(name):
    with wave.open(io.BytesIO((COMMITTED / name).read_bytes())) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 24_000)
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")


def test_format_durations_and_fades():
    beep, tick, chime = _read("beep.wav"), _read("tick.wav"), _read("chime.wav")
    assert len(beep) == 1920  # 80 ms at 24 kHz
    assert len(tick) == 720  # 30 ms
    assert len(chime) == 10800  # 450 ms
    for x in (beep, tick, chime):
        assert x[0] == 0 and abs(int(x[-1])) <= 1  # fades: no click at either end
    assert np.abs(tick).max() < np.abs(beep).max()  # the tick is the soft one


def test_beep_frequency_is_880_hz():
    x = _read("beep.wav").astype(np.float64)
    spec = np.abs(np.fft.rfft(x, n=24_000))  # 1 Hz bins
    assert abs(int(np.argmax(spec)) - 880) <= 2


def test_no_sample_sits_on_a_rounding_tie():
    # a value within 1e-6 of k + 0.5 could round differently on a machine whose sin differs by 1 ulp
    for fn in (gen_audio.beep, gen_audio.tick, gen_audio.chime):
        x = fn()
        assert np.min(np.abs(x - np.floor(x) - 0.5)) > 1e-6, fn.__name__
