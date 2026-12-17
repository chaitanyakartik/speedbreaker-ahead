"""Clock fit (SPEC §8.2): t_epoch = t_mono * (1 + drift) + offset, by least squares over the drive's clock pairs."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

DRIFT_WARN_PPM = 50.0  # SPEC §8.2: drift over 50 ppm logs a warning (the clock jumped)


@dataclass(frozen=True)
class ClockFit:
    offset_ms: float
    drift: float  # dimensionless (ppm * 1e-6)
    n_pairs: int
    warnings: tuple[str, ...] = ()

    @property
    def drift_ppm(self) -> float:
        return self.drift * 1e6

    def to_epoch(self, t_mono_ms):
        return np.asarray(t_mono_ms, dtype=float) * (1.0 + self.drift) + self.offset_ms

    def to_mono(self, t_epoch_ms):
        return (np.asarray(t_epoch_ms, dtype=float) - self.offset_ms) / (1.0 + self.drift)


def fit_clock(clock_pairs: list, fallback: tuple[float, float] | None = None) -> ClockFit:
    """clock_pairs = [[epoch_ms, mono_ms], ...]. One pair gives offset only; none uses `fallback` = (epoch, mono)."""
    pairs = np.asarray([p for p in (clock_pairs or []) if p is not None and len(p) >= 2], dtype=float).reshape(-1, 2)
    warnings: list[str] = []
    if len(pairs) == 0:
        if fallback is None:
            raise ValueError("no clock_pairs and no fallback: cannot map the IMU clock to epoch time")
        warnings.append("no clock_pairs: offset from started_at and the first IMU sample")
        return ClockFit(float(fallback[0] - fallback[1]), 0.0, 0, tuple(warnings))
    epoch, mono = pairs[:, 0], pairs[:, 1]
    if len(pairs) == 1 or np.ptp(mono) < 1.0:
        return ClockFit(float(np.median(epoch - mono)), 0.0, len(pairs), ())
    A = np.stack([mono, np.ones_like(mono)], axis=1)
    (slope, offset), *_ = np.linalg.lstsq(A, epoch, rcond=None)
    drift = float(slope - 1.0)
    if abs(drift) * 1e6 > DRIFT_WARN_PPM:
        warnings.append(f"clock drift {drift * 1e6:.0f} ppm > {DRIFT_WARN_PPM:.0f} ppm (the clock jumped?)")
    return ClockFit(float(offset), drift, len(pairs), tuple(warnings))
