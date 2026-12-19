"""Background, threshold, triggers and event windows (SPEC §8.6 steps 1-5)."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

MAD_SCALE = 1.4826  # MAD -> sigma for a normal distribution (SPEC §8.6)


@dataclass
class Event:
    i_e: int  # first trigger (event time t_e)
    i_last: int  # last trigger
    i0: int  # window start (inclusive)
    i1: int  # window end (exclusive)
    seg: int
    triggers: list = field(default_factory=list)
    rough: bool = False


def sigma_bg(a: np.ndarray, exclude: np.ndarray, fs: float, p: dict) -> np.ndarray:
    """1.4826 * MAD of `a` over the trailing bg_window_s, excluding the last bg_exclude_last_s and `exclude`d samples
    (slow, stationary, turning, braking, interpolated, segment breaks: SPEC §8.6 "masked samples").
    Evaluated every bg_update_s and held in between (fast enough for a 20-minute drive).

    A window needs at least bg_min_history_s of unmasked samples. Where it has less (the drive start, or just after a
    stop), the drive-level value (MAD over every unmasked sample of the drive) is used instead of the T_min floor:
    a too-short window right after a pull-away gave far too low a background and false bump_unknown events
    (overnight review, finding 2; LEARNINGS). NaN only if the whole drive has too few unmasked samples."""
    e = p["events"]
    n = len(a)
    upd = max(1, int(round(e["bg_update_s"] * fs)))
    w = int(round(e["bg_window_s"] * fs))
    x = int(round(e["bg_exclude_last_s"] * fs))
    need = max(upd, int(round(e.get("bg_min_history_s", 10.0) * fs)))
    keep_all = a[~exclude]
    drive_sig = MAD_SCALE * float(np.median(np.abs(keep_all - np.median(keep_all)))) if len(keep_all) >= need \
        else np.nan
    out = np.full(n, drive_sig)
    for k in range(0, n, upd):
        lo, hi = max(0, k - w), k - x
        if hi - lo < need:
            continue
        seg = a[lo:hi][~exclude[lo:hi]]
        if len(seg) < need:
            continue
        med = np.median(seg)
        out[k: k + upd] = MAD_SCALE * np.median(np.abs(seg - med))
    return out


def threshold(sig: np.ndarray, turn_m: np.ndarray, k_thresh: float, p: dict) -> np.ndarray:
    e, m = p["events"], p["masks"]
    base = np.where(np.isfinite(sig), np.maximum(e["T_min_mps2"], e["k_sigma"] * np.nan_to_num(sig)), e["T_min_mps2"])
    return base * k_thresh * np.where(turn_m, m["turn_thresh_mult"], 1.0)


def windows(trig: np.ndarray, seg: np.ndarray, speed: np.ndarray, wheelbase_m: float, fs: float, p: dict,
            v_floor_mps: float) -> list[Event]:
    """Group trigger samples into events: triggers closer than max(merge_min_s, merge_wb_mult * wb / v) merge, never
    across a segment break; window = first - pad_s .. last + pad_s, clipped to the segment."""
    e = p["events"]
    idx = np.nonzero(trig)[0]
    if len(idx) == 0:
        return []
    pad = int(round(e["pad_s"] * fs))
    groups: list[list[int]] = [[int(idx[0])]]
    for i in idx[1:]:
        last = groups[-1][-1]
        v = max(float(speed[last]), v_floor_mps)
        gap_s = max(e["merge_min_s"], e["merge_wb_mult"] * wheelbase_m / v)
        if seg[i] == seg[last] and (i - last) / fs <= gap_s:
            groups[-1].append(int(i))
        else:
            groups.append([int(i)])
    out = []
    for g in groups:
        s = int(seg[g[0]])
        seg_idx = np.nonzero(seg == s)[0]
        s0, s1 = int(seg_idx[0]), int(seg_idx[-1]) + 1
        i0, i1 = max(s0, g[0] - pad), min(s1, g[-1] + pad + 1)
        out.append(Event(g[0], g[-1], i0, i1, s, g, (i1 - i0) / fs > e["rough_max_s"]))
    return out


def trigger_runs(triggers: list[int]) -> list[list[int]]:
    runs: list[list[int]] = []
    for i in triggers:
        if runs and i == runs[-1][-1] + 1:
            runs[-1].append(i)
        else:
            runs.append([i])
    return runs


def is_rumble(ev: Event, speed: np.ndarray, fs: float, p: dict, hf_frac: float | None) -> bool:
    """>= rumble_min_triggers separate trigger runs, each spaced rumble_spacing_m apart along the road, and the event is
    not smooth (hf_frac >= breaker_max_hf_frac: strips are sharp; a smooth hump's lobes can be spaced like strips).
    Off when hf_frac is off (25 Hz profile)."""
    e = p["events"]
    if hf_frac is None or hf_frac < p["classify"].get("rumble_min_hf_frac", p["classify"]["breaker_max_hf_frac"]):
        return False
    runs = trigger_runs(ev.triggers)
    if len(runs) < e["rumble_min_triggers"]:
        return False
    lo, hi = e["rumble_spacing_m"]
    starts = [r[0] for r in runs]
    for a, b in zip(starts[:-1], starts[1:]):
        d = (b - a) / fs * float(speed[a])
        if not (lo <= d <= hi):
            return False
    return True
