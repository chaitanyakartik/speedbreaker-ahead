"""Zero-phase filters per segment (SPEC §8.4)."""
from __future__ import annotations

import numpy as np
from scipy import signal

NYQ_FRACTION = 0.9  # the high band edge is clipped to 0.9 x Nyquist when 20 Hz does not fit (25 Hz profile)


def _sos_band(fs: float, p: dict):
    f = p["filters"]
    hi = min(float(f["bp_high_hz"]), NYQ_FRACTION * fs / 2.0)
    return signal.butter(int(f["bp_order"]), [float(f["bp_low_hz"]), hi], btype="band", fs=fs, output="sos"), hi


def band_edges(fs: float, p: dict) -> tuple[float, float]:
    return float(p["filters"]["bp_low_hz"]), _sos_band(fs, p)[1]


def _per_segment(x: np.ndarray, seg: np.ndarray, sos) -> np.ndarray:
    out = np.zeros_like(x)
    for s in np.unique(seg[seg >= 0]):
        idx = np.nonzero(seg == s)[0]
        xs = x[idx]
        if len(xs) < 4:
            continue
        padlen = min(3 * (2 * len(sos) + 1), len(xs) - 1)
        out[idx] = signal.sosfiltfilt(sos, xs - np.median(xs), padlen=padlen)
    return out


def bandpass(x: np.ndarray, seg: np.ndarray, fs: float, p: dict) -> np.ndarray:
    """Butterworth band-pass bp_low..bp_high (zero-phase), each segment on its own; break samples are 0."""
    sos, _ = _sos_band(fs, p)
    return _per_segment(x, seg, sos)


def lowpass(x: np.ndarray, seg: np.ndarray, fs: float, cutoff_hz: float, order: int = 4) -> np.ndarray:
    sos = signal.butter(order, min(cutoff_hz, NYQ_FRACTION * fs / 2.0), btype="low", fs=fs, output="sos")
    out = np.zeros_like(x)
    for s in np.unique(seg[seg >= 0]):
        idx = np.nonzero(seg == s)[0]
        if len(idx) < 4:
            out[idx] = x[idx]
            continue
        padlen = min(3 * (2 * len(sos) + 1), len(idx) - 1)
        out[idx] = signal.sosfiltfilt(sos, x[idx], padlen=padlen)
    return out
