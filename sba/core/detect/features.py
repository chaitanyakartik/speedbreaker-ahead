"""Event features (SPEC §8.6 table, detector levels 0/1)."""
from __future__ import annotations

import numpy as np

from .events import Event


def band_energy_frac(x: np.ndarray, fs: float, f_hz: float) -> float | None:
    """Share of the window's energy above f_hz (rfft of the mean-removed window)."""
    if len(x) < 4:
        return None
    X = np.abs(np.fft.rfft(x - np.mean(x))) ** 2
    f = np.fft.rfftfreq(len(x), 1.0 / fs)
    tot = float(X[1:].sum())
    if tot <= 0:
        return None
    return float(X[f > f_hz].sum() / tot)


def compute(ev: Event, a_hp: np.ndarray, T: np.ndarray, speed: np.ndarray, sigma: np.ndarray, wheelbase_m: float,
            fs: float, profile: str, v_floor_mps: float, p: dict) -> dict:
    e = p["events"]
    w = np.abs(a_hp[ev.i0: ev.i1])
    v = max(float(speed[ev.i_e]), v_floor_mps)
    jolt_peak = float(w.max())
    jolt_rms = float(np.sqrt(np.mean(a_hp[ev.i0: ev.i1] ** 2)))
    # the front-axle span: t_e .. t_e + front_wb_mult * wb / v
    nf = int(round(e["front_wb_mult"] * wheelbase_m / v * fs))
    f1 = min(ev.i1, ev.i_e + max(nf, 1))
    jolt_front = float(np.abs(a_hp[ev.i_e: f1]).max()) if f1 > ev.i_e else jolt_peak
    # first-hit cluster: the front-axle hit, i.e. from the start of the above-0.5T run that holds t_e until the rear
    # axle reaches the same spot (t_e + wb / v) or the window ends
    half = 0.5 * T[ev.i_e]
    s = ev.i_e
    while s > ev.i0 and abs(a_hp[s - 1]) > half:
        s -= 1
    c1 = min(ev.i1, ev.i_e + max(1, int(round(wheelbase_m / v * fs))))
    dur_s = float(np.count_nonzero(np.abs(a_hp[s:c1]) > half) / fs)
    hf = band_energy_frac(a_hp[ev.i0: ev.i1], fs, e["hf_hz"]) if profile == "hi" else None
    sb = sigma[ev.i_e]
    return {
        "jolt_peak": round(jolt_peak, 4), "jolt_front": round(jolt_front, 4), "jolt_rms": round(jolt_rms, 4),
        "dur_s": round(dur_s, 4), "hit_len_m": round(dur_s * v, 4),
        "hf_frac": None if hf is None else round(hf, 4),
        "sigma_bg": None if not np.isfinite(sb) else round(float(sb), 4),
    }
