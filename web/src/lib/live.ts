// Live (causal) detector + flat-road calibration, for the recording phase's live feed.
// Pure: no DOM, no globals. The browser wiring is in livesession.ts.
//
// It mirrors the offline detector (sba/core/detect, SPEC §8.6-8.7) closely enough to be a useful live readout, but it
// is NOT the detector of record: its TRIGGER is causal (one-pole high-pass instead of zero-phase band-pass) and it
// decides in real time. The offline `make process` result stays the truth; live events are logged in the drive.
// hf_frac, though, is computed the offline way once an event closes (offlineBand: the buffered raw signal resampled to
// 50 Hz and zero-phase band-passed 0.5-20 Hz): on the causal signal it read 0.15-0.43 on main-road breakers that
// offline reads 0.02-0.23, because the causal chain keeps everything above 20 Hz (results/live-fix-2026-12-19).
//
// Calibration: 10-20 s on a road the passenger says is flat. It measures
//   - g_hat: the gravity direction in phone axes (so "vertical" is right for this mount), and
//   - sigma: the vehicle+phone vibration background on a flat road (1.4826 x MAD of the high-passed vertical).
// The live threshold is then max(T_min, k_sigma x sigma) x k_thresh(vehicle), exactly the offline formula, with the
// calibrated sigma as the background instead of the trailing-30 s one.

import type { ImuSample } from './recorder';

// Constants copied from sba/params/default.json (live.test.ts checks they still match).
export const LIVE_PARAMS = {
  T_min_mps2: 1.2,
  k_sigma: 4.0,
  pad_s: 0.5,
  merge_min_s: 0.6,
  merge_wb_mult: 1.3,
  rough_max_s: 3.0,
  front_wb_mult: 0.6,
  hf_hz: 8.0,
  bp_low_hz: 0.5,
  bp_high_hz: 20.0,
  bp_order: 4,
  rate_hi_hz: 50,
  slow_kmh: 8.0,
  breaker_min_len_m: 1.0,
  breaker_max_hf_frac: 0.35,
  profile_hi_min_hz: 45,
  v_ref_kmh: 20.0,
  gamma: 1.0,
  hit_speed_kmh: [10.0, 40.0] as [number, number],
  J_star: 3.0,
  grade2_mult: 1.0,
  grade3_mult: 1.6,
  gap_break_ms: 500,
  bg_window_s: 30.0,
  vehicles: {
    car: { k_thresh: 1.0, wheelbase_m: 2.45 },
    auto: { k_thresh: 1.2, wheelbase_m: 2.0 },
    two_wheeler: { k_thresh: 1.5, wheelbase_m: 1.3 },
    bus: { k_thresh: 1.0, wheelbase_m: 5.5 },
  } as Record<string, { k_thresh: number; wheelbase_m: number }>,
};
export type LiveParams = typeof LIVE_PARAMS;

// LIVE-ONLY classification constants (not in sba/params/default.json, so the constants test does not cover them).
// IN-SAMPLE: picked from ONE labelled real drive (bus, 20.6 min, 01MA4MR9ZJW8WVYA7GN37P348P, tools/label_match.py):
// offline, every caught breaker had hit_len >= 1 m and hf_frac <= 0.15, the false "breakers" 0.32-0.55. Not tuned on
// a second drive yet; re-check before trusting.
/** A long first-hit cluster is a breaker only when less than this share of its energy is above hf_hz. IN-SAMPLE. */
export const LIVE_BREAKER_MAX_HF = 0.25;
/** "pothole?" needs at least this hf_frac (a sharp jolt) when hf_frac is known. IN-SAMPLE guess, same drive. */
export const LIVE_POTHOLE_MIN_HF = 0.35;
/** "rough" needs at least this many separate trigger runs inside a long window (a slow breaker crossing has 1-3). */
export const LIVE_ROUGH_MIN_RUNS = 4;

const MAD_SCALE = 1.4826;
const WARMUP_S = 1.0; // the high-pass settles in ~1 / (2 pi 0.5 Hz) = 0.3 s; drop the first second

// ---------------------------------------------------------------- small helpers
export function medianOf(xs: number[]): number {
  if (!xs.length) return NaN;
  const s = [...xs].sort((a, b) => a - b);
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}
export function madSigma(xs: number[]): number {
  if (xs.length < 3) return NaN;
  const m = medianOf(xs);
  return MAD_SCALE * medianOf(xs.map((x) => Math.abs(x - m)));
}
function quantile(xs: number[], q: number): number {
  if (!xs.length) return NaN;
  const s = [...xs].sort((a, b) => a - b);
  return s[Math.min(s.length - 1, Math.max(0, Math.round(q * (s.length - 1))))];
}
function angleDeg(u: number[], v: number[]): number {
  const nu = Math.hypot(u[0], u[1], u[2]), nv = Math.hypot(v[0], v[1], v[2]);
  if (nu < 1e-9 || nv < 1e-9) return NaN;
  const c = Math.max(-1, Math.min(1, (u[0] * v[0] + u[1] * v[1] + u[2] * v[2]) / (nu * nv)));
  return (Math.acos(c) * 180) / Math.PI;
}

/** Share of energy above fHz in a (roughly uniformly sampled) window; naive DFT, n <= ~250 here. */
export function hfFrac(x: number[], fs: number, fHz: number): number | null {
  const n = x.length;
  if (n < 8 || !(fs > 0)) return null;
  const mean = x.reduce((a, b) => a + b, 0) / n;
  let tot = 0, hi = 0;
  for (let k = 1; k <= n >> 1; k++) {
    let re = 0, im = 0;
    for (let i = 0; i < n; i++) { const ph = (-2 * Math.PI * k * i) / n; re += (x[i] - mean) * Math.cos(ph); im += (x[i] - mean) * Math.sin(ph); }
    const p = re * re + im * im;
    tot += p;
    if ((k * fs) / n > fHz) hi += p;
  }
  return tot > 0 ? hi / tot : null;
}

// The offline band-pass (sba/core/detect/filters.py) for the 50 Hz grid, as second-order sections. Generated with
//   scipy.signal.butter(4, [0.5, 20], btype='band', fs=50, output='sos')   and   scipy.signal.sosfilt_zi(sos)
// i.e. bp_order, [bp_low_hz, bp_high_hz], rate_hi_hz from default.json (live.test.ts checks the params and a scipy
// fixture). Each row: b0 b1 b2 a0 a1 a2.
const BP50_SOS: number[][] = [
  [0.396501183627885, 0.79300236725577, 0.396501183627885, 1, 1.0365360491847486, 0.29108955021732275],
  [1, 2, 1, 1, 1.322951125070132, 0.6372872055470262],
  [1, -2, 1, 1, -1.8849725261833619, 0.8888333411968441],
  [1, -2, 1, 1, -1.9498610295639833, 0.9537386591370829],
];
const BP50_ZI: number[][] = [
  [0.28488191119585243, 0.19815768502995595], [0.2393307379461813, 0.09462394922930384],
  [-0.9207138327699186, 0.9207138327699186], [0, 0],
];

function sosfilt(x: number[], x0: number): number[] {
  // direct form II transposed per section, initial state zi x x0 (scipy sosfilt with zi = sosfilt_zi * x[0])
  let y = x.slice();
  BP50_SOS.forEach((c, k) => {
    let z1 = BP50_ZI[k][0] * x0, z2 = BP50_ZI[k][1] * x0;
    const out = new Array<number>(y.length);
    for (let i = 0; i < y.length; i++) {
      const xi = y[i];
      const yi = c[0] * xi + z1;
      z1 = c[1] * xi - c[4] * yi + z2;
      z2 = c[2] * xi - c[5] * yi;
      out[i] = yi;
    }
    y = out;
  });
  return y;
}

/** scipy.signal.sosfiltfilt(BP50_SOS, x, padlen) (odd extension, steady-state initial conditions). */
export function bandpass50(x: number[], padlen = 27): number[] {
  const n = x.length;
  const pl = Math.min(padlen, n - 1);
  if (n < 2) return x.map(() => 0);
  const ext: number[] = [];
  for (let i = pl; i >= 1; i--) ext.push(2 * x[0] - x[i]);
  for (const v of x) ext.push(v);
  for (let i = n - 2; i >= n - 1 - pl; i--) ext.push(2 * x[n - 1] - x[i]);
  let y = sosfilt(ext, ext[0]);
  y.reverse();
  y = sosfilt(y, y[0]);
  y.reverse();
  return y.slice(pl, pl + n);
}

/** The offline a_hp on [t0, t1]: raw samples (uneven browser rate) linearly resampled to the rate_hi_hz grid, median
 *  removed, zero-phase band-passed (filters.py, padlen 27), then cut to the window. The whole buffer is filtered so the
 *  window edges see real signal, not padding. Returns the windowed values; the grid rate is rate_hi_hz. */
export function offlineBand(pts: { t: number; r: number }[], t0: number, t1: number, rateHz = LIVE_PARAMS.rate_hi_hz): number[] {
  if (pts.length < 4) return [];
  const step = 1000 / rateHz;
  const grid: number[] = [], gt: number[] = [];
  let j = 0;
  for (let t = pts[0].t; t <= pts[pts.length - 1].t; t += step) {
    while (j + 1 < pts.length - 1 && pts[j + 1].t <= t) j++;
    const a = pts[j], b = pts[j + 1];
    const u = b.t > a.t ? Math.min(1, Math.max(0, (t - a.t) / (b.t - a.t))) : 0;
    grid.push(a.r + u * (b.r - a.r)); gt.push(t);
  }
  const med = medianOf(grid);
  const y = bandpass50(grid.map((v) => v - med));
  const out: number[] = [];
  for (let i = 0; i < y.length; i++) if (gt[i] >= t0 && gt[i] <= t1) out.push(y[i]);
  return out;
}

/** Causal high-pass: two cascaded one-pole stages at fc, dt-aware (the browser rate is uneven). */
export class HighPass {
  private x1 = 0; private y1 = 0; private y2 = 0; private z1 = 0; private t: number | null = null;
  constructor(private fc: number) {}
  reset() { this.t = null; }
  step(t_ms: number, x: number): number {
    if (this.t === null) { this.t = t_ms; this.x1 = x; this.y1 = 0; this.z1 = 0; this.y2 = 0; return 0; }
    const dt = Math.max(1e-4, (t_ms - this.t) / 1000);
    this.t = t_ms;
    const rc = 1 / (2 * Math.PI * this.fc);
    const a = rc / (rc + dt);
    const y = a * (this.y1 + x - this.x1);
    this.x1 = x; this.y1 = y;
    const y2 = a * (this.y2 + y - this.z1);
    this.z1 = y; this.y2 = y2;
    return y2;
  }
}

// ---------------------------------------------------------------- calibration
export interface Calibration {
  v: 1;
  at_epoch_ms: number;
  duration_s: number;
  n: number;
  hz: number | null;
  vehicle: string;
  mount: string;
  mode: 'vertical' | 'magnitude';      // vertical = a . g_hat - |g| ; magnitude = |a| - |g| (no stable gravity)
  g_hat: [number, number, number] | null;
  g_norm: number;
  tilt_spread_deg: number | null;      // median angle of samples from g_hat (phone wobble in the mount)
  sigma_mps2: number;                  // flat-road background: 1.4826 x MAD of the high-passed vertical
  rms_mps2: number;
  p99_abs_mps2: number;
  peak_abs_mps2: number;
  speed_kmh_median: number | null;
  threshold_mps2: number;              // the live trigger level this calibration gives
  quality: 'good' | 'fair' | 'poor';
  warnings: string[];
}

export function liveThreshold(sigma: number | null, vehicle: string, p: LiveParams = LIVE_PARAMS): number {
  const veh = p.vehicles[vehicle] ?? p.vehicles.car;
  const base = sigma != null && Number.isFinite(sigma) ? Math.max(p.T_min_mps2, p.k_sigma * sigma) : p.T_min_mps2;
  return base * veh.k_thresh;
}

/** Compute a calibration from the samples of a 10-20 s flat-road window. speeds: GPS km/h values seen meanwhile. */
export function computeCalibration(samples: ImuSample[], speedsKmh: number[], opts: { vehicle: string; mount: string; now_epoch_ms: number },
  p: LiveParams = LIVE_PARAMS): Calibration {
  const warnings: string[] = [];
  const n = samples.length;
  const dur = n > 1 ? (samples[n - 1].t - samples[0].t) / 1000 : 0;
  const dts: number[] = [];
  for (let i = 1; i < n; i++) { const d = samples[i].t - samples[i - 1].t; if (d > 0 && d < 1000) dts.push(d); }
  const hz = dts.length ? 1000 / medianOf(dts) : null;
  const norms = samples.map((s) => Math.hypot(s.ax, s.ay, s.az));
  const g_norm = medianOf(norms);
  const med = [medianOf(samples.map((s) => s.ax)), medianOf(samples.map((s) => s.ay)), medianOf(samples.map((s) => s.az))];
  const mn = Math.hypot(med[0], med[1], med[2]);
  let g_hat: [number, number, number] | null = mn > 1e-6 ? [med[0] / mn, med[1] / mn, med[2] / mn] : null;
  let spread: number | null = null;
  if (g_hat) {
    const angs = samples.map((s) => angleDeg([s.ax, s.ay, s.az], g_hat!)).filter((a) => Number.isFinite(a));
    spread = angs.length ? medianOf(angs) : null;
    if (spread != null && spread > 10) { warnings.push(`Phone moved or wobbled a lot (${spread.toFixed(0)}° spread): fix the mount and redo.`); g_hat = null; }
  }
  const mode: Calibration['mode'] = g_hat ? 'vertical' : 'magnitude';
  const hp = new HighPass(p.bp_low_hz);
  const hpv: number[] = [];
  const t0 = n ? samples[0].t : 0;
  let lastT: number | null = null;
  for (const s of samples) {
    if (lastT != null && s.t - lastT > p.gap_break_ms) hp.reset();
    lastT = s.t;
    const raw = verticalOf(s, g_hat, g_norm);
    const y = hp.step(s.t, raw);
    if ((s.t - t0) / 1000 >= WARMUP_S) hpv.push(y);
  }
  const sigma = madSigma(hpv);
  const abs = hpv.map(Math.abs);
  const rms = hpv.length ? Math.sqrt(hpv.reduce((a, b) => a + b * b, 0) / hpv.length) : NaN;
  const peak = abs.length ? Math.max(...abs) : NaN;
  const p99 = quantile(abs, 0.99);
  const sp = speedsKmh.filter((v) => Number.isFinite(v));
  const vMed = sp.length ? medianOf(sp) : null;
  const thr = liveThreshold(Number.isFinite(sigma) ? sigma : null, opts.vehicle, p);

  if (dur < 8) warnings.push(`Only ${dur.toFixed(1)} s of motion data: redo for at least 10 s.`);
  if (hz != null && hz < 25) warnings.push(`Motion rate ${hz.toFixed(0)} Hz is too low for detection.`);
  if (vMed == null) warnings.push('No GPS speed during calibration: the baseline is fine, but redo while moving if you can.');
  else if (vMed < 10) warnings.push(`You were nearly stopped (${vMed.toFixed(0)} km/h): this measured the idle engine, not the road. Redo at 20-40 km/h on a flat road.`);
  if (Number.isFinite(peak) && peak > thr) warnings.push(`A jolt of ${peak.toFixed(1)} m/s² happened during calibration (above the trigger ${thr.toFixed(1)}): the road was not flat. Redo.`);
  if (Number.isFinite(sigma) && sigma * p.k_sigma > p.T_min_mps2 * 1.5) warnings.push(`Flat-road vibration is high (σ ${sigma.toFixed(2)} m/s²): the live trigger is raised to ${thr.toFixed(1)} m/s².`);
  const bad = dur < 8 || (hz != null && hz < 25) || (Number.isFinite(peak) && peak > thr) || !Number.isFinite(sigma);
  const quality: Calibration['quality'] = bad ? 'poor' : warnings.length ? 'fair' : 'good';
  const r = (x: number, k = 4) => (Number.isFinite(x) ? Math.round(x * 10 ** k) / 10 ** k : NaN);
  return {
    v: 1, at_epoch_ms: opts.now_epoch_ms, duration_s: r(dur, 2), n, hz: hz != null ? r(hz, 1) : null,
    vehicle: opts.vehicle, mount: opts.mount, mode,
    g_hat: g_hat ? [r(g_hat[0]), r(g_hat[1]), r(g_hat[2])] : null, g_norm: r(g_norm),
    tilt_spread_deg: spread != null ? r(spread, 2) : null,
    sigma_mps2: r(sigma), rms_mps2: r(rms), p99_abs_mps2: r(p99), peak_abs_mps2: r(peak),
    speed_kmh_median: vMed != null ? r(vMed, 1) : null, threshold_mps2: r(thr, 3), quality, warnings,
  };
}

export function verticalOf(s: ImuSample, g_hat: [number, number, number] | null, g_norm: number): number {
  if (g_hat) return s.ax * g_hat[0] + s.ay * g_hat[1] + s.az * g_hat[2] - g_norm;
  return Math.hypot(s.ax, s.ay, s.az) - g_norm;
}

// ---------------------------------------------------------------- live detector
export type LiveKind = 'breaker' | 'bump' | 'pothole?' | 'rough';
export interface LiveEvent {
  id: number;
  t_mono_ms: number;        // first trigger (the offline t_e)
  t_end_mono_ms: number;
  kind: LiveKind;
  grade: 1 | 2 | 3;
  q_mps2: number;           // severity index: jolt_front x (v_ref / v), or jolt_front when the speed is unknown/too low
  speed_normalised: boolean;
  jolt_peak: number;
  jolt_front: number;
  x_baseline: number | null; // jolt_peak / calibrated sigma
  dur_s: number;
  hit_len_m: number | null;
  hf_frac: number | null;
  first: 'up' | 'down';
  speed_kmh: number | null;
  threshold: number;
  lat: number | null;
  lon: number | null;
  tags: string[];           // slow | quiet:<reason> | uncalibrated | no_speed | fast
  /** Worth popping up / speaking: kind breaker or pothole?, and not tagged slow or quiet:*. The rest is log-only. */
  notable: boolean;
  /** Separate trigger runs (|y| crossing the threshold again after dropping below it) inside the event. */
  n_runs: number;
}

export interface LiveContext { speedKmh: number | null; lat: number | null; lon: number | null; quiet: string | null }

interface Pt { t: number; y: number }
interface HPt extends Pt { r: number }   // r: the raw vertical before the high-pass (for the offline-way hf_frac)

export function gradeOf(q: number, p: LiveParams = LIVE_PARAMS): 1 | 2 | 3 {
  if (q < p.grade2_mult * p.J_star) return 1;
  if (q < p.grade3_mult * p.J_star) return 2;
  return 3;
}

export class LiveDetector {
  readonly p: LiveParams;
  vehicle: string;
  calib: Calibration | null;
  /** Running |y| trace for a sparkline: the last ~10 s. */
  trace: Pt[] = [];
  private hp: HighPass;
  private hist: HPt[] = [];              // last ~4 s of high-passed (y) and raw (r) vertical
  private bg: number[] = [];             // quiet-sample |y| ring for the uncalibrated running background
  private bgSigma: number | null = null;
  private bgAt = 0;
  private lastT: number | null = null;
  private startT: number | null = null;
  private open: { tFirst: number; tLast: number; trig: number[]; ctx: LiveContext; thr: number; runs: number } | null = null;
  private prevTrig = false;
  private nextId = 1;
  private gNorm: number | null = null;   // uncalibrated: running |a| mean

  constructor(opts: { vehicle: string; calib: Calibration | null; p?: LiveParams }) {
    this.p = opts.p ?? LIVE_PARAMS;
    this.vehicle = opts.vehicle;
    this.calib = opts.calib;
    this.hp = new HighPass(this.p.bp_low_hz);
  }

  setCalibration(c: Calibration | null) { this.calib = c; this.hp.reset(); this.open = null; this.startT = null; this.prevTrig = false; }

  get wheelbase(): number { return (this.p.vehicles[this.vehicle] ?? this.p.vehicles.car).wheelbase_m; }

  threshold(): number {
    const sig = this.calib && Number.isFinite(this.calib.sigma_mps2) ? this.calib.sigma_mps2 : this.bgSigma;
    return liveThreshold(sig, this.vehicle, this.p);
  }

  /** Feed one sample; returns a finished event (at most one per call) or null. */
  push(s: ImuSample, ctx: LiveContext): LiveEvent | null {
    const p = this.p;
    if (this.lastT != null && s.t - this.lastT > p.gap_break_ms) {
      // a gap (page suspended): drop any open event and restart the filter, like a segment break offline
      this.hp.reset(); this.open = null; this.startT = null; this.hist = []; this.prevTrig = false;
    }
    this.lastT = s.t;
    if (this.startT == null) this.startT = s.t;
    let raw: number;
    if (this.calib && this.calib.mode === 'vertical' && this.calib.g_hat) raw = verticalOf(s, this.calib.g_hat, this.calib.g_norm);
    else {
      const m = Math.hypot(s.ax, s.ay, s.az);
      this.gNorm = this.gNorm == null ? m : this.gNorm + 0.002 * (m - this.gNorm);
      raw = m - (this.calib ? this.calib.g_norm : this.gNorm);
    }
    const y = this.hp.step(s.t, raw);
    const warm = (s.t - this.startT) / 1000 >= WARMUP_S;
    this.hist.push({ t: s.t, y, r: raw });
    // keep 4 s, and never drop a sample of the open event: a slow long-wheelbase crossing (bus at 10 km/h: merge gap
    // 2.6 s) outlasts 4 s, and finish() then measured hit_len from the wrong place (0.0-0.7 m on real breakers).
    const keepFrom = this.open ? Math.min(s.t - 4000, this.open.tFirst - this.p.pad_s * 1000) : s.t - 4000;
    while (this.hist.length && this.hist[0].t < keepFrom) this.hist.shift();
    while (this.hist.length && this.hist[0].t < s.t - 20000) this.hist.shift(); // hard cap: an event never holds >20 s
    this.trace.push({ t: s.t, y });
    while (this.trace.length && this.trace[0].t < s.t - 10000) this.trace.shift();
    if (!warm) return null;

    const thr = this.threshold();
    const trig = Math.abs(y) > thr;
    let done: LiveEvent | null = null;
    if (this.open) {
      const v = Math.max(ctx.speedKmh ?? 0, p.slow_kmh) / 3.6;
      const gap = Math.max(p.merge_min_s, (p.merge_wb_mult * this.wheelbase) / v) * 1000;
      if (trig) { this.open.tLast = s.t; this.open.trig.push(s.t); if (!this.prevTrig) this.open.runs++; }
      else if (s.t - this.open.tLast > Math.max(gap, p.pad_s * 1000)) { done = this.finish(); }
    } else if (trig) {
      this.open = { tFirst: s.t, tLast: s.t, trig: [s.t], ctx: { ...ctx }, thr, runs: 1 };
    }
    this.prevTrig = trig;
    if (!trig && !this.open) this.updateBackground(s.t, y);
    return done;
  }

  /** Close an open event now (e.g. at Stop). */
  flush(): LiveEvent | null { return this.open ? this.finish() : null; }

  private updateBackground(t: number, y: number) {
    this.bg.push(y);
    const maxN = 60 * this.p.bg_window_s; // ~30 s at 60 Hz
    if (this.bg.length > maxN) this.bg.splice(0, this.bg.length - maxN);
    if (t - this.bgAt > 1000 && this.bg.length >= 300) { this.bgAt = t; this.bgSigma = madSigma(this.bg); }
  }

  private finish(): LiveEvent {
    const p = this.p;
    const o = this.open!;
    this.open = null;
    const t0 = o.tFirst - p.pad_s * 1000, t1 = o.tLast + p.pad_s * 1000;
    const win = this.hist.filter((q) => q.t >= t0 && q.t <= t1);
    const ctx = o.ctx;
    const vKmh = ctx.speedKmh;
    const v = Math.max(vKmh ?? 0, p.slow_kmh) / 3.6;
    const wb = this.wheelbase;
    const absW = win.map((q) => Math.abs(q.y));
    const jolt_peak = absW.length ? Math.max(...absW) : 0;
    const frontEnd = o.tFirst + ((p.front_wb_mult * wb) / v) * 1000;
    const front = win.filter((q) => q.t >= o.tFirst && q.t <= frontEnd).map((q) => Math.abs(q.y));
    const jolt_front = front.length ? Math.max(...front) : jolt_peak;
    // first-hit cluster duration: above 0.5 T from the start of the run holding t_e until the rear axle (t_e + wb/v)
    const half = 0.5 * o.thr;
    let iE = win.findIndex((q) => q.t >= o.tFirst);
    if (iE < 0) iE = 0;
    let s = iE;
    while (s > 0 && Math.abs(win[s - 1].y) > half) s--;
    const cEnd = o.tFirst + (wb / v) * 1000;
    let dur = 0;
    for (let i = Math.max(1, s); i < win.length && win[i].t <= cEnd; i++) {
      if (Math.abs(win[i].y) > half) dur += (win[i].t - win[i - 1].t) / 1000;
    }
    const hit_len_m = vKmh != null && vKmh > 0 ? dur * (vKmh / 3.6) : null;
    // the sign of the first lobe that crosses half the threshold: up-first = hump-like, down-first = dip-like
    const firstIdx = win.findIndex((q) => Math.abs(q.y) > half);
    const first: 'up' | 'down' = firstIdx >= 0 && win[firstIdx].y < 0 ? 'down' : 'up';
    const span = win.length > 1 ? (win[win.length - 1].t - win[0].t) / 1000 : 0;
    const fs = span > 0 ? (win.length - 1) / span : 0;
    // hf_frac the offline way (features.band_energy_frac on the 0.5-20 Hz zero-phase band, 50 Hz grid): the causal y
    // keeps 20-30 Hz seat/engine vibration that offline filters out, which read breakers as "sharp" (DIAGNOSIS.md).
    const hf = fs >= p.profile_hi_min_hz ? hfFrac(offlineBand(this.hist, t0, t1, p.rate_hi_hz), p.rate_hi_hz, p.hf_hz) : null;
    const long = (t1 - t0) / 1000 > p.rough_max_s;

    // Classification (live only; the offline detector of record is unchanged). From the first labelled bus drive:
    //  - breaker: a long, smooth first-hit cluster, whatever the window length (a slow long-wheelbase crossing runs
    //    past rough_max_s) and whatever the first-lobe sign (real breakers came out down-first as often as up-first).
    //    hf null (motion rate under profile_hi_min_hz) keeps the length test alone, as before.
    //  - rough: a long window that is not breaker-like and holds >= LIVE_ROUGH_MIN_RUNS separate trigger runs.
    //  - pothole?: a short (hit_len < 1 m or unknown), sharp (hf >= LIVE_POTHOLE_MIN_HF when known), down-first jolt.
    //  - else bump.
    const breakerLike = hit_len_m != null && hit_len_m >= p.breaker_min_len_m && (hf == null || hf < LIVE_BREAKER_MAX_HF);
    const short = hit_len_m == null || hit_len_m < p.breaker_min_len_m;
    const sharp = hf == null || hf >= LIVE_POTHOLE_MIN_HF;
    let kind: LiveKind;
    if (breakerLike) kind = 'breaker';
    else if (long && o.runs >= LIVE_ROUGH_MIN_RUNS) kind = 'rough';
    else if (first === 'down' && short && sharp) kind = 'pothole?';
    else kind = 'bump';

    const tags: string[] = [];
    let q = jolt_front, norm = false;
    if (vKmh == null) tags.push('no_speed');
    else if (vKmh < p.slow_kmh) tags.push('slow');
    else {
      q = jolt_front * (p.v_ref_kmh / vKmh) ** p.gamma; norm = true;
      if (vKmh > p.hit_speed_kmh[1]) tags.push('fast');
    }
    if (ctx.quiet) tags.push(`quiet:${ctx.quiet}`);
    if (!this.calib) tags.push('uncalibrated');
    const sig = this.calib?.sigma_mps2;
    const r = (x: number, k = 3) => Math.round(x * 10 ** k) / 10 ** k;
    return {
      id: this.nextId++, t_mono_ms: r(o.tFirst, 1), t_end_mono_ms: r(o.tLast, 1), kind, grade: gradeOf(q, p), q_mps2: r(q),
      speed_normalised: norm, jolt_peak: r(jolt_peak), jolt_front: r(jolt_front),
      x_baseline: sig && sig > 0 ? r(jolt_peak / sig, 1) : null, dur_s: r(dur), hit_len_m: hit_len_m != null ? r(hit_len_m, 2) : null,
      hf_frac: hf != null ? r(hf) : null, first, speed_kmh: vKmh != null ? r(vKmh, 1) : null, threshold: r(o.thr),
      lat: ctx.lat, lon: ctx.lon, tags,
      // Only breakers pop/speak for now: on the bus drive 25 of 30 notable pothole? events were on no tap and it caught
      // 1 of 10 pothole taps (LEARNINGS 2026-12-18). pothole? still shows as a silent mark. Revisit with a 2nd labelled drive.
      notable: kind === 'breaker' && !tags.some((t) => t === 'slow' || t.startsWith('quiet:')),
      n_runs: o.runs,
    };
  }
}
