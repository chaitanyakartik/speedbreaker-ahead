import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import {
  LIVE_PARAMS, LiveDetector, bandpass50, computeCalibration, gradeOf, hfFrac, offlineBand,
  type Calibration, type LiveContext, type LiveEvent,
} from './live';
import type { ImuSample } from './recorder';

// ---------------------------------------------------------------- deterministic synthetic data
function mulberry32(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
function gaussian(rng: () => number) {
  const u = Math.max(1e-12, rng()), v = rng();
  return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v);
}

const G = 9.81;
const DIR_RAW = [0, 6, 7.6];
const DIR_N = Math.hypot(...DIR_RAW);
const G_TRUE: [number, number, number] = [DIR_RAW[0] / DIR_N, DIR_RAW[1] / DIR_N, DIR_RAW[2] / DIR_N];
const HZ = 60;
const DT_MS = 1000 / HZ;
const T0 = 5000;
const SIGMA = 0.15;

/** Vertical (along gravity) acceleration of a half-sine lobe: starts at t0 (s), lasts dur (s), peak amp. */
function lobe(t: number, t0: number, dur: number, amp: number): number {
  return t >= t0 && t < t0 + dur ? amp * Math.sin((Math.PI * (t - t0)) / dur) : 0;
}
/** A hump (speed breaker) at t0 for the front axle plus the same again for the rear axle. */
function hump(t: number, t0: number, vKmh = 20, wb = 2.45, up = 4, down = -2): number {
  const lag = wb / (vKmh / 3.6);
  let s = 0;
  for (const o of [0, lag]) s += lobe(t, t0 + o, 0.35, up) + lobe(t, t0 + o + 0.35, 0.35, down);
  return s;
}
/** A dip (pothole): sharp -5 then +5 within 0.1 s. */
function dip(t: number, t0: number): number {
  return lobe(t, t0, 0.05, -5) + lobe(t, t0 + 0.05, 0.05, 5);
}

interface GenOpts {
  seconds: number;
  extra?: (tSec: number) => number;
  seed?: number;
  t0?: number;
  skip?: [number, number]; // drop samples whose time (s) lies in [a,b): a timestamp gap
  sigma?: number;
}
function gen(o: GenOpts): ImuSample[] {
  const rng = mulberry32(o.seed ?? 1);
  const out: ImuSample[] = [];
  const n = Math.round(o.seconds * HZ);
  for (let i = 0; i < n; i++) {
    const ts = i / HZ;
    if (o.skip && ts >= o.skip[0] && ts < o.skip[1]) continue;
    const v = G + (o.sigma ?? SIGMA) * gaussian(rng) + (o.extra ? o.extra(ts) : 0);
    out.push({
      t: (o.t0 ?? T0) + ts * 1000, ax: G_TRUE[0] * v, ay: G_TRUE[1] * v, az: G_TRUE[2] * v,
      lax: null, lay: null, laz: null, gx: null, gy: null, gz: null, interval: null,
    });
  }
  return out;
}

const CAL_OPTS = { vehicle: 'car', mount: 'rigid', now_epoch_ms: 1_800_000_000_000 };
function goodCalibration(): Calibration {
  return computeCalibration(gen({ seconds: 15, seed: 11 }), [25, 26, 24], CAL_OPTS);
}
const ctx20: LiveContext = { speedKmh: 20, lat: 12.97, lon: 77.59, quiet: null };

function run(det: LiveDetector, samples: ImuSample[], ctx: LiveContext = ctx20): LiveEvent[] {
  const ev: LiveEvent[] = [];
  for (const s of samples) { const e = det.push(s, ctx); if (e) ev.push(e); }
  return ev;
}
function angleDeg(u: number[], v: number[]) {
  const c = (u[0] * v[0] + u[1] * v[1] + u[2] * v[2]) / (Math.hypot(...u) * Math.hypot(...v));
  return (Math.acos(Math.max(-1, Math.min(1, c))) * 180) / Math.PI;
}

// ---------------------------------------------------------------- 1. constants
describe('LIVE_PARAMS mirrors sba/params/default.json', () => {
  const path = fileURLToPath(new URL('../../../sba/params/default.json', import.meta.url));
  const J = JSON.parse(readFileSync(path, 'utf8'));
  const P = LIVE_PARAMS;

  it('events', () => {
    expect(P.T_min_mps2).toBe(J.events.T_min_mps2);
    expect(P.k_sigma).toBe(J.events.k_sigma);
    expect(P.pad_s).toBe(J.events.pad_s);
    expect(P.merge_min_s).toBe(J.events.merge_min_s);
    expect(P.merge_wb_mult).toBe(J.events.merge_wb_mult);
    expect(P.rough_max_s).toBe(J.events.rough_max_s);
    expect(P.front_wb_mult).toBe(J.events.front_wb_mult);
    expect(P.hf_hz).toBe(J.events.hf_hz);
    expect(P.bg_window_s).toBe(J.events.bg_window_s);
  });
  it('filters, masks, classify, resample', () => {
    expect(P.bp_low_hz).toBe(J.filters.bp_low_hz);
    expect(P.bp_high_hz).toBe(J.filters.bp_high_hz);
    expect(P.bp_order).toBe(J.filters.bp_order);
    expect(P.rate_hi_hz).toBe(J.resample.rate_hi_hz);
    expect(P.slow_kmh).toBe(J.masks.slow_kmh);
    // 2026-12-19: only the offline (map) rule was calibrated; the live rule keeps its own, uncalibrated numbers
    expect(P.breaker_min_len_m).toBe(1.0);
    expect(P.breaker_max_hf_frac).toBe(0.35);
    expect(P.profile_hi_min_hz).toBe(J.resample.profile_hi_min_hz);
    expect(P.gap_break_ms).toBe(J.resample.gap_break_ms);
  });
  it('severity', () => {
    expect(P.v_ref_kmh).toBe(J.severity.v_ref_kmh);
    expect(P.gamma).toBe(J.severity.gamma);
    expect(P.hit_speed_kmh).toEqual(J.severity.hit_speed_kmh);
    expect(P.J_star).toBe(J.severity.J_star);
    expect(P.grade2_mult).toBe(J.severity.grade2_mult);
    expect(P.grade3_mult).toBe(J.severity.grade3_mult);
  });
  it('vehicles', () => {
    expect(P.vehicles.car).toEqual(J.vehicles.car);
    expect(P.vehicles.auto).toEqual(J.vehicles.auto);
    expect(P.vehicles.two_wheeler).toEqual(J.vehicles['two-wheeler']);
    expect(P.vehicles.bus).toEqual(J.vehicles.bus);
  });
});

// ---------------------------------------------------------------- 2-3. calibration
describe('computeCalibration', () => {
  it('good flat-road calibration of a tilted phone', () => {
    const c = goodCalibration();
    expect(c.mode).toBe('vertical');
    expect(c.g_hat).not.toBeNull();
    expect(angleDeg(c.g_hat!, G_TRUE)).toBeLessThan(2);
    expect(c.g_norm).toBeGreaterThan(9.7);
    expect(c.g_norm).toBeLessThan(9.9);
    expect(c.sigma_mps2).toBeGreaterThan(0.08);
    expect(c.sigma_mps2).toBeLessThan(0.25);
    expect(c.quality).toBe('good');
    expect(c.warnings).toEqual([]);
    expect(c.threshold_mps2).toBe(1.2);
    expect(c.speed_kmh_median).toBe(25);
    expect(c.hz).toBeGreaterThan(55);
    expect(c.hz).toBeLessThan(65);
  });

  it('stopped vehicle is not good and warns about it', () => {
    const c = computeCalibration(gen({ seconds: 15, seed: 12 }), [0, 0, 0], CAL_OPTS);
    expect(c.quality).not.toBe('good');
    expect(c.warnings.some((w) => /stopped/i.test(w))).toBe(true);
  });

  it('an injected 4 m/s^2 spike makes it poor', () => {
    const s = gen({ seconds: 15, seed: 13, extra: (t) => lobe(t, 8, 0.2, 4) });
    const c = computeCalibration(s, [25, 26, 24], CAL_OPTS);
    expect(c.peak_abs_mps2).toBeGreaterThan(c.threshold_mps2);
    expect(c.quality).toBe('poor');
    expect(c.warnings.some((w) => /jolt/i.test(w))).toBe(true);
  });

  it('only 5 s of data is poor', () => {
    const c = computeCalibration(gen({ seconds: 5, seed: 14 }), [25, 26, 24], CAL_OPTS);
    expect(c.quality).toBe('poor');
    expect(c.warnings.some((w) => /Only/.test(w))).toBe(true);
  });

  it('a phone whose gravity direction drifts a lot falls back to magnitude mode', () => {
    // gravity swings steadily through 90 degrees over 15 s: median angle from the median direction is ~22 deg
    const rng = mulberry32(3);
    const s: ImuSample[] = [];
    for (let i = 0; i < 900; i++) {
      const th = (Math.PI / 2) * (i / 899);
      const v = G + 0.1 * gaussian(rng);
      s.push({ t: T0 + i * DT_MS, ax: v * Math.sin(th), ay: v * Math.cos(th), az: 0, lax: null, lay: null, laz: null, gx: null, gy: null, gz: null, interval: null });
    }
    const c = computeCalibration(s, [25], CAL_OPTS);
    expect(c.tilt_spread_deg).toBeGreaterThan(10);
    expect(c.mode).toBe('magnitude');
    expect(c.g_hat).toBeNull();
    expect(c.warnings.some((w) => /wobbled/i.test(w))).toBe(true);
  });

  it('vehicle k_thresh scales the threshold', () => {
    const s = gen({ seconds: 15, seed: 11 });
    expect(computeCalibration(s, [25], { ...CAL_OPTS, vehicle: 'auto' }).threshold_mps2).toBeCloseTo(1.2 * 1.2, 6);
    expect(computeCalibration(s, [25], { ...CAL_OPTS, vehicle: 'two_wheeler' }).threshold_mps2).toBeCloseTo(1.2 * 1.5, 6);
  });
});

// ---------------------------------------------------------------- 4-8. detector
describe('LiveDetector', () => {
  it('detects three speed-breaker humps (front + rear axle) as exactly three events', () => {
    const det = new LiveDetector({ vehicle: 'car', calib: goodCalibration() });
    const starts = [10, 18, 26];
    const samples = gen({ seconds: 36, seed: 21, extra: (t) => starts.reduce((a, s0) => a + hump(t, s0), 0) });
    const events = run(det, samples);
    const last = det.flush();
    if (last) events.push(last);
    // eslint-disable-next-line no-console
    console.log('test4 events:', events.map((e) => `${e.kind}/g${e.grade}/${e.first}/q${e.q_mps2}/xb${e.x_baseline}/len${e.hit_len_m}`).join(' | '));
    expect(events).toHaveLength(3);
    for (const e of events) {
      expect(e.first).toBe('up');
      expect([1, 2, 3]).toContain(e.grade);
      expect(e.speed_kmh).toBe(20);
      expect(e.x_baseline).not.toBeNull();
      expect(e.x_baseline!).toBeGreaterThan(5);
      expect(e.tags).not.toContain('uncalibrated');
      expect(e.speed_normalised).toBe(true);
    }
    // ids are sequential and times track the humps
    expect(events.map((e) => e.id)).toEqual([1, 2, 3]);
    events.forEach((e, i) => {
      const tHump = T0 + starts[i] * 1000;
      expect(e.t_mono_ms).toBeGreaterThanOrEqual(tHump - 20);
      expect(e.t_mono_ms).toBeLessThan(tHump + 700);
    });
  });

  it('a dip (pothole-like) is one event, first down, kind pothole?', () => {
    const det = new LiveDetector({ vehicle: 'car', calib: goodCalibration() });
    const samples = gen({ seconds: 20, seed: 22, extra: (t) => dip(t, 10) });
    const events = run(det, samples);
    const last = det.flush();
    if (last) events.push(last);
    expect(events).toHaveLength(1);
    expect(events[0].first).toBe('down');
    expect(events[0].kind).toBe('pothole?');
  });

  it('flat noise for 60 s gives no false positives', () => {
    const det = new LiveDetector({ vehicle: 'car', calib: goodCalibration() });
    const events = run(det, gen({ seconds: 60, seed: 23 }));
    expect(events).toHaveLength(0);
    expect(det.flush()).toBeNull();
  });

  it('a 2 s timestamp gap mid-event does not crash and later events are still detected', () => {
    const det = new LiveDetector({ vehicle: 'car', calib: goodCalibration() });
    // hump at 10 s is cut by a gap from 10.4 s to 12.4 s; a second hump at 20 s is intact
    const samples = gen({ seconds: 30, seed: 24, skip: [10.4, 12.4], extra: (t) => hump(t, 10) + hump(t, 20) });
    let events: LiveEvent[] = [];
    expect(() => { events = run(det, samples); }).not.toThrow();
    const last = det.flush();
    if (last) events.push(last);
    const late = events.filter((e) => e.t_mono_ms > T0 + 19000);
    expect(late).toHaveLength(1);
    expect(late[0].first).toBe('up');
    // nothing is emitted for the post-gap noise
    expect(events.filter((e) => e.t_mono_ms > T0 + 12400 && e.t_mono_ms < T0 + 19000)).toHaveLength(0);
  });

  it('uncalibrated detector still detects a 6 m/s^2 hump and tags it', () => {
    const det = new LiveDetector({ vehicle: 'car', calib: null });
    const samples = gen({ seconds: 30, seed: 25, extra: (t) => lobe(t, 15, 0.35, 6) + lobe(t, 15.35, 0.35, -3) });
    const events = run(det, samples);
    const last = det.flush();
    if (last) events.push(last);
    expect(events).toHaveLength(1);
    expect(events[0].tags).toContain('uncalibrated');
    expect(events[0].x_baseline).toBeNull();
    expect(events[0].first).toBe('up');
    expect(events[0].jolt_peak).toBeGreaterThan(3);
  });

  it('tags: no_speed, slow, fast and quiet', () => {
    const mk = (ctx: LiveContext) => {
      const det = new LiveDetector({ vehicle: 'car', calib: goodCalibration() });
      const ev = run(det, gen({ seconds: 20, seed: 26, extra: (t) => hump(t, 10) }), ctx);
      const l = det.flush(); if (l) ev.push(l);
      return ev;
    };
    const none = mk({ speedKmh: null, lat: null, lon: null, quiet: null });
    expect(none).toHaveLength(1);
    expect(none[0].tags).toContain('no_speed');
    expect(none[0].speed_normalised).toBe(false);
    expect(mk({ speedKmh: 5, lat: null, lon: null, quiet: null })[0].tags).toContain('slow');
    expect(mk({ speedKmh: 50, lat: null, lon: null, quiet: null })[0].tags).toContain('fast');
    expect(mk({ speedKmh: 20, lat: null, lon: null, quiet: 'turn' })[0].tags).toContain('quiet:turn');
  });
});

// ---------------------------------------------------------------- 8b. classification rules + notable
describe('LiveDetector classification (breaker = long + smooth, rough = many runs, notable)', () => {
  const one = (samples: ImuSample[], ctx: LiveContext = ctx20) => {
    const det = new LiveDetector({ vehicle: 'car', calib: goodCalibration() });
    const ev = run(det, samples, ctx);
    const l = det.flush(); if (l) ev.push(l);
    return ev;
  };

  it('a slow (8 km/h) long-wheelbase crossing whose window exceeds rough_max_s is still a breaker, and notable', () => {
    // axle lag at 8 km/h for a 3.8 m wheelbase is 1.71 s: lobes + 2 x pad_s make a > 3 s window, still one event
    const ev = one(gen({ seconds: 25, seed: 31, extra: (t) => hump(t, 10, 8, 3.8) }), { ...ctx20, speedKmh: 8 });
    expect(ev).toHaveLength(1);
    expect(ev[0].t_end_mono_ms - ev[0].t_mono_ms + 2 * LIVE_PARAMS.pad_s * 1000).toBeGreaterThan(LIVE_PARAMS.rough_max_s * 1000);
    expect(ev[0].kind).toBe('breaker');
    expect(ev[0].notable).toBe(true);
  });

  it('a down-first long smooth hump is a breaker (first-lobe sign is ignored)', () => {
    const ev = one(gen({ seconds: 20, seed: 32, extra: (t) => hump(t, 10, 20, 2.45, -4, 2) }));
    expect(ev).toHaveLength(1);
    expect(ev[0].first).toBe('down');
    expect(ev[0].kind).toBe('breaker');
  });

  it('a long burst of many short sharp jolts is rough and not notable', () => {
    // 10 sharp dips 0.45 s apart: one event (gaps < merge gap), window > 3 s, >= 4 runs, short + sharp each
    const ev = one(gen({ seconds: 25, seed: 33, extra: (t) => { let a = 0; for (let k = 0; k < 10; k++) a += dip(t, 10 + 0.45 * k); return a; } }));
    expect(ev).toHaveLength(1);
    expect(ev[0].n_runs).toBeGreaterThanOrEqual(4);
    expect(ev[0].kind).toBe('rough');
    expect(ev[0].notable).toBe(false);
  });

  it('only breakers are notable (a pothole? dip is a silent mark for now); slow and quiet events are not; a bump is never notable', () => {
    const dipEv = one(gen({ seconds: 20, seed: 22, extra: (t) => dip(t, 10) }))[0];
    expect(dipEv.kind).toBe('pothole?');
    expect(dipEv.notable).toBe(false);
    const slow = one(gen({ seconds: 20, seed: 26, extra: (t) => hump(t, 10) }), { ...ctx20, speedKmh: 5 });
    expect(slow[0].tags).toContain('slow');
    expect(slow[0].notable).toBe(false);
    const quiet = one(gen({ seconds: 20, seed: 26, extra: (t) => hump(t, 10) }), { ...ctx20, quiet: 'sync' });
    expect(quiet[0].kind).toBe('breaker');
    expect(quiet[0].notable).toBe(false);
    // a single short up-first lobe: neither breaker-long nor a down-first jolt
    const bump = one(gen({ seconds: 20, seed: 34, extra: (t) => lobe(t, 10, 0.06, 5) }));
    expect(bump).toHaveLength(1);
    expect(bump[0].kind).toBe('bump');
    expect(bump[0].notable).toBe(false);
  });
});

// ---------------------------------------------------------------- 9. grade
describe('gradeOf', () => {
  it('thresholds at J_star x {1.0, 1.6}', () => {
    expect(gradeOf(2.9)).toBe(1);
    expect(gradeOf(3.0)).toBe(2);
    expect(gradeOf(4.79)).toBe(2);
    expect(gradeOf(4.81)).toBe(3);
    expect(gradeOf(10)).toBe(3);
    expect(gradeOf(0)).toBe(1);
  });

  // SUSPECTED BUG in live.ts line 233: grade3_mult * J_star = 1.6 * 3.0 = 4.800000000000001 in IEEE-754,
  // so q = 4.8 exactly compares as < the boundary and returns grade 2 instead of 3. Remove `.fails` once fixed.
  it('4.8 stays grade 2 (1.6 * 3.0 = 4.800000000000001), the same as sba/core/severity/table.py grade_of', () => {
    expect(gradeOf(4.8)).toBe(2);
  });
});

// ---------------------------------------------------------------- offline-way band-pass (hf_frac)
describe('bandpass50 matches scipy sosfiltfilt(butter(4, [0.5, 20], band, fs=50), padlen=27)', () => {
  it('on a fixed signal (fixture computed with scipy)', () => {
    const n = 120;
    const x = Array.from({ length: n }, (_, i) => Math.sin(2 * Math.PI * 1.3 * i / 50) + 0.5 * Math.sin(2 * Math.PI * 12 * i / 50)
      + 0.3 * Math.cos(2 * Math.PI * 23 * i / 50) + 0.01 * i);
    const y = bandpass50(x);
    const want: [number, number][] = [[0, 0.0041642842], [1, 0.1940455086], [30, -0.5768331532], [59, 0.3110603868],
      [60, 0.0400725915], [90, 0.8803488742], [118, 0.0202391588], [119, -0.5617744926]];
    for (const [i, v] of want) expect(y[i]).toBeCloseTo(v, 6);
  });
  it('offlineBand keeps a 3 Hz hump and removes 25 Hz chatter from hf_frac', () => {
    const pts: { t: number; r: number }[] = [];
    for (let t = 0; t < 4000; t += 1000 / 60) {
      const hump = t > 1500 && t < 1833 ? 3 * Math.sin((Math.PI * (t - 1500)) / 333) : 0;
      pts.push({ t, r: hump + 0.8 * Math.sin(2 * Math.PI * 25 * t / 1000) });
    }
    const raw = pts.filter((q) => q.t >= 1000 && q.t <= 2500).map((q) => q.r);
    const hfRaw = hfFrac(raw, 60, 8)!;
    const hfBand = hfFrac(offlineBand(pts, 1000, 2500), 50, 8)!;
    expect(hfRaw).toBeGreaterThan(0.2);
    expect(hfBand).toBeLessThan(0.1);
  });
});
