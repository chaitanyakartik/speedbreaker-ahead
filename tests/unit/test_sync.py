"""SPEC §13.3 sync on SIMULATED signals: an accel trace with two double taps, and a dashcam audio track that hears the
same taps (plus noise, distractor knocks and a clock drift) with a known offset. Nothing here is a measurement."""
import shutil
import subprocess
import wave

import numpy as np
import pytest

from sba.eval import sync as S

FS_AUDIO = 8000
T0_EPOCH = 1_797_530_000_000
MONO0 = 5000.0


def tap_shape(t, f0, tau):
    """A knuckle tap (SIMULATED): a decaying sinusoid starting at t = 0."""
    return np.where(t >= 0, np.exp(-np.clip(t, 0, None) / tau) * np.sin(2 * np.pi * f0 * t), 0.0)


def sim_drive(duration_s=300.0, taps=((10.0, 10.35), (282.0, 282.4)), markers=(8.0, 279.0), seed=1, amp=8.0,
              axis="z", touches=()):
    """SIMULATED: a 60 Hz (jittered) IMU trace, gravity on z; double taps at the given drive times (s since the first
    sample) along `axis` ("z" = along gravity, "x" = across it); `touches`: (t, amp) single accel-only spikes (a finger
    on the phone's screen) that the dashcam does not hear."""
    rng = np.random.default_rng(seed)
    n = int(duration_s * 60)
    t = np.arange(n) / 60.0 + rng.normal(0, 0.0015, n)
    t = np.sort(t)
    t[0] = 0.0
    az = 9.81 + 0.08 * rng.standard_normal(n) + 0.5 * np.sin(2 * np.pi * 1.3 * t)  # noise + body bounce
    ax = 0.05 * rng.standard_normal(n)
    ay = 0.05 * rng.standard_normal(n)
    tap = np.zeros(n)
    for pair in taps:
        for k, tt in enumerate(pair):
            tap += amp * (0.85 if k else 1.0) * tap_shape(t - tt, 22.0, 0.015)
    if axis == "z":
        az += tap
    else:
        ax += tap
    for tt, a_ in touches:
        az += a_ * tap_shape(t - tt, 18.0, 0.02)
    mono = MONO0 + t * 1000.0
    chunk = {"schema": "sba.chunk/1", "drive_id": "SIM", "seq": 0,
             "imu": {"t_mono_ms": mono.tolist(), "ax": ax.tolist(), "ay": ay.tolist(), "az": az.tolist(),
                     "lax": None, "lay": None, "laz": None, "gx": None, "gy": None, "gz": None,
                     "interval_ms": [16.7] * n},
             "gps": {"t_epoch_ms": [], "t_recv_mono_ms": [], "lat": [], "lon": [], "acc_m": [], "speed_mps": [],
                     "heading_deg": []}}
    mk = [{"t_mono_ms": MONO0 + markers[0] * 1000, "type": "sync_tap", "phase": "start"}]
    if len(markers) > 1:
        mk.append({"t_mono_ms": MONO0 + markers[1] * 1000, "type": "sync_tap", "phase": "stop"})
    drive = {"schema": "sba.drive/1", "drive_id": "SIM", "provenance": "SIMULATED", "simulated": True,
             "started_at": T0_EPOCH, "clock_pairs": [[T0_EPOCH, MONO0], [T0_EPOCH + 290_000, MONO0 + 290_000]],
             "markers": mk}
    return drive, [chunk]


def sim_audio(offset_s, drift_ppm, taps=((10.0, 10.35), (282.0, 282.4)), duration_s=345.0, seed=2, knocks=True):
    """SIMULATED dashcam audio: noise + engine hum + the taps at t_video = (t_drive - offset) / (1 + drift)."""
    rng = np.random.default_rng(seed)
    n = int(duration_s * FS_AUDIO)
    tv = np.arange(n) / FS_AUDIO
    x = 0.03 * rng.standard_normal(n) + 0.05 * np.sin(2 * np.pi * 90 * tv)
    d = drift_ppm * 1e-6
    for pair in taps:
        for k, td in enumerate(pair):
            v = (td - offset_s) / (1 + d)
            i0 = int(v * FS_AUDIO)
            seg = slice(i0, min(n, i0 + 800))
            x[seg] += (0.6 if k else 0.7) * tap_shape(tv[seg] - v, 900.0, 0.012)
    if knocks:  # single distractor knocks (bumps, a door) that are not the sync pattern
        for v in (25.0, 120.0, 200.5, 300.0):
            i0 = int(v * FS_AUDIO)
            x[i0:i0 + 800] += 0.7 * tap_shape(tv[i0:i0 + 800] - v, 700.0, 0.015)
    return x


def test_recovers_offset_and_drift():
    drive, chunks = sim_drive()
    off, dppm = -37.25, 500.0  # SIMULATED truth: the video started 37.25 s before the first IMU sample
    r = S.sync_from_audio(drive, chunks, sim_audio(off, dppm), FS_AUDIO)
    assert r["accepted"], r
    assert abs(r["offset_s"] - off) < 0.020, r
    assert r["drift_ppm"] > 0 and abs(r["drift_ppm"] - dppm) < 150, r
    assert r["peak_ratio"] >= 3.0
    # mapping check at the stop taps (video time -> drive time)
    v = (282.0 - off) / (1 + dppm * 1e-6)
    assert abs(r["offset_s"] + v * (1 + r["drift_ppm"] * 1e-6) - 282.0) < 0.020


def test_small_drift_is_not_applied_and_hint_works():
    drive, chunks = sim_drive()
    off = 4.6  # SIMULATED: the video started 4.6 s after the first IMU sample
    audio = sim_audio(off, 50.0, duration_s=300.0)
    r = S.sync_from_audio(drive, chunks, audio, FS_AUDIO)
    assert r["accepted"] and r["drift_ppm"] == 0.0, r
    assert abs(r["offset_s"] - off) < 0.020
    assert any("no drift correction" in n for n in r["notes"])
    r2 = S.sync_from_audio(drive, chunks, audio, FS_AUDIO, tap_video_s=10.0 - off + 2.0)  # a hint 2 s off
    assert r2["accepted"] and abs(r2["offset_s"] - off) < 0.020


def test_refuses_without_taps_in_audio():
    drive, chunks = sim_drive()
    audio = sim_audio(-20.0, 0.0, taps=())  # the dashcam never heard the taps (SIMULATED)
    r = S.sync_from_audio(drive, chunks, audio, FS_AUDIO)
    assert not r["accepted"], r  # the knocks are single, and no start/stop pair of them fits the drive
    assert "disagree" in r["reason"] or "start taps" in r["reason"] or "stop taps" in r["reason"]
    quiet = sim_audio(-20.0, 0.0, taps=(), knocks=False)  # only engine hum and noise
    r = S.sync_from_audio(drive, chunks, quiet, FS_AUDIO)
    assert not r["accepted"] and "start taps" in r["reason"], r
    d1, c1 = sim_drive(markers=(8.0,), taps=((10.0, 10.35),))
    r = S.sync_from_audio(d1, c1, quiet, FS_AUDIO)
    assert not r["accepted"] and "peak ratio" in r["reason"], r


def test_no_stop_marker_gives_zero_drift():
    drive, chunks = sim_drive(markers=(8.0,), taps=((10.0, 10.35),))
    r = S.sync_from_audio(drive, chunks, sim_audio(-5.0, 400.0, taps=((10.0, 10.35),), knocks=False), FS_AUDIO)
    assert r["accepted"] and r["drift_ppm"] == 0.0 and abs(r["offset_s"] + 5.0) < 0.020
    assert any("no stop" in n for n in r["notes"]) and r["global_peak_ratio"] >= 3


def test_no_stop_taps_and_loud_knocks_needs_the_hint():
    """With nothing to confirm the start taps, a knock elsewhere as loud as a tap makes the match non-unique over the
    whole audio: refused, unless the owner gives the video time of the taps."""
    drive, chunks = sim_drive(markers=(8.0,), taps=((10.0, 10.35),))
    audio = sim_audio(-5.0, 0.0, taps=((10.0, 10.35),))  # with the distractor knocks
    r = S.sync_from_audio(drive, chunks, audio, FS_AUDIO)
    assert not r["accepted"] and "--tap-video-s" in r["reason"], r
    r = S.sync_from_audio(drive, chunks, audio, FS_AUDIO, tap_video_s=15.5)  # a hint 0.5 s off
    assert r["accepted"] and abs(r["offset_s"] + 5.0) < 0.020, r


def test_taps_across_gravity():
    """A tap perpendicular to gravity barely changes |a| (~delta^2/2g); each axis is band-passed before the norm."""
    drive, chunks = sim_drive(axis="x", amp=4.0)
    r = S.sync_from_audio(drive, chunks, sim_audio(-37.25, 0.0), FS_AUDIO)
    assert r["accepted"] and abs(r["offset_s"] + 37.25) < 0.020, r


def test_phone_touches_do_not_shift_the_offset():
    """SIMULATED finger presses on the phone (the prompt's Yes at the marker, Done 6 s later), stronger than the
    knuckle taps and silent on the dashcam: the double tap is still the template; never a shifted offset."""
    for off in (-37.25, -9.0):
        drive, chunks = sim_drive(touches=((7.95, 15.0), (14.0, 15.0), (278.9, 15.0), (285.0, 15.0)))
        r = S.sync_from_audio(drive, chunks, sim_audio(off, 0.0), FS_AUDIO)
        assert (not r["accepted"]) or abs(r["offset_s"] - off) < 0.020, r
        assert r["accepted"], r


def test_double_tap_echo_is_not_the_next_best_peak():
    """Two equal taps 0.4 s apart: the cross-correlation's echo at ±0.4 s is ~half the peak (ratio ~2). SPEC's 3x rule
    alone would refuse every clean double tap; the echo exclusion (DEVIATION, LEARNINGS) keeps it acceptable."""
    tpl = np.zeros(150)
    tpl[50] = tpl[70] = 1.0
    tpl = np.convolve(tpl, np.hanning(5), "same")
    env = np.zeros(2000) + 0.01 * np.random.default_rng(0).standard_normal(2000)
    env[1000:1150] += tpl
    m = S.match(env, tpl, None)
    assert m["ok"] and abs(m["j"] - 1000) < 0.5
    assert 1.5 < m["echo_ratio"] < 2.5  # the echo is there, and reported (not a refusal)


def test_wav_reader_formats(tmp_path):
    x = 0.5 * np.sin(2 * np.pi * 440 * np.arange(800) / 8000)
    for sw, dt, scale in ((2, "<i2", 32767), (4, "<i4", 2**31 - 1)):
        p = tmp_path / f"a{sw}.wav"
        st = np.stack([x, x], axis=1)
        with wave.open(str(p), "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(sw)
            w.setframerate(8000)
            w.writeframes((st * scale).astype(dt).tobytes())
        y, fs = S.read_wav(p)
        assert fs == 8000 and len(y) == 800 and np.allclose(y, x, atol=1e-3)
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"not a wav")
    with pytest.raises(S.SyncError, match="ffmpeg"):
        S.read_wav(bad)


def test_resamples_other_audio_rates():
    drive, chunks = sim_drive(markers=(8.0,), duration_s=60, taps=((10.0, 10.35),))
    x8 = sim_audio(-3.0, 0.0, taps=((10.0, 10.35),), duration_s=60, knocks=False)
    from scipy.signal import resample_poly
    x48 = resample_poly(x8, 6, 1)
    r = S.sync_from_audio(drive, chunks, x48, 48000)
    assert r["accepted"] and abs(r["offset_s"] + 3.0) < 0.020


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_real_ffmpeg_path_on_a_simulated_mp4(tmp_path):
    """SIMULATED audio muxed into an mp4 (AAC) with a black video, then extracted with the tool's ffmpeg command."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
    import sync_drive

    drive, chunks = sim_drive(markers=(8.0,), duration_s=60, taps=((10.0, 10.35),))
    x = sim_audio(-4.0, 0.0, taps=((10.0, 10.35),), duration_s=60, knocks=False)
    wav = tmp_path / "in.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(FS_AUDIO)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    mp4 = tmp_path / "dashcam.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", "color=c=black:s=64x36:r=10:d=60",
                    "-i", str(wav), "-c:v", "libx264", "-c:a", "aac", "-ar", "48000", "-shortest", str(mp4)],
                   check=True)
    audio, fs = sync_drive.load_audio(mp4)
    r = S.sync_from_audio(drive, chunks, audio, fs)
    assert r["accepted"], r
    assert abs(r["offset_s"] + 4.0) < 0.040, r  # AAC priming/padding can shift a few ms
