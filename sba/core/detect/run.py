"""The detector's one entry point (SPEC §8, Tier 1: levels 0 and 1). Pure: no I/O, no clock (the one exception: the
small ML side model, sba/params/ml_model.json, is read once per process by ml.load_model; it never changes a class)."""
from __future__ import annotations

import numpy as np

from . import classify as cls_mod
from . import events as ev_mod
from . import features as feat_mod
from . import filters, masks, ml, orient
from .clocks import fit_clock
from .resample import assemble, gps_on_grid, resample_imu

HAZARD_CLASSES = ("breaker", "bump_unknown", "bump")


def _f(x, nd: int = 6):
    """JSON-safe float (None for nan/inf)."""
    if x is None:
        return None
    x = float(x)
    return round(x, nd) if np.isfinite(x) else None


def _vehicle(drive: dict, p: dict) -> tuple[str, float, float]:
    veh = drive.get("vehicle") or {}
    vclass = (veh.get("class") or "car").replace("_", "-")  # the phone writes two_wheeler; params say two-wheeler
    table = p["vehicles"].get(vclass) or p["vehicles"]["car"]
    wb = veh.get("wheelbase_m") or table["wheelbase_m"]
    return vclass, float(wb), float(table["k_thresh"])


def detect_drive(drive: dict, chunks: list[dict], params: dict) -> tuple[dict, dict, list[dict]]:
    """drive = drive.json dict (SPEC §14.1); chunks = decoded chunk dicts (CONTRACTS §1), any order.
    Returns (track, imu50, detections): track = CONTRACTS §3 track.json dict; imu50 = dict of numpy arrays
    (CONTRACTS §3 columns); detections = list of SPEC §14.4 dicts (Tier 1 fields).
    Raises resample.RateTooLowError if the measured IMU rate is below 25 Hz."""
    p = params
    drive_id = drive.get("drive_id", "")
    imu, gps = assemble(chunks)
    grid = resample_imu(imu, p)
    fs = grid.rate_hz
    warnings: list[str] = list(grid.warnings)
    clock = fit_clock(drive.get("clock_pairs") or [],
                      fallback=(float(drive["started_at"]), float(imu["t_mono_ms"][0])) if drive.get("started_at")
                      else None)
    warnings += list(clock.warnings)
    t_ms = clock.to_epoch(grid.t_mono)
    fix_mono = clock.to_mono(gps["t_epoch_ms"])
    gg = gps_on_grid(gps, fix_mono, grid.t_mono, fs, p)
    if not gg.fixes:
        warnings.append("no accepted GPS fix: no detection can be placed")

    seg = grid.seg
    brk = seg < 0
    c = grid.cols
    acc = np.stack([c["ax"], c["ay"], c["az"]], axis=1)
    gyro = np.stack([c["gx"], c["gy"], c["gz"]], axis=1)
    gnorm = np.linalg.norm(gyro, axis=1)
    still = orient.still_mask(gg.dvdt, gnorm, p) & ~brk & ~grid.interp
    ori = orient.estimate(acc, still, fs, p)
    if ori.mount_moved:
        warnings.append(f"mount_moved: a 10 s gravity median strayed {ori.max_window_dev_deg:.1f} deg "
                        "(drive left out of reported numbers)")
    level = ori.level
    a_v = orient.vertical(acc, ori)
    a_hp = filters.bandpass(a_v, seg, fs, p)
    a_lf = filters.lowpass(a_v, seg, fs, p["filters"]["lf_hz"])
    yaw = orient.yaw_rate(gyro, ori, float(drive.get("accel_sign") or 1))

    speed = gg.speed
    slow_m = masks.slow(speed, p)
    turn_m = masks.turn(yaw, gg.heading, fs, p)
    brake_m = masks.braking(gg.dvdt, fs, p)
    stat_m = masks.stationary(speed, fs, p)
    orient_ok = np.full(len(a_hp), level >= 1)
    bits = masks.pack_bits(gg.gps_ok, orient_ok, turn_m, brake_m, slow_m, grid.interp, brk)

    vclass, wb, k_thresh = _vehicle(drive, p)
    v_floor = p["masks"]["slow_kmh"] / 3.6
    sig = ev_mod.sigma_bg(a_hp, stat_m | brk | grid.interp | slow_m | turn_m | brake_m, fs, p)
    T = ev_mod.threshold(sig, turn_m, k_thresh, p)
    trig = (np.abs(a_hp) > T) & ~slow_m & ~brk
    events = ev_mod.windows(trig, seg, speed, wb, fs, p, v_floor)

    dets: list[dict] = []
    for ev in events:
        i = ev.i_e
        flags = []
        if turn_m[i]:
            flags.append("turn")
        if brake_m[i]:
            flags.append("braking")
        if grid.interp[ev.i0: ev.i1].any():
            flags.append("interp")
        feats = feat_mod.compute(ev, a_hp, T, speed, sig, wb, fs, grid.profile, v_floor, p)
        if "braking" in flags and not masks.braking_event_kept(a_hp[ev.i0: ev.i1], fs, p):
            continue  # a slow braking dive, not a road impact (SPEC §8.5)
        if cls_mod.is_breaker(level, feats, p):
            klass, conf = "breaker", 1.0
            if ev.rough:
                flags.append("rough")
        elif ev.rough:
            klass, conf = "rough_stretch", None
            flags.append("rough")
        elif ev_mod.is_rumble(ev, speed, fs, p, feats.get("hf_frac")):
            klass, conf = "rumble", None
        else:
            klass, conf = cls_mod.classify(level, feats, p)
        dets.append({
            "schema": "sba.detection/1", "det_id": None, "drive_id": drive_id, "device_id": drive.get("device_id"),
            "vehicle_class": vclass, "mount": drive.get("mount", "unknown"), "level": int(level),
            "t_ms": int(round(float(t_ms[i]))),
            "lat": _f(gg.lat[i], 7), "lon": _f(gg.lon[i], 7),
            "snapped_lat": None, "snapped_lon": None, "snap_conf": None, "seg_id": None, "chainage_m": None,
            "heading_deg": _f(gg.heading[i], 2), "speed_mps": _f(speed[i], 3), "gps_acc_m": _f(gg.acc_m[i], 2),
            "class": klass, "class_conf": conf, "features": feats, "flags": flags,
            "gps_ok": bool(gg.gps_ok[i] and np.isfinite(gg.lat[i])),
            "detector_version": p.get("detector_version") or "git:unknown",
            "params_hash": p.get("params_hash"), "provenance": drive.get("provenance", "real"),
        })
    model = p["_ml_model"] if "_ml_model" in p else ml.load_model()
    for n, d in enumerate(dets):
        d["det_id"] = f"{drive_id}:{n}"
        d["ml_p"] = ml.predict(d, model)  # side score (results/ml-2026-12-20); the breaker rule above stays the gate
        d["ml_version"] = ml.version_of(model)  # which ml_model.json made ml_p (params_hash does not cover it)

    # track.json (CONTRACTS §3): seg_break_before = a segment break between the previous fix and this one
    fixes = gg.fixes
    if fixes:
        cum_brk = np.concatenate([[0], np.cumsum(brk)])
        fm = clock.to_mono([f[0] for f in fixes])
        pos = np.searchsorted(grid.t_mono, fm)
        nb = cum_brk[np.clip(pos, 0, len(brk))]
        for k in range(1, len(fixes)):
            fixes[k][7] = bool(nb[k] > nb[k - 1])
        for f in fixes:
            f[6] = bool(f[6])
    track = {
        "schema": "sba.track/1", "drive_id": drive_id, "rate_hz": fs, "profile": grid.profile, "level": int(level),
        "orient_ok": bool(level >= 1), "mount_moved": bool(ori.mount_moved),
        "imu_rate_hz_measured": round(float(grid.measured_hz), 3), "t0_epoch_ms": int(round(float(t_ms[0]))),
        "fixes": fixes,
        "clock": {"offset_ms": _f(clock.offset_ms, 3), "drift_ppm": _f(clock.drift_ppm, 3), "n_pairs": clock.n_pairs},
        "orientation": {"n_still": ori.n_still, "spread_deg": _f(ori.spread_deg, 3),
                        "max_window_dev_deg": _f(ori.max_window_dev_deg, 3)},
        "n_segments": int(len(np.unique(seg[seg >= 0]))),
        "warnings": warnings, "provenance": drive.get("provenance", "real"),
        "detector_version": p.get("detector_version") or "git:unknown", "params_hash": p.get("params_hash"),
    }
    imu50 = {
        "t_ms": np.round(t_ms).astype(np.int64), "a_v_hp": a_hp.astype(np.float32), "a_v_lf": a_lf.astype(np.float32),
        "w_yaw": yaw.astype(np.float32), "speed_mps": speed.astype(np.float32),
        "dvdt_mps2": gg.dvdt.astype(np.float32), "lat": gg.lat.astype(np.float64), "lon": gg.lon.astype(np.float64),
        "heading_deg": gg.heading.astype(np.float32), "mask": bits,
    }
    return track, imu50, dets
