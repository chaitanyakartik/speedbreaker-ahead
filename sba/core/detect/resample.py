"""Assemble chunks and resample the IMU onto a uniform grid (SPEC §8.3)."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

IMU_COLS = ("ax", "ay", "az", "lax", "lay", "laz", "gx", "gy", "gz")
GPS_COLS = ("t_epoch_ms", "t_recv_mono_ms", "lat", "lon", "acc_m", "speed_mps", "heading_deg")


class RateTooLowError(ValueError):
    """The measured IMU rate is below the lowest profile (SPEC §8.3, §18.2 T1)."""


def _col(block: dict, name: str, n: int) -> np.ndarray:
    v = block.get(name) if block else None
    if v is None:
        return np.full(n, np.nan)
    return np.array([np.nan if q is None else q for q in v], dtype=float)


def assemble(chunks: list[dict]) -> tuple[dict, dict]:
    """Concatenate chunks (any order) into raw IMU and GPS column dicts, sorted by time, duplicates dropped."""
    imu = {k: [] for k in ("t_mono_ms",) + IMU_COLS}
    gps = {k: [] for k in GPS_COLS}
    for ch in sorted(chunks, key=lambda c: c.get("seq", 0)):
        b = ch.get("imu") or {}
        n = len(b.get("t_mono_ms") or [])
        imu["t_mono_ms"].append(_col(b, "t_mono_ms", n))
        for k in IMU_COLS:
            imu[k].append(_col(b, k, n))
        g = ch.get("gps") or {}
        m = len(g.get("t_epoch_ms") or [])
        for k in GPS_COLS:
            gps[k].append(_col(g, k, m))
    imu = {k: (np.concatenate(v) if v else np.zeros(0)) for k, v in imu.items()}
    gps = {k: (np.concatenate(v) if v else np.zeros(0)) for k, v in gps.items()}
    t = imu["t_mono_ms"]
    ok = np.isfinite(t) & np.isfinite(imu["ax"]) & np.isfinite(imu["ay"]) & np.isfinite(imu["az"])
    order = np.argsort(t[ok], kind="stable")
    imu = {k: v[ok][order] for k, v in imu.items()}
    if len(imu["t_mono_ms"]):
        keep = np.concatenate([[True], np.diff(imu["t_mono_ms"]) > 0])
        imu = {k: v[keep] for k, v in imu.items()}
    tg = gps["t_epoch_ms"]
    # Fixes whose position was removed by the phone's privacy trim (SPEC §3.5) are KEPT: their speed is not a place
    # and the slow/stationary masks need it. gps_on_grid() separates the position and speed timelines.
    okg = np.isfinite(tg)
    og = np.argsort(tg[okg], kind="stable")
    gps = {k: v[okg][og] for k, v in gps.items()}
    if len(gps["t_epoch_ms"]):
        keep = np.concatenate([[True], np.diff(gps["t_epoch_ms"]) > 0])
        gps = {k: v[keep] for k, v in gps.items()}
    return imu, gps


def measured_rate_hz(t_mono_ms: np.ndarray) -> float:
    """Rate from t_mono_ms deltas (median), never from interval_ms."""
    d = np.diff(t_mono_ms)
    d = d[d > 0]
    if len(d) == 0:
        return 0.0
    return float(1000.0 / np.median(d))


def choose_profile(rate_hz: float, p: dict) -> tuple[str, float]:
    r = p["resample"]
    if rate_hz >= r["profile_hi_min_hz"]:
        return "hi", float(r["rate_hi_hz"])
    if rate_hz >= r["profile_lo_min_hz"]:
        return "lo", float(r["rate_lo_hz"])
    raise RateTooLowError(
        f"measured IMU rate {rate_hz:.1f} Hz is below {r['profile_lo_min_hz']} Hz: drive refused "
        "(record with Sensor Logger instead, SPEC §18.2 T1)")


@dataclass
class Grid:
    rate_hz: float
    profile: str
    t_mono: np.ndarray  # grid times, ms
    cols: dict  # channel -> array on the grid (nan where the raw channel is null)
    interp: np.ndarray  # bool: inside a raw gap > gap_interp_ms
    seg: np.ndarray  # int: segment index; -1 inside a raw gap > gap_break_ms (segment break)
    measured_hz: float
    warnings: list = field(default_factory=list)


def resample_imu(imu: dict, p: dict) -> Grid:
    t = imu["t_mono_ms"]
    if len(t) < 2:
        raise ValueError("drive has fewer than two IMU samples")
    rate = measured_rate_hz(t)
    profile, fs = choose_profile(rate, p)
    step = 1000.0 / fs
    tg = t[0] + np.arange(int(np.floor((t[-1] - t[0]) / step)) + 1) * step
    cols = {}
    for k in IMU_COLS:
        v = imu[k]
        fin = np.isfinite(v)
        if fin.sum() < 2:
            cols[k] = np.full(len(tg), np.nan)
        else:
            cols[k] = np.interp(tg, t[fin], v[fin])
    # the raw gap each grid sample falls in
    idx = np.clip(np.searchsorted(t, tg, side="right") - 1, 0, len(t) - 2)
    gap = t[idx + 1] - t[idx]
    on_sample = np.isclose(tg, t[idx]) | np.isclose(tg, t[idx + 1])
    r = p["resample"]
    interp = (gap > r["gap_interp_ms"]) & ~on_sample
    brk = (gap > r["gap_break_ms"]) & ~on_sample
    # segment ids: a new segment starts after each run of break samples
    seg = np.cumsum(np.concatenate([[0], (brk[1:] == False) & (brk[:-1] == True)]))  # noqa: E712
    seg = np.where(brk, -1, seg)
    return Grid(fs, profile, tg, cols, interp, seg.astype(int), rate)


# ---------------------------------------------------------------- GPS onto the grid (SPEC §8.3)
R_EARTH_M = 6371008.8


def enu(lat0: float, lon0: float, lat, lon) -> tuple[np.ndarray, np.ndarray]:
    k = np.pi / 180.0 * R_EARTH_M
    return (np.asarray(lon) - lon0) * k * np.cos(np.radians(lat0)), (np.asarray(lat) - lat0) * k


def enu_inv(lat0: float, lon0: float, e, n) -> tuple[np.ndarray, np.ndarray]:
    k = np.pi / 180.0 * R_EARTH_M
    return lat0 + np.asarray(n) / k, lon0 + np.asarray(e) / (k * np.cos(np.radians(lat0)))


def _bearing_deg(de, dn):
    return (np.degrees(np.arctan2(de, dn)) + 360.0) % 360.0


def fix_speed_heading(fix_t_s: np.ndarray, e: np.ndarray, n: np.ndarray, speed: np.ndarray, heading: np.ndarray,
                      p: dict) -> tuple[np.ndarray, np.ndarray]:
    """Per-fix speed (coords.speed, else 3-fix median of displacement speed) and heading (coords.heading when
    speed >= 2 m/s, else the bearing of the last 3 s of displacement if >= 5 m, else held)."""
    g = p["gps"]
    m = len(fix_t_s)
    disp = np.full(m, np.nan)
    if m >= 2:
        dt = np.diff(fix_t_s)
        dd = np.hypot(np.diff(e), np.diff(n))
        seg_v = np.where(dt > 0, dd / np.where(dt > 0, dt, 1), np.nan)
        # speed at fix i from the segments touching it (i-1->i and i->i+1), then a 3-fix median
        raw = np.full(m, np.nan)
        raw[1:] = seg_v
        raw[0] = seg_v[0]
        for i in range(m):
            w = raw[max(0, i - 1): i + 2]
            w = w[np.isfinite(w)]
            disp[i] = np.median(w) if len(w) else np.nan
    sp = np.where(np.isfinite(speed) & (speed >= 0), speed, disp)
    sp = np.where(np.isfinite(sp), sp, 0.0)
    hd = np.full(m, np.nan)
    last = np.nan
    j0 = 0
    for i in range(m):
        h = np.nan
        if np.isfinite(heading[i]) and sp[i] >= g["heading_min_speed_mps"]:
            h = heading[i] % 360.0
        else:
            while j0 < i and fix_t_s[i] - fix_t_s[j0] > g["heading_disp_window_s"]:
                j0 += 1
            if j0 < i:
                de, dn = e[i] - e[j0], n[i] - n[j0]
                if np.hypot(de, dn) >= g["heading_disp_min_m"]:
                    h = _bearing_deg(de, dn)
        if np.isnan(h):
            h = last
        hd[i] = h
        last = h
    # before the first known heading: back-fill with the first one
    fin = np.isfinite(hd)
    if fin.any():
        hd[: np.argmax(fin)] = hd[np.argmax(fin)]
    return sp, hd


@dataclass
class GpsGrid:
    lat: np.ndarray
    lon: np.ndarray
    acc_m: np.ndarray
    speed: np.ndarray
    heading: np.ndarray
    dvdt: np.ndarray
    gps_ok: np.ndarray
    fixes: list  # CONTRACTS §3 track.json fixes (gps_ok and seg_break_before filled by the caller)
    origin: tuple[float, float]


def _moving_average(a: np.ndarray, n: int) -> np.ndarray:
    if n <= 1 or len(a) == 0:
        return a
    pad = n // 2
    ap = np.pad(a, (pad, n - 1 - pad), mode="edge")
    c = np.cumsum(np.concatenate([[0.0], ap]))
    return (c[n:] - c[:-n]) / n


def gps_on_grid(gps: dict, fix_mono_ms: np.ndarray, t_grid_mono: np.ndarray, fs: float, p: dict) -> GpsGrid:
    """GPS onto the IMU grid (SPEC §8.3). Positions come only from fixes that have one (accuracy ≤ acc_ok_m) and are
    NaN wherever gps_ok is false (never held flat beyond the first/last fix). Speed also uses position-less fixes
    (privacy-trimmed ones keep coords.speed), so a parked car in the trimmed 300 m reads 0 km/h and the slow and
    stationary masks work there (overnight soak: before this, speed and position were held from the nearest kept
    fix, and parked sync taps became detections with a position 160 m off)."""
    g = p["gps"]
    n = len(t_grid_mono)
    acc = gps["acc_m"]
    acc_ok = np.isfinite(acc) & (acc <= g["acc_ok_m"])
    has_pos = np.isfinite(gps["lat"]) & np.isfinite(gps["lon"])
    accepted = acc_ok & has_pos
    spd_only = acc_ok & ~has_pos & np.isfinite(gps["speed_mps"]) & (gps["speed_mps"] >= 0)
    if not accepted.any():
        nan = np.full(n, np.nan)
        spg0 = np.zeros(n)
        if spd_only.any():
            spg0 = np.interp(t_grid_mono, fix_mono_ms[spd_only], gps["speed_mps"][spd_only])
        return GpsGrid(nan, nan.copy(), nan.copy(), spg0, nan.copy(), np.zeros(n), np.zeros(n, bool), [],
                       (float("nan"), float("nan")))
    lat, lon = gps["lat"][accepted], gps["lon"][accepted]
    tf = fix_mono_ms[accepted]
    lat0, lon0 = float(lat[0]), float(lon[0])
    e, nn = enu(lat0, lon0, lat, lon)
    sp, hd = fix_speed_heading(tf / 1000.0, e, nn, gps["speed_mps"][accepted], gps["heading_deg"][accepted], p)
    eg = np.interp(t_grid_mono, tf, e)
    ng = np.interp(t_grid_mono, tf, nn)
    latg, long_ = enu_inv(lat0, lon0, eg, ng)
    # speed timeline: positioned fixes (with derived speed) + position-less fixes that carry coords.speed
    ts_all = np.concatenate([tf, fix_mono_ms[spd_only]])
    sp_all = np.concatenate([sp, gps["speed_mps"][spd_only]])
    o = np.argsort(ts_all, kind="stable")
    spg = np.interp(t_grid_mono, ts_all[o], sp_all[o])
    hfin = np.isfinite(hd)
    if hfin.any():
        hr = np.radians(hd[hfin])
        sx = np.interp(t_grid_mono, tf[hfin], np.sin(hr))
        cx = np.interp(t_grid_mono, tf[hfin], np.cos(hr))
        hdg = (np.degrees(np.arctan2(sx, cx)) + 360.0) % 360.0
    else:
        hdg = np.full(n, np.nan)
    accg = np.interp(t_grid_mono, tf, acc[accepted])
    # dv/dt: central difference over +-1 s, smoothed over 1 s
    h = max(1, int(round(g["dvdt_half_window_s"] * fs)))
    dv = np.zeros(n)
    if n > 2 * h:
        dv[h:-h] = (spg[2 * h:] - spg[:-2 * h]) / (2 * h / fs)
        dv[:h] = dv[h]
        dv[-h:] = dv[-h - 1]
    dv = _moving_average(dv, max(1, int(round(g["dvdt_smooth_s"] * fs))))
    # gps_ok: within max_from_fix_s of an accepted fix
    j = np.clip(np.searchsorted(tf, t_grid_mono), 1, len(tf) - 1) if len(tf) > 1 else np.zeros(n, int)
    if len(tf) > 1:
        dist = np.minimum(np.abs(t_grid_mono - tf[j - 1]), np.abs(t_grid_mono - tf[j]))
    else:
        dist = np.abs(t_grid_mono - tf[0])
    gps_ok = dist <= g["max_from_fix_s"] * 1000.0
    latg = np.where(gps_ok, latg, np.nan)
    long_ = np.where(gps_ok, long_, np.nan)
    # all fixes (accepted or not) for track.json, with filled speed/heading for accepted ones
    fixes = []
    k = 0
    for i in range(len(gps["t_epoch_ms"])):
        if not has_pos[i]:
            continue  # track.json lists positioned fixes only
        if accepted[i]:
            s_i, h_i = float(sp[k]), (float(hd[k]) if np.isfinite(hd[k]) else None)
            k += 1
        else:
            s_i = float(gps["speed_mps"][i]) if np.isfinite(gps["speed_mps"][i]) else None
            h_i = float(gps["heading_deg"][i]) if np.isfinite(gps["heading_deg"][i]) else None
        fixes.append([int(gps["t_epoch_ms"][i]), float(gps["lat"][i]), float(gps["lon"][i]),
                      float(acc[i]) if np.isfinite(acc[i]) else None, s_i, h_i, bool(accepted[i]), False])
    return GpsGrid(latg, long_, accg, spg, hdg, dv, gps_ok, fixes, (lat0, lon0))
