"""Clock fit (SPEC §8.2): t_epoch = t_mono * (1 + drift) + offset, by least squares over the drive's clock pairs.

Piecewise: iOS Safari may stop `performance.now()` while the page is suspended (screen lock, app switch), so
`Date.now() - performance.now()` steps up after a pause. One straight line through all pairs would misplace every GPS
fix by up to the pause length. The pairs are therefore split wherever the epoch-minus-mono residual jumps by more than
STEP_SPLIT_MS between neighbouring pairs, and each piece gets its own fit. The recorder logs a pair on every hide and
show, so the boundary is sharp. (Found by the overnight review: a 20 s pause moved detections by up to ~50 m.)
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

DRIFT_WARN_PPM = 50.0  # SPEC §8.2: drift over 50 ppm logs a warning (the clock jumped)
STEP_SPLIT_MS = 200.0  # a residual jump larger than this between neighbouring pairs starts a new clock segment


@dataclass(frozen=True)
class _Seg:
    mono0: float   # first mono time this segment covers (-inf for the first)
    slope: float   # 1 + drift
    offset: float


@dataclass(frozen=True)
class ClockFit:
    offset_ms: float
    drift: float  # dimensionless (ppm * 1e-6), of the longest segment
    n_pairs: int
    warnings: tuple[str, ...] = ()
    segs: tuple = field(default=())

    @property
    def drift_ppm(self) -> float:
        return self.drift * 1e6

    @property
    def n_segments(self) -> int:
        return max(1, len(self.segs))

    def _all(self):
        return self.segs or (_Seg(-np.inf, 1.0 + self.drift, self.offset_ms),)

    def to_epoch(self, t_mono_ms):
        m = np.asarray(t_mono_ms, dtype=float)
        segs = self._all()
        starts = np.array([s.mono0 for s in segs])
        k = np.clip(np.searchsorted(starts, m, side="right") - 1, 0, len(segs) - 1)
        slope = np.array([s.slope for s in segs])[k]
        off = np.array([s.offset for s in segs])[k]
        return m * slope + off

    def to_mono(self, t_epoch_ms):
        e = np.asarray(t_epoch_ms, dtype=float)
        segs = self._all()
        # Epoch time at which each segment starts; a fix that falls inside a suspension gap maps to the segment before.
        e_starts = np.array([-np.inf] + [s.mono0 * s.slope + s.offset for s in segs[1:]])
        k = np.clip(np.searchsorted(e_starts, e, side="right") - 1, 0, len(segs) - 1)
        slope = np.array([s.slope for s in segs])[k]
        off = np.array([s.offset for s in segs])[k]
        return (e - off) / slope


def _fit_piece(epoch: np.ndarray, mono: np.ndarray) -> tuple[float, float]:
    if len(mono) == 1 or np.ptp(mono) < 1.0:
        return 1.0, float(np.median(epoch - mono))
    A = np.stack([mono, np.ones_like(mono)], axis=1)
    (slope, offset), *_ = np.linalg.lstsq(A, epoch, rcond=None)
    return float(slope), float(offset)


def fit_clock(clock_pairs: list, fallback: tuple[float, float] | None = None) -> ClockFit:
    """clock_pairs = [[epoch_ms, mono_ms], ...]. One pair gives offset only; none uses `fallback` = (epoch, mono)."""
    pairs = np.asarray([p for p in (clock_pairs or []) if p is not None and len(p) >= 2 and None not in p[:2]],
                       dtype=float).reshape(-1, 2)
    warnings: list[str] = []
    if len(pairs) == 0:
        if fallback is None:
            raise ValueError("no clock_pairs and no fallback: cannot map the IMU clock to epoch time")
        warnings.append("no clock_pairs: offset from started_at and the first IMU sample")
        return ClockFit(float(fallback[0] - fallback[1]), 0.0, 0, tuple(warnings))
    pairs = pairs[np.argsort(pairs[:, 1], kind="stable")]
    epoch, mono = pairs[:, 0], pairs[:, 1]
    resid = epoch - mono
    cuts = [0] + [i for i in range(1, len(pairs)) if abs(resid[i] - resid[i - 1]) > STEP_SPLIT_MS] + [len(pairs)]
    segs, best_len, best = [], -1.0, (1.0, 0.0)
    for a, b in zip(cuts[:-1], cuts[1:]):
        slope, offset = _fit_piece(epoch[a:b], mono[a:b])
        # Boundary halfway between the last pair of the previous piece and the first of this one.
        mono0 = -np.inf if a == 0 else 0.5 * (mono[a - 1] + mono[a])
        segs.append(_Seg(float(mono0), slope, offset))
        if a > 0:
            warnings.append(f"clock step {resid[a] - resid[a - 1]:+.0f} ms near mono {mono[a]:.0f} ms "
                            f"(page suspended?): fitted as a separate clock segment")
        span = float(mono[b - 1] - mono[a])
        if span > best_len:
            best_len, best = span, (slope, offset)
    drift = best[0] - 1.0
    if abs(drift) * 1e6 > DRIFT_WARN_PPM:
        warnings.append(f"clock drift {drift * 1e6:.0f} ppm > {DRIFT_WARN_PPM:.0f} ppm (the clock jumped?)")
    return ClockFit(best[1], drift, len(pairs), tuple(warnings), tuple(segs) if len(segs) > 1 else ())
