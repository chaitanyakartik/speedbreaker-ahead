"""Live vs offline hf_frac, step by step, on the breaker taps of one drive (DIAGNOSIS.md in this folder).

  .venv/bin/python results/live-fix-2026-12-19/diag.py <drive_id> <replay-events.json> [--band MAIN|ALL]

<replay-events.json> is what web/src/lib/replay.test.ts writes with SBA_REPLAY_OUT (the live events of the replay,
which reproduce the phone's own logged live events). The offline chain is re-run here from the raw drive with the
repo's sba.core.detect code and params/default.json, so every number is recomputed, not read from a report.

For each breaker tap it takes the live event matched to it and the offline detection matched to it, and computes
hf_frac (share of energy above hf_hz = 8 Hz) on a ladder of signals that walks from the live chain to the offline one:
  L0  live exactly: |a| - running g, causal 2x one-pole HP 0.5 Hz, raw ~60 Hz samples, live window, naive DFT
  L1  as L0 but vertical a.g_hat - |g| (offline g_hat) instead of the magnitude
  L2  as L0 + 4th-order low-pass at bp_high_hz = 20 Hz (causal) : the offline band's top edge
  L3  as L0 + the raw samples linearly resampled to the 50 Hz grid first (offline resample), no low-pass
  L5  |a| on the raw ~60 Hz samples, zero-phase Butterworth band 0.5-20 Hz (offline filter, no resample)
  L6  |a| resampled to the 50 Hz grid, zero-phase band 0.5-20 Hz (offline filter + resample, magnitude not vertical)
  L4  offline a_hp (vertical, 50 Hz grid, zero-phase band 0.5-20 Hz) on the LIVE window
  OFF offline a_hp on the offline window (= detections.json hf_frac)
plus the share of the L0 window's energy above 20 Hz (content the offline band removes).
"""
from __future__ import annotations

import gzip
import json
import statistics
import sys
from pathlib import Path

import numpy as np
from scipy import signal

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
from sba.config import load_params  # noqa: E402
from sba.core.detect import events as ev_mod, features as feat_mod, filters, masks, orient  # noqa: E402
from sba.core.detect.clocks import fit_clock  # noqa: E402
from sba.core.detect.resample import assemble, gps_on_grid, resample_imu  # noqa: E402

DATA = Path("/Users/chaitanyakartik/Projects/speedbreaker-ahead/.sba-data/raw-store")
PRE, POST, AIM = 4000.0, 1500.0, 1000.0


def load_raw(did):
    raw = DATA / "raw" / did
    drive = json.loads((raw / "drive.json").read_text())
    chunks = [json.loads(gzip.decompress(f.read_bytes())) for f in sorted(raw.glob("chunk-*.json.gz"))]
    return drive, chunks


def offline(drive, chunks, p):
    """run.py up to features, keeping the arrays."""
    imu, gps = assemble(chunks)
    grid = resample_imu(imu, p)
    fs = grid.rate_hz
    clock = fit_clock(drive.get("clock_pairs") or [], fallback=(float(drive["started_at"]), float(imu["t_mono_ms"][0])))
    fix_mono = clock.to_mono(gps["t_epoch_ms"])
    gg = gps_on_grid(gps, fix_mono, grid.t_mono, fs, p)
    seg, brk, c = grid.seg, grid.seg < 0, grid.cols
    acc = np.stack([c["ax"], c["ay"], c["az"]], axis=1)
    gyro = np.stack([c["gx"], c["gy"], c["gz"]], axis=1)
    still = orient.still_mask(gg.dvdt, np.linalg.norm(gyro, axis=1), p) & ~brk & ~grid.interp
    ori = orient.estimate(acc, still, fs, p)
    a_v = orient.vertical(acc, ori)
    a_hp = filters.bandpass(a_v, seg, fs, p)
    speed = gg.speed
    slow_m = masks.slow(speed, p)
    yaw = orient.yaw_rate(gyro, ori, float(drive.get("accel_sign") or 1))
    turn_m = masks.turn(yaw, gg.heading, fs, p)
    brake_m = masks.braking(gg.dvdt, fs, p)
    stat_m = masks.stationary(speed, fs, p)
    wb, kt = p["vehicles"]["car"]["wheelbase_m"], p["vehicles"]["car"]["k_thresh"]
    v_floor = p["masks"]["slow_kmh"] / 3.6
    sig = ev_mod.sigma_bg(a_hp, stat_m | brk | grid.interp | slow_m | turn_m | brake_m, fs, p)
    T = ev_mod.threshold(sig, turn_m, kt, p)
    trig = (np.abs(a_hp) > T) & ~slow_m & ~brk
    evs = ev_mod.windows(trig, seg, speed, wb, fs, p, v_floor)
    out = []
    for ev in evs:
        f = feat_mod.compute(ev, a_hp, T, speed, sig, wb, fs, grid.profile, v_floor, p)
        out.append((ev, f))
    return dict(imu=imu, grid=grid, fs=fs, ori=ori, a_hp=a_hp, evs=out, speed=speed)


def live_chain(imu, g_hat=None, g_norm=None, lp_hz=None, fs_lp=60.0):
    """Reproduce LiveDetector's y (uncalibrated: magnitude - running g) on the raw samples; optional variants."""
    t = imu["t_mono_ms"]
    ax, ay, az = imu["ax"], imu["ay"], imu["az"]
    n = len(t)
    raw = np.empty(n)
    gN = None
    for i in range(n):
        if g_hat is not None:
            raw[i] = ax[i] * g_hat[0] + ay[i] * g_hat[1] + az[i] * g_hat[2] - g_norm
        else:
            m = float(np.sqrt(ax[i] ** 2 + ay[i] ** 2 + az[i] ** 2))
            gN = m if gN is None else gN + 0.002 * (m - gN)
            raw[i] = m - gN
    if lp_hz:
        sos = signal.butter(4, lp_hz, btype="low", fs=fs_lp, output="sos")
        raw = signal.sosfilt(sos, raw)
    return t, hp(t, raw)


def hp(t, x, fc=0.5, gap_ms=500):
    """HighPass (two cascaded one-pole, dt-aware) with the detector's reset on gaps > gap_break_ms."""
    y = np.zeros(len(x))
    x1 = y1 = y2 = z1 = 0.0
    tp = None
    rc = 1 / (2 * np.pi * fc)
    for i in range(len(x)):
        if tp is not None and t[i] - tp > gap_ms:
            tp = None
        if tp is None:
            tp, x1, y1, z1, y2 = t[i], x[i], 0.0, 0.0, 0.0
            y[i] = 0.0
            continue
        dt = max(1e-4, (t[i] - tp) / 1000)
        tp = t[i]
        a = rc / (rc + dt)
        yy = a * (y1 + x[i] - x1)
        x1, y1 = x[i], yy
        y2n = a * (y2 + yy - z1)
        z1, y2 = yy, y2n
        y[i] = y2n
    return y


def hf_naive(x, fs, f_hz=8.0):
    """web/src/lib/live.ts hfFrac: naive DFT bins k=1..n/2, mean removed."""
    n = len(x)
    if n < 8 or fs <= 0:
        return None
    X = np.fft.fft(x - x.mean())
    k = np.arange(1, n // 2 + 1)
    pw = np.abs(X[k]) ** 2
    tot = pw.sum()
    return float(pw[(k * fs / n) > f_hz].sum() / tot) if tot > 0 else None


def frac_above(x, fs, f):
    return hf_naive(x, fs, f)


def win_hf(t, y, t0, t1, f_hz=8.0):
    m = (t >= t0) & (t <= t1)
    tw, yw = t[m], y[m]
    span = (tw[-1] - tw[0]) / 1000
    fs = (len(tw) - 1) / span
    return hf_naive(yw, fs, f_hz), len(tw), fs, yw


def main():
    did, evpath = sys.argv[1], sys.argv[2]
    band_sel = "MAIN"
    if "--band" in sys.argv:
        band_sel = sys.argv[sys.argv.index("--band") + 1]
    p = load_params(REPO / "sba" / "params" / "default.json")
    drive, chunks = load_raw(did)
    off = offline(drive, chunks, p)
    imu, grid, ori, a_hp = off["imu"], off["grid"], off["ori"], off["a_hp"]
    tg = grid.t_mono
    live = json.loads(Path(evpath).read_text())
    levs = live["evs"]
    taps = [l for l in drive["passenger_labels"] if l["type"] in ("breaker", "pothole")]
    taps.sort(key=lambda l: l["t_mono_ms"])
    # GPS speed (km/h) by t_mono, for the band: median over +-15 s
    gps_t, gps_v = [], []
    for ch in chunks:
        g = ch.get("gps") or {}
        for tt, v in zip(g.get("t_recv_mono_ms") or [], g.get("speed_mps") or []):
            if v is not None and v >= 0:
                gps_t.append(tt)
                gps_v.append(v * 3.6)

    def band(tm):
        v = [s for tt, s in zip(gps_t, gps_v) if tm - 15000 <= tt <= tm + 15000]
        if not v:
            return "UNKNOWN", None
        m = statistics.median(v)
        return ("MAIN" if m >= 20 else "MID" if m >= 15 else "SLOW"), m

    def match(tlist):
        used, out = set(), {}
        for i, tap in enumerate(taps):
            tt = tap["t_mono_ms"]
            c = [(abs(e - (tt - AIM)), j) for j, e in enumerate(tlist) if j not in used and tt - PRE <= e <= tt + POST]
            if c:
                j = min(c)[1]
                used.add(j)
                out[i] = j
        return out

    lm = match([e["t_mono_ms"] for e in levs])
    om = match([float(tg[ev.i_e]) for ev, _ in off["evs"]])

    t_raw = imu["t_mono_ms"]
    _, y0 = live_chain(imu)
    _, y1 = live_chain(imu, g_hat=ori.g_hat, g_norm=ori.g_norm)
    _, y2 = live_chain(imu, lp_hz=20.0)
    # L3: raw resampled to the 50 Hz grid (linear interp, as resample.py), then the live chain on the grid
    imu50 = {"t_mono_ms": tg, "ax": grid.cols["ax"], "ay": grid.cols["ay"], "az": grid.cols["az"]}
    _, y3 = live_chain(imu50)
    _, y5 = live_chain(imu, g_hat=ori.g_hat, g_norm=ori.g_norm, lp_hz=20.0)
    mag = np.sqrt(imu["ax"] ** 2 + imu["ay"] ** 2 + imu["az"] ** 2)
    fs_raw = 1000.0 / float(np.median(np.diff(t_raw)))
    y6r = filters.bandpass(mag, np.zeros(len(mag), int), fs_raw, p)  # gaps ignored: none in the main-road stretches
    mag50 = np.sqrt(grid.cols["ax"] ** 2 + grid.cols["ay"] ** 2 + grid.cols["az"] ** 2)
    y7 = filters.bandpass(mag50, grid.seg, 50.0, p)
    t0d = drive["clock_pairs"][0][1]
    rows = []
    for i, tap in enumerate(taps):
        if tap["type"] != "breaker":
            continue
        bd, vmed = band(tap["t_mono_ms"])
        if band_sel != "ALL" and bd != band_sel:
            continue
        r = {"tap_s": round((tap["t_mono_ms"] - t0d) / 1000, 1), "band": bd, "v_kmh": round(vmed, 1) if vmed else None}
        if i in lm:
            e = levs[lm[i]]
            w0, w1 = e["t_mono_ms"] - 500, e["t_end_mono_ms"] + 500
            h0, n0, fs0, yw = win_hf(t_raw, y0, w0, w1)
            r.update(live_logged_hf=e["hf_frac"], live_len=e["hit_len_m"], live_kind=e["kind"],
                     live_win=(round((w0 - t0d) / 1000, 2), round((w1 - t0d) / 1000, 2)), live_n=n0, live_fs=round(fs0, 1),
                     L0=h0, L1=win_hf(t_raw, y1, w0, w1)[0], L2=win_hf(t_raw, y2, w0, w1)[0],
                     L3=win_hf(tg, y3, w0, w1)[0], L1L2=win_hf(t_raw, y5, w0, w1)[0],
                     L5=win_hf(t_raw, y6r, w0, w1)[0], L6=win_hf(tg, y7, w0, w1)[0],
                     L4=win_hf(tg, a_hp, w0, w1)[0], L0_above20=frac_above(yw, fs0, 20.0),
                     L0_8to20=(h0 or 0) - (frac_above(yw, fs0, 20.0) or 0))
        if i in om:
            ev, f = off["evs"][om[i]]
            r.update(off_hf=f["hf_frac"], off_len=f["hit_len_m"],
                     off_win=(round((tg[ev.i0] - t0d) / 1000, 2), round((tg[ev.i1 - 1] - t0d) / 1000, 2)),
                     off_n=int(ev.i1 - ev.i0), OFF_recomputed=feat_mod.band_energy_frac(a_hp[ev.i0:ev.i1], 50.0, 8.0))
            # offline window on the live signal: does the window alone explain anything?
            if i in lm:
                r["L0_offwin"] = win_hf(t_raw, y0, tg[ev.i0], tg[ev.i1 - 1])[0]
                r["L2_offwin"] = win_hf(t_raw, y2, tg[ev.i0], tg[ev.i1 - 1])[0]
        rows.append(r)
    print(json.dumps({"drive": did, "g_hat": [round(float(x), 4) for x in ori.g_hat], "g_norm": round(ori.g_norm, 4),
                      "level": ori.level, "rows": rows}, indent=1, default=lambda x: round(x, 3) if isinstance(x, float) else x))


if __name__ == "__main__":
    main()
