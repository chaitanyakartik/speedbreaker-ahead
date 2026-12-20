"""Detector building blocks on hand-made arrays."""
import numpy as np
import pytest

from sba.config import load_params
from sba.core.detect import classify, clocks, events, filters, masks, orient, resample

P = load_params()


def test_clock_fit_offset_and_drift():
    # realistic scale: epoch ~1.8e12 ms, a 20-minute mono span, Date.now() rounded to whole ms
    mono = np.arange(0, 1_200_000, 10_000) + 1234.5
    pairs = [[round(1.797e12 + m * (1 + 100e-6) + 5.0), m] for m in mono]
    f = clocks.fit_clock(pairs)
    assert abs(f.drift_ppm - 100) < 1
    assert abs(float(f.to_epoch(600_000.0)) - (1.797e12 + 600_000 * (1 + 100e-6) + 5.0)) < 1.0
    assert f.warnings
    assert abs(float(f.to_mono(f.to_epoch(1234.0))) - 1234.0) < 1e-3
    small = clocks.fit_clock([[round(1.797e12 + m * (1 + 3e-6)), m] for m in mono])
    assert not small.warnings
    one = clocks.fit_clock([[5000.0, 1000.0]])
    assert one.offset_ms == 4000.0 and not one.warnings
    with pytest.raises(ValueError):
        clocks.fit_clock([])


def _imu(t):
    n = len(t)
    d = {"t_mono_ms": np.asarray(t, float)}
    for k in resample.IMU_COLS:
        d[k] = np.full(n, np.nan) if k.startswith("l") else np.ones(n)
    return d


def test_resample_gaps_and_segments():
    t = np.concatenate([np.arange(0, 2000, 16.0), np.arange(2150, 4000, 16.0), np.arange(4700, 6000, 16.0)])
    g = resample.resample_imu(_imu(t), P)
    assert g.profile == "hi" and g.rate_hz == 50
    tg = g.t_mono
    assert g.interp[(tg > 2005) & (tg < 2140)].all()
    assert (g.seg[(tg > 4000) & (tg < 4690)] == -1).all()
    assert set(np.unique(g.seg[g.seg >= 0])) == {0, 1}
    assert not g.interp[tg < 1900].any()
    assert np.isnan(g.cols["lax"]).all()


def test_rate_profiles():
    assert resample.choose_profile(60, P) == ("hi", 50.0)
    assert resample.choose_profile(30, P) == ("lo", 25.0)
    with pytest.raises(resample.RateTooLowError):
        resample.choose_profile(24.9, P)


def test_windows_never_span_a_break():
    fs = 50.0
    n = 500
    seg = np.zeros(n, int)
    seg[250:270] = -1
    seg[270:] = 1
    trig = np.zeros(n, bool)
    trig[[240, 245, 275, 280]] = True  # close in time, but on both sides of the break
    evs = events.windows(trig, seg, np.full(n, 6.0), 2.45, fs, P, 8 / 3.6)
    assert len(evs) == 2
    for e in evs:
        assert len(set(seg[e.i0:e.i1])) == 1


def test_windows_merge_front_and_rear_axle():
    fs = 50.0
    n = 500
    trig = np.zeros(n, bool)
    trig[[100, 120]] = True  # 0.4 s apart, wb/v = 2.45 / 6 = 0.41 s -> merge window 0.6 s
    evs = events.windows(trig, np.zeros(n, int), np.full(n, 6.0), 2.45, fs, P, 8 / 3.6)
    assert len(evs) == 1 and evs[0].i_e == 100


def test_sigma_bg_is_robust_and_trailing():
    fs = 50.0
    rng = np.random.default_rng(0)
    a = 0.3 * rng.standard_normal(int(60 * fs))
    s = events.sigma_bg(a, np.zeros(len(a), bool), fs, P)
    # no trailing history yet: the drive-level value stands in (not NaN, not the T_min floor)
    assert np.isfinite(s[:50]).all() and abs(s[0] - 0.3) < 0.05
    assert abs(np.nanmedian(s[int(40 * fs):]) - 0.3) < 0.05
    T = events.threshold(s, np.zeros(len(a), bool), 1.0, P)
    assert np.all(T >= P["events"]["T_min_mps2"])


def test_masks():
    fs = 50.0
    sp = np.concatenate([np.zeros(400), np.full(400, 5.0)])
    st = masks.stationary(sp, fs, P)
    assert st[:400].all() and not st[400:].any()
    assert masks.slow(np.array([2.0, 3.0]), P).tolist() == [True, False]
    dv = np.zeros(300)
    dv[150] = -3.0
    br = masks.braking(dv, fs, P)
    assert br[110] and br[190] and not br[50]
    hd = np.concatenate([np.zeros(200), np.linspace(0, 90, 100), np.full(200, 90.0)])
    assert masks.turn(np.zeros(500), hd, fs, P)[250]
    bits = masks.pack_bits(np.ones(3, bool), np.zeros(3, bool), np.zeros(3, bool), np.zeros(3, bool),
                           np.zeros(3, bool), np.zeros(3, bool), np.array([0, 0, 1], bool))
    assert bits.tolist() == [1, 1, 65]


def test_orientation_tilted_mount_and_sign():
    fs = 50.0
    up = np.array([0.0, 0.9, 0.436])
    up /= np.linalg.norm(up)
    rng = np.random.default_rng(1)
    acc = 9.81 * up + 0.05 * rng.standard_normal((1000, 3))
    acc[500:510] += 2.0 * up  # a bump
    ori = orient.estimate(acc, np.ones(1000, bool), fs, P)
    assert ori.level == 1 and not ori.mount_moved
    av = orient.vertical(acc, ori)
    assert abs(np.median(av)) < 0.05 and av[505] > 1.8
    ori_neg = orient.estimate(-acc, np.ones(1000, bool), fs, P)  # inverted accel sign
    assert abs(orient.vertical(-acc, ori_neg)[505] - av[505]) < 1e-9


def test_classify_rules():
    j = {"jolt_peak": 3.0}  # strong enough for the calibrated jolt cut (2.5)
    assert classify.classify(0, {"hit_len_m": 2, "hf_frac": 0.1, **j}, P) == ("bump", None)
    assert classify.classify(1, {"hit_len_m": 2, "hf_frac": 0.1, **j}, P) == ("breaker", 1.0)
    assert classify.classify(1, {"hit_len_m": 0.5, "hf_frac": 0.1, **j}, P) == ("bump_unknown", 0.3333)
    assert classify.classify(1, {"hit_len_m": 0.5, "hf_frac": 0.9, **j}, P) == ("bump_unknown", 0.6667)
    assert classify.classify(1, {"hit_len_m": 1.5, "hf_frac": None, **j}, P) == ("breaker", 1.0)
    assert classify.classify(1, {"hit_len_m": 2, "hf_frac": 0.1, "jolt_peak": 2.0}, P)[0] == "bump_unknown"  # too weak
    assert classify.is_breaker(1, {"hit_len_m": 0.85, "hf_frac": 0.217, "jolt_peak": 2.71}, P)  # the 17:31 breaker


def test_bandpass_clips_below_nyquist_at_25hz():
    lo, hi = filters.band_edges(25.0, P)
    assert lo == 0.5 and hi < 12.5
    x = np.sin(2 * np.pi * 2.0 * np.arange(500) / 25.0)
    y = filters.bandpass(x, np.zeros(500, int), 25.0, P)
    assert np.isfinite(y).all() and np.std(y[100:400]) > 0.5


def test_braking_energy_rule():
    fs = 50.0
    t = np.arange(int(1.5 * fs)) / fs
    dive = 2.0 * np.sin(2 * np.pi * 0.8 * t)  # slow: almost no energy above 3 Hz
    hit = dive.copy()
    hit[30:34] += np.array([6.0, -6.0, 6.0, -6.0])  # sharp impact
    assert not masks.braking_event_kept(dive, fs, P)
    assert masks.braking_event_kept(hit, fs, P)


def test_rough_stretch_window():
    fs = 50.0
    n = 1000
    trig = np.zeros(n, bool)
    trig[100:330:20] = True  # a trigger every 0.4 s for 4.4 s -> one merged window > 3 s
    evs = events.windows(trig, np.zeros(n, int), np.full(n, 8.0), 2.45, fs, P, 8 / 3.6)
    assert len(evs) == 1 and evs[0].rough
    short = np.zeros(n, bool)
    short[[100, 110]] = True
    assert not events.windows(short, np.zeros(n, int), np.full(n, 8.0), 2.45, fs, P, 8 / 3.6)[0].rough


def test_rumble_rule():
    fs = 50.0
    v = np.full(500, 10.0)
    ev = events.Event(100, 112, 75, 138, 0, [100, 104, 108, 112])  # runs 0.8 m apart at 10 m/s
    assert events.is_rumble(ev, v, fs, P, hf_frac=0.5)
    assert not events.is_rumble(ev, v, fs, P, hf_frac=0.1)  # smooth: a hump's lobes, not strips
    assert not events.is_rumble(ev, v, fs, P, hf_frac=None)  # off at 25 Hz
    wide = events.Event(100, 140, 75, 166, 0, [100, 120, 140])  # 4 m apart
    assert not events.is_rumble(wide, v, fs, P, hf_frac=0.5)
