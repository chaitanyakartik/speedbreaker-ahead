"""Fixed gravity direction per drive, Tier 1 rigid mount (SPEC §8.4)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class Orientation:
    level: int  # 1 if a stable gravity estimate exists, else 0
    g_hat: np.ndarray | None  # unit vector of the (raw-sign) gravity reading, device axes
    g_norm: float  # the drive's median |a|
    n_still: int
    spread_deg: float | None  # median angle of still samples from g_hat
    mount_moved: bool
    max_window_dev_deg: float | None


def _angle_deg(u: np.ndarray, v: np.ndarray) -> np.ndarray:
    c = np.clip(np.sum(u * v, axis=-1), -1.0, 1.0)
    return np.degrees(np.arccos(c))


def still_mask(dvdt: np.ndarray, gyro_norm_dps: np.ndarray, p: dict) -> np.ndarray:
    """|dv/dt| < still_dvdt and |omega| < still_yaw. The gyro norm stands in for the yaw rate here (the up vector is not
    known yet, and |yaw| <= |omega|); a null gyro leaves only the dv/dt test."""
    o = p["orient"]
    m = np.abs(dvdt) < o["still_dvdt_mps2"]
    g = np.where(np.isfinite(gyro_norm_dps), gyro_norm_dps, 0.0)
    return m & (g < o["still_yaw_dps"])


def estimate(acc: np.ndarray, still: np.ndarray, fs: float, p: dict) -> Orientation:
    """acc: (n, 3) accelerationIncludingGravity on the grid; still: bool mask (excluding segment breaks)."""
    o = p["orient"]
    norm = np.linalg.norm(acc, axis=1)
    g_norm = float(np.median(norm)) if len(norm) else float("nan")
    idx = np.nonzero(still)[0]
    win = int(round(o["mount_check_window_s"] * fs))
    if len(idx) < max(win, 3):
        return Orientation(0, None, g_norm, int(len(idx)), None, False, None)
    med = np.median(acc[idx], axis=0)
    if np.linalg.norm(med) < 1e-6:
        return Orientation(0, None, g_norm, int(len(idx)), None, False, None)
    g_hat = med / np.linalg.norm(med)
    units = acc[idx] / np.maximum(norm[idx, None], 1e-9)
    spread = float(np.median(_angle_deg(units, g_hat[None, :])))
    if spread > o["mount_moved_deg"]:
        return Orientation(0, None, g_norm, int(len(idx)), spread, False, None)
    # mount_moved: any 10 s window (at least half still) whose median direction strays > mount_moved_deg
    max_dev = 0.0
    n = len(acc)
    for s in range(0, n, win):
        w = still[s: s + win]
        if w.sum() < win / 2:
            continue
        m = np.median(acc[s: s + win][w], axis=0)
        if np.linalg.norm(m) < 1e-6:
            continue
        max_dev = max(max_dev, float(_angle_deg(m / np.linalg.norm(m), g_hat)))
    return Orientation(1, g_hat, g_norm, int(len(idx)), spread, max_dev > o["mount_moved_deg"], max_dev)


def vertical(acc: np.ndarray, ori: Orientation) -> np.ndarray:
    """a_v = a . g_hat - |g| (level 1). Using the raw-sign g_hat makes this independent of accel_sign, since
    (s*a) . (s*g_hat) = a . g_hat. Level 0: |a| - |g| (the magnitude)."""
    if ori.level >= 1 and ori.g_hat is not None:
        return acc @ ori.g_hat - ori.g_norm
    return np.linalg.norm(acc, axis=1) - ori.g_norm


def yaw_rate(gyro: np.ndarray, ori: Orientation, accel_sign: float = 1.0) -> np.ndarray:
    """Rotation rate about up (deg/s). Level 0 or no gyro: the gyro norm (conservative), or zeros if null."""
    if not np.isfinite(gyro).any():
        return np.zeros(len(gyro))
    gy = np.where(np.isfinite(gyro), gyro, 0.0)
    if ori.level >= 1 and ori.g_hat is not None:
        return gy @ (accel_sign * ori.g_hat)
    return np.linalg.norm(gy, axis=1)
