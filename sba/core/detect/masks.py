"""Rejection masks (SPEC §8.5) and the imu50 mask bits (docs/CONTRACTS.md §3)."""
from __future__ import annotations

import numpy as np
from scipy.ndimage import maximum_filter1d

BIT_GPS_OK = 1
BIT_ORIENT_OK = 2
BIT_TURN = 4
BIT_BRAKING = 8
BIT_SLOW = 16
BIT_INTERP = 32
BIT_SEGMENT_BREAK = 64


def _circ_diff(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    d = np.abs((a - b) % 360.0)
    return np.where(d > 180.0, 360.0 - d, d)


def slow(speed_mps: np.ndarray, p: dict) -> np.ndarray:
    return speed_mps * 3.6 < p["masks"]["slow_kmh"]


def turn(yaw_dps: np.ndarray, heading_deg: np.ndarray, fs: float, p: dict) -> np.ndarray:
    """|yaw| > turn_yaw_dps, or GPS heading change > turn_heading_deg over turn_heading_window_s (centred)."""
    m = p["masks"]
    out = np.abs(yaw_dps) > m["turn_yaw_dps"]
    h = int(round(m["turn_heading_window_s"] * fs / 2))
    n = len(heading_deg)
    if h > 0 and n > 2 * h and np.isfinite(heading_deg).any():
        hd = np.where(np.isfinite(heading_deg), heading_deg, 0.0)
        d = np.zeros(n)
        d[h:-h] = _circ_diff(hd[2 * h:], hd[:-2 * h])
        fin = np.isfinite(heading_deg)
        d[h:-h] = np.where(fin[2 * h:] & fin[:-2 * h], d[h:-h], 0.0)
        out |= d > m["turn_heading_deg"]
    return out


def braking(dvdt: np.ndarray, fs: float, p: dict) -> np.ndarray:
    """|dv/dt| > brake_dvdt_mps2 within +-brake_window_s."""
    m = p["masks"]
    w = 2 * int(round(m["brake_window_s"] * fs)) + 1
    return maximum_filter1d(np.abs(dvdt), size=w, mode="nearest") > m["brake_dvdt_mps2"]


def braking_event_kept(window_hp: np.ndarray, fs: float, p: dict) -> bool:
    """A braking-flagged event is kept only if >= brake_hf_min_frac of its band-passed energy is above brake_hf_hz
    (a braking dive is slow; a road impact is not). SPEC §8.5."""
    from .features import band_energy_frac

    m = p["masks"]
    frac = band_energy_frac(window_hp, fs, m["brake_hf_hz"])
    return frac is not None and frac >= m["brake_hf_min_frac"]


def stationary(speed_mps: np.ndarray, fs: float, p: dict) -> np.ndarray:
    """Speed < stationary_mps for longer than stationary_s (whole runs are flagged)."""
    m = p["masks"]
    below = speed_mps < m["stationary_mps"]
    out = np.zeros_like(below)
    n = len(below)
    i = 0
    min_len = m["stationary_s"] * fs
    while i < n:
        if not below[i]:
            i += 1
            continue
        j = i
        while j < n and below[j]:
            j += 1
        if j - i > min_len:
            out[i:j] = True
        i = j
    return out


def pack_bits(gps_ok, orient_ok, turn_m, brake_m, slow_m, interp_m, brk_m) -> np.ndarray:
    n = len(gps_ok)
    bits = np.zeros(n, dtype=np.uint8)
    for arr, b in ((gps_ok, BIT_GPS_OK), (orient_ok, BIT_ORIENT_OK), (turn_m, BIT_TURN), (brake_m, BIT_BRAKING),
                   (slow_m, BIT_SLOW), (interp_m, BIT_INTERP), (brk_m, BIT_SEGMENT_BREAK)):
        bits |= np.where(np.broadcast_to(arr, (n,)), b, 0).astype(np.uint8)
    return bits
