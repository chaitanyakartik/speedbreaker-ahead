"""Detector building blocks on hand-made arrays."""
import numpy as np
import pytest

from sba.config import load_params
from sba.core.detect import classify, clocks, events, filters, masks, orient, resample

P = load_params()


def test_clock_fit_offset_and_drift():
    pairs = [[1_000_000 + m * (1 + 100e-6) + 5.0, m] for m in np.arange(0, 600_000, 10_000)]
    f = clocks.fit_clock(pairs)
    assert abs(f.drift_ppm - 100) < 1 and abs(f.offset_ms - 1_000_005.0) < 1
    assert f.warnings
    assert abs(float(f.to_mono(f.to_epoch(1234.0))) - 1234.0) < 1e-6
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
    assert np.isnan(s[:50]).all()  # no history yet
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
    assert classify.classify(0, {"hit_len_m": 2, "hf_frac": 0.1}, P) == ("bump", None)
    assert classify.classify(1, {"hit_len_m": 2, "hf_frac": 0.1}, P) == ("breaker", 1.0)
    assert classify.classify(1, {"hit_len_m": 0.5, "hf_frac": 0.1}, P) == ("bump_unknown", 0.5)
    assert classify.classify(1, {"hit_len_m": 0.5, "hf_frac": 0.9}, P) == ("bump_unknown", 1.0)
    assert classify.classify(1, {"hit_len_m": 1.5, "hf_frac": None}, P) == ("breaker", 1.0)


def test_bandpass_clips_below_nyquist_at_25hz():
    lo, hi = filters.band_edges(25.0, P)
    assert lo == 0.5 and hi < 12.5
    x = np.sin(2 * np.pi * 2.0 * np.arange(500) / 25.0)
    y = filters.bandpass(x, np.zeros(500, int), 25.0, P)
    assert np.isfinite(y).all() and np.std(y[100:400]) > 0.5
