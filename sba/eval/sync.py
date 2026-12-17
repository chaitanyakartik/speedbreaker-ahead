"""Dashcam video ↔ drive sync (SPEC §13.3). Pure numpy/scipy, plus stdlib `wave` for WAV input.

Clock convention (docs/CONTRACTS.md §10; `sba.eval.labels`):
    t_drive_s = offset_s + t_video_s * (1 + drift_ppm * 1e-6)
where t_drive_s is seconds since the drive's first IMU sample (mono clock) and t_video_s is the video's own time
(`video.currentTime`, the ffmpeg-extracted audio's sample time). A negative offset_s means the video started first.

Method (SPEC §13.3, with the deviations marked DEVIATION and logged in docs/LEARNINGS.md):
1. Audio: mono, band-pass 100-2,000 Hz (Butterworth order 4, zero phase), |x|, low-pass `ENV_LP_HZ`, sampled at 50 Hz.
2. Acceleration: |a| from accelerationIncludingGravity on a uniform grid at the measured IMU rate, high-pass
   `ACC_HP_HZ` (band-passed up to the IMU Nyquist), |x|, the same low-pass, sampled at 50 Hz on the drive clock.
3. The start sync tap: the strongest acceleration spike within [marker − 1 s, marker + 12 s] of the `sync_tap`
   marker with `phase: start` (the marker is written when the recorder's tap prompt opens; the prompt closes itself
   after 8 s). The template is the acceleration envelope over [spike − 1.5 s, spike + 1.5 s].
4. Expected offset: from `tap_video_s` (the owner's hint: the video time of the taps) if given; otherwise a coarse
   search of the template over the whole audio envelope (DEVIATION: SPEC names an expected offset but nothing in a
   drive gives one; the coarse search provides it).
5. Both envelopes minus their 1 s running median (clipped at 0: "onset" signals), cross-correlated (plain, scaled so a
   perfect copy scores 1; DEVIATION from a per-window normalised correlation, which let noise-only windows score like
   the taps) within ±5 s of the expected offset; peak refined by parabolic interpolation. Accept if the peak is ≥ 3× the next-best local peak ≥ 0.3 s away. DEVIATION: lags that the template's
   own autocorrelation explains (|acf| ≥ `ECHO_ACF`, i.e. the second knuckle tap of the double tap aligning with the
   first) are not "next-best" candidates; without this a clean double tap 0.3-0.6 s apart scores ≈ 2 and is always
   refused. Those echo peaks are only reported (`echo_ratio`).
6. The stop taps (`phase: stop`) give a second offset within ±5 s of the first. If the two differ by > 0.1 s across
   the drive, the linear drift correction is applied (drift_ppm ≠ 0); otherwise drift_ppm = 0 and offset_s is their
   mean. With no stop taps, or refused ones, drift_ppm = 0 and a note says so.
"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
from scipy import ndimage, signal

from sba.core.detect.resample import assemble

ENV_HZ = 50.0
AUDIO_BAND_HZ = (100.0, 2000.0)
AUDIO_WORK_HZ = 8000  # audio is resampled to this rate before filtering
ACC_HP_HZ = 5.0  # DEFAULT (design choice, not tuned): a knuckle tap is broadband; road and body motion are < 5 Hz
ENV_LP_HZ = 10.0  # DEFAULT: envelope smoothing, the same for audio and acceleration
ONSET_MEDIAN_S = 1.0  # DEFAULT: the running median removed from each envelope (engine and road background)
SEARCH_S = 5.0  # SPEC §13.3
MIN_SEP_S = 0.3  # SPEC §13.3
RATIO_MIN = 3.0  # SPEC §13.3
DRIFT_APPLY_S = 0.1  # SPEC §13.3
TAP_WINDOW_S = (-1.0, 12.0)  # around the marker; the record page's tap prompt closes itself after 8 s
TEMPLATE_S = (-1.5, 1.5)  # around the strongest spike: holds both taps of a double tap
ECHO_ACF = 0.3  # DEFAULT: |template autocorrelation| at which a lag counts as the template's own echo
MAX_DRIFT_PPM = 1000.0  # DEFAULT sanity bound: start and stop matches implying more drift than this disagree
NO_MARKER_SEARCH_S = 90.0  # no sync_tap marker (e.g. Sensor Logger): look for the taps in the first 90 s


class SyncError(ValueError):
    pass


# ---------------- audio ----------------
def read_wav(path: str | Path) -> tuple[np.ndarray, int]:
    """(mono float samples, rate) from an integer-PCM WAV (stdlib `wave`)."""
    try:
        with wave.open(str(path), "rb") as w:
            ch, sw, fs, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            raw = w.readframes(n)
    except (wave.Error, EOFError) as e:
        raise SyncError(f"{path}: not an integer-PCM WAV ({e}); convert it with "
                        f"`ffmpeg -i <video> -vn -ac 1 -ar 8000 out.wav`") from None
    nfr = len(raw) // (sw * ch)
    raw = raw[: nfr * sw * ch]
    if sw == 1:
        x = (np.frombuffer(raw, dtype=np.uint8).astype(np.float64) - 128.0) / 128.0
    elif sw == 2:
        x = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
    elif sw == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        x = np.where(v >= 1 << 23, v - (1 << 24), v).astype(np.float64) / float(1 << 23)
    elif sw == 4:
        x = np.frombuffer(raw, dtype="<i4").astype(np.float64) / float(1 << 31)
    else:
        raise SyncError(f"{path}: unsupported sample width {sw}")
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return x, int(fs)


def _lp_sos(fs: float, hz: float):
    return signal.butter(2, hz, btype="low", fs=fs, output="sos")


def audio_envelope(x: np.ndarray, fs: int) -> np.ndarray:
    """SPEC §13.3 step 1: band-pass 100-2,000 Hz, envelope at 50 Hz. Sample k is video time k / 50 s."""
    x = np.asarray(x, dtype=np.float64)
    if fs < 2 * AUDIO_BAND_HZ[1] + 100:
        raise SyncError(f"audio rate {fs} Hz is too low for a 100-2,000 Hz band (need >= 4,100 Hz)")
    if fs != AUDIO_WORK_HZ:
        g = np.gcd(int(fs), AUDIO_WORK_HZ)
        x = signal.resample_poly(x, AUDIO_WORK_HZ // g, int(fs) // g)
        fs = AUDIO_WORK_HZ
    sos = signal.butter(4, AUDIO_BAND_HZ, btype="band", fs=fs, output="sos")
    y = np.abs(signal.sosfiltfilt(sos, x))
    step = int(fs // 400)  # 8000 -> 400 Hz by block mean (an anti-alias low-pass of its own)
    n = len(y) // step
    y = y[: n * step].reshape(n, step).mean(axis=1)
    y = signal.sosfiltfilt(_lp_sos(400.0, ENV_LP_HZ), y)
    return y[:: int(400 // ENV_HZ)].copy()


# ---------------- acceleration ----------------
def accel_envelope(t_drive_s: np.ndarray, a_norm: np.ndarray) -> tuple[np.ndarray, float]:
    """SPEC §13.3: band-passed |a| envelope at 50 Hz on the drive clock. Returns (env, t of sample 0)."""
    t = np.asarray(t_drive_s, dtype=float)
    if len(t) < 10:
        raise SyncError("too few IMU samples")
    dt = np.diff(t)
    fs = 1.0 / float(np.median(dt[dt > 0]))
    tg = np.arange(t[0], t[-1], 1.0 / fs)
    a = np.interp(tg, t, a_norm)
    hi = min(0.45 * fs, 0.9 * fs / 2)
    sos = signal.butter(2, [ACC_HP_HZ, hi], btype="band", fs=fs, output="sos") if hi > ACC_HP_HZ + 1 else \
        signal.butter(2, ACC_HP_HZ, btype="high", fs=fs, output="sos")
    y = np.abs(signal.sosfiltfilt(sos, a))
    y = signal.sosfiltfilt(_lp_sos(fs, min(ENV_LP_HZ, 0.4 * fs)), y)
    t0 = float(np.ceil(t[0] * ENV_HZ) / ENV_HZ)
    te = np.arange(t0, tg[-1], 1.0 / ENV_HZ)
    return np.interp(te, tg, y), t0


# ---------------- correlation ----------------
def onset(env: np.ndarray) -> np.ndarray:
    """Envelope above its running median (clipped at 0): steady engine and road sound drop to ~0, taps stay."""
    k = int(round(ONSET_MEDIAN_S * ENV_HZ)) | 1
    return np.maximum(env - ndimage.median_filter(env, size=k, mode="nearest"), 0.0)


def xcorr(sig: np.ndarray, tpl: np.ndarray) -> np.ndarray:
    """Plain cross-correlation over valid lags, scaled so that a perfect copy of `tpl` scores 1.
    r[j] pairs tpl[0] with sig[j]. Amplitude-sensitive on purpose: a quiet stretch scores ~0, a single knock about
    half of a double tap (DEVIATION: a per-window Pearson correlation made noise-only windows score like the taps)."""
    m = len(tpl)
    if len(sig) < m:
        return np.zeros(0)
    e = float(np.dot(tpl, tpl))
    if e <= 0:
        return np.zeros(len(sig) - m + 1)
    return signal.correlate(sig, tpl, mode="valid", method="fft") / e


def _template_acf(tpl: np.ndarray) -> np.ndarray:
    full = signal.correlate(tpl, tpl, mode="full")
    return full[len(tpl) - 1:] / max(float(full[len(tpl) - 1]), 1e-12)  # acf[k], k >= 0


def _parabolic(r: np.ndarray, j: int) -> float:
    if 0 < j < len(r) - 1:
        a, b, c = r[j - 1], r[j], r[j + 1]
        d = a - 2 * b + c
        if d < 0:
            return j + 0.5 * (a - c) / d
    return float(j)


def match(env: np.ndarray, tpl: np.ndarray, j_center: float | None, search_s: float = SEARCH_S) -> dict:
    """Best lag of `tpl` in `env` within ±search_s of j_center (None: everywhere), with SPEC §13.3's test.
    `env` and `tpl` are onset signals (see `onset`)."""
    r = xcorr(env, tpl)
    if len(r) == 0:
        return {"ok": False, "reason": "the audio is shorter than the tap template"}
    if j_center is None:
        lo, hi = 0, len(r)
    else:
        w = int(round(search_s * ENV_HZ))
        lo, hi = max(0, int(round(j_center)) - w), min(len(r), int(round(j_center)) + w + 1)
        if hi - lo < 3:
            return {"ok": False, "reason": "the expected offset puts the taps outside the audio"}
    rr = r[lo:hi]
    jp = int(np.argmax(rr))
    peak = float(rr[jp])
    acf = _template_acf(tpl)
    sep = int(round(MIN_SEP_S * ENV_HZ))
    is_max = np.zeros(len(rr), dtype=bool)
    if len(rr) >= 3:
        is_max[1:-1] = (rr[1:-1] >= rr[:-2]) & (rr[1:-1] >= rr[2:])
    is_max[0] = len(rr) > 1 and rr[0] >= rr[1]
    is_max[-1] = len(rr) > 1 and rr[-1] >= rr[-2]
    lag = np.abs(np.arange(len(rr)) - jp)
    far = lag >= sep
    echo = np.zeros(len(rr), dtype=bool)
    inr = lag < len(acf)
    echo[inr] = np.abs(acf[lag[inr]]) >= ECHO_ACF
    cand = is_max & far & ~echo
    nxt = float(rr[cand].max()) if cand.any() else (float(rr[far & ~echo].max()) if (far & ~echo).any() else 0.0)
    ech = float(rr[is_max & far & echo].max()) if (is_max & far & echo).any() else 0.0
    ratio = peak / nxt if nxt > 1e-9 else float("inf")
    echo_ratio = peak / ech if ech > 1e-9 else float("inf")
    ok = peak > 0 and ratio >= RATIO_MIN
    reason = "" if ok else (f"peak ratio {ratio:.2f} < {RATIO_MIN}" if ratio < RATIO_MIN else
                            "no positive correlation")
    return {"ok": bool(ok), "reason": reason, "j": lo + _parabolic(rr, jp), "peak": peak,
            "next": nxt, "ratio": ratio, "echo_ratio": echo_ratio}


# ---------------- the drive side ----------------
def drive_accel(drive: dict, chunks: list[dict]):
    """(Timebase, t_drive_s of IMU samples, |a|) for a drive."""
    from sba.eval.labels import timebase

    imu, _gps = assemble(chunks)
    tb = timebase(drive, imu["t_mono_ms"])
    t = tb.mono_to_drive_s(imu["t_mono_ms"])
    a = np.sqrt(imu["ax"] ** 2 + imu["ay"] ** 2 + imu["az"] ** 2)
    return tb, t, a


def tap_markers(drive: dict, tb) -> dict:
    out = {}
    for m in drive.get("markers") or []:
        if m.get("type") != "sync_tap" or m.get("t_mono_ms") is None:
            continue
        ph = m.get("phase") or ("start" if "start" not in out else "stop")
        out.setdefault(ph, float(tb.mono_to_drive_s(m["t_mono_ms"])))
        if ph == "stop":
            out["stop"] = float(tb.mono_to_drive_s(m["t_mono_ms"]))  # the last stop marker wins
    return out


def _template(env, t0, t_lo, t_hi):
    i0 = max(0, int(round((t_lo - t0) * ENV_HZ)))
    i1 = min(len(env), int(round((t_hi - t0) * ENV_HZ)))
    if i1 - i0 < 5:
        raise SyncError("the tap window lies outside the recorded IMU data")
    seg = env[i0:i1]
    ip = i0 + int(np.argmax(seg))
    tp = t0 + ip / ENV_HZ
    j0 = max(0, ip + int(round(TEMPLATE_S[0] * ENV_HZ)))
    j1 = min(len(env), ip + int(round(TEMPLATE_S[1] * ENV_HZ)) + 1)
    return env[j0:j1], t0 + j0 / ENV_HZ, tp


def _coarse(env_a, tpl, t_tpl, tpl2=None, t_tpl2=None) -> dict:
    """Expected offset when no hint is given: the template over the whole audio; with stop taps, every lag is scored
    as start match + the best stop match within ±0.5 s of where that lag puts the stop taps (a lone knock rarely has a
    partner at the right distance)."""
    r1 = xcorr(env_a, tpl)
    if len(r1) == 0:
        return {"reason": "the audio is shorter than the tap template"}
    score = r1.copy()
    if tpl2 is not None:
        r2 = xcorr(env_a, tpl2)
        if len(r2):
            r2m = ndimage.maximum_filter1d(r2, size=int(ENV_HZ) | 1, mode="constant", cval=0.0)
            k = np.arange(len(r1)) + int(round((t_tpl2 - t_tpl) * ENV_HZ))
            ok = (k >= 0) & (k < len(r2m))
            score[ok] += r2m[k[ok]]
    return {"j": float(np.argmax(score))}


def sync_from_audio(drive: dict, chunks: list[dict], audio: np.ndarray, fs_audio: int,
                    tap_video_s: float | None = None) -> dict:
    """SPEC §13.3. Returns {accepted, reason, offset_s, drift_ppm, peak_ratio, ...}; never raises on a refusal.

    Convention: offset = t_tpl - j / ENV_HZ (template sample 0, at drive time t_tpl, lines up with audio sample j).
    If the drive has stop taps inside the audio and they are not found where the start taps put them, the sync is
    refused (the start match is then suspect) unless `tap_video_s` confirms the start."""
    tb, t, a = drive_accel(drive, chunks)
    env_d, t0 = accel_envelope(t, a)
    env_d = onset(env_d)
    env_a = onset(audio_envelope(audio, fs_audio))
    marks = tap_markers(drive, tb)
    notes = []
    if "start" in marks:
        lo, hi = marks["start"] + TAP_WINDOW_S[0], marks["start"] + TAP_WINDOW_S[1]
    else:
        lo, hi = t0, t0 + NO_MARKER_SEARCH_S
        notes.append(f"no start sync_tap marker: looked for the taps in the first {NO_MARKER_SEARCH_S:.0f} s")
    tpl, t_tpl, t_spike = _template(env_d, t0, lo, hi)
    base = {"t_zero": "first_imu_sample", "mono0_ms": round(tb.mono0_ms, 3), "tap_drive_s": round(t_spike, 3)}
    tpl2 = t_tpl2 = t_spike2 = None
    if "stop" in marks and marks["stop"] - marks.get("start", t0) > 30:
        try:
            tpl2, t_tpl2, t_spike2 = _template(env_d, t0, marks["stop"] + TAP_WINDOW_S[0],
                                               marks["stop"] + TAP_WINDOW_S[1])
        except SyncError as e:
            notes.append(f"stop taps: {e}")
    else:
        notes.append("no stop sync_tap marker (or it is < 30 s after the start): drift_ppm = 0, and the start "
                     "taps alone pick the offset: check it on the label page")

    if tap_video_s is not None:
        j_exp = (tap_video_s - (t_spike - t_tpl)) * ENV_HZ
    else:
        c = _coarse(env_a, tpl, t_tpl, tpl2, t_tpl2)
        if "j" not in c:
            return {**base, "accepted": False, "reason": c["reason"], "peak_ratio": None, "notes": notes}
        j_exp = c["j"]
    m1 = match(env_a, tpl, j_exp)
    if not m1["ok"]:
        return {**base, "accepted": False, "reason": f"start taps: {m1['reason']}",
                "peak_ratio": _r(m1.get("ratio")), "echo_ratio": _r(m1.get("echo_ratio")),
                "offset_s": round(t_tpl - m1["j"] / ENV_HZ, 4) if "j" in m1 else None, "notes": notes}
    o1 = t_tpl - m1["j"] / ENV_HZ
    v1 = t_spike - o1
    out = {**base, "accepted": True, "reason": "", "method": "xcorr", "peak_ratio": _r(m1["ratio"]),
           "echo_ratio": _r(m1["echo_ratio"]), "tap_video_s": round(v1, 3), "offset_start_s": round(o1, 4)}
    o, d_ppm, d_meas = o1, 0.0, None
    if tpl2 is not None:
        m2 = match(env_a, tpl2, (t_tpl2 - o1) * ENV_HZ)
        out["end_peak_ratio"] = _r(m2.get("ratio"))
        if m2["ok"]:
            o2 = t_tpl2 - m2["j"] / ENV_HZ
            v2 = t_spike2 - o2
            out["offset_end_s"] = round(o2, 4)
            d = (o2 - o1) / (v2 - v1)
            d_meas = d * 1e6
            if abs(d_meas) > MAX_DRIFT_PPM:
                return {**base, "accepted": False, "peak_ratio": out["peak_ratio"],
                        "end_peak_ratio": out["end_peak_ratio"], "offset_s": round(o1, 4), "notes": notes,
                        "reason": f"start and stop matches disagree by {abs(o2 - o1):.2f} s ({d_meas:.0f} ppm > "
                                  f"{MAX_DRIFT_PPM:.0f} ppm): at least one matched something else"}
            if abs(o2 - o1) > DRIFT_APPLY_S:
                d_ppm, o = d * 1e6, o1 - v1 * d
            else:
                o = (o1 + o2) / 2.0
                notes.append(f"start/end offsets differ by {abs(o2 - o1) * 1000:.0f} ms <= "
                             f"{DRIFT_APPLY_S * 1000:.0f} ms: no drift correction")
        elif "j" not in m2:
            notes.append("the video ends before the stop taps: drift_ppm = 0")
        elif tap_video_s is None:
            return {**base, "accepted": False, "peak_ratio": out["peak_ratio"], "end_peak_ratio": out["end_peak_ratio"],
                    "offset_s": round(o1, 4), "notes": notes,
                    "reason": f"stop taps not found where the start taps put them ({m2['reason']}): the start match "
                              "is suspect; pass --tap-video-s to confirm it"}
        else:
            notes.append(f"stop taps refused ({m2['reason']}): drift_ppm = 0 (start confirmed by --tap-video-s)")
    out.update({"offset_s": round(o, 4), "drift_ppm": round(d_ppm, 2),
                "drift_measured_ppm": None if d_meas is None else round(d_meas, 2), "notes": notes})
    return out


def _r(x):
    if x is None:
        return None
    return round(float(x), 3) if np.isfinite(x) else 999.0
