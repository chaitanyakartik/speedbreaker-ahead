// Crash detection for the WARN stage (pure, no browser APIs). Two patterns:
//  (a) fall/throw: free-fall (|a| < 0.35 g for >= 120 ms), then an impact >= 2 g within 1.5 s, then the phone settles
//      (|a| ~ 1 g, low gyro) or ends up turned > 45 deg from the gravity it had before the fall. When the vehicle is
//      moving, the settle branch alone is not enough (a bike hopping a breaker free-falls, lands at 2+ g and keeps going
//      level): the orientation change is then required.
//  (b) vehicle crash: an impact >= 4 g (two-wheeler) / 5 g (car) confirmed by a tumble (gyro > 250 deg/s within 1 s),
//      a persistent (2 s) orientation change > 60 deg, or GPS speed falling from >= 15 to < 5 km/h within 6 s. The speed
//      drop alone only counts for a measured peak >= 1.5x the threshold (a breaker then a normal stop must not fire).
// Many Android phones clip devicemotion at 2-4 g per axis: an axis repeating the same value >= 3 samples above
// clip_min_g counts as a strong impact (it meets the vehicle impact threshold) but still needs a (b) confirmation.
// The verdict is deferred: the detector holds one candidate and emits from a later push(), with t_mono_ms = impact time.
import type { ImuSample, VehicleClass } from './recorder';

export const G = 9.81;

export const CRASH_PARAMS = {
  // (a) fall
  freefall_g: 0.35,
  freefall_min_ms: 120,
  fall_impact_g: 2.0,
  fall_impact_within_ms: 1500,
  settle_window_ms: 1000,       // the phone must be still this long...
  settle_within_ms: 4000,       // ...starting within this long after the impact
  settle_mean_lo_g: 0.85,
  settle_mean_hi_g: 1.15,
  settle_sd_g: 0.06,
  settle_gyro_dps: 25,
  fall_orient_deg: 45,
  fall_moving_kmh: 8,           // above this the settle branch of (a) needs the orientation change too
  // (b) vehicle crash
  impact_g: { two_wheeler: 4.0, auto: 4.5, car: 5.0, bus: 5.0 } as Record<VehicleClass, number>,
  tumble_dps: 250,
  tumble_window_ms: 1000,       // +/- around the impact
  tumble_min_rot_deg: 60,       // integrated rotation in the window: one gyro spike is not a tumble
  orient_deg: 60,
  orient_persist_ms: 2000,
  orient_within_ms: 8000,
  speed_before_kmh: 15,
  speed_after_kmh: 5,
  speed_drop_within_ms: 6000,
  // A speed drop alone confirms only a clearly hard hit: peak >= this x the vehicle threshold, measured (not a clipped
  // plateau). A breaker that clips the sensor (or just passes 4 g on a bike) followed by an ordinary stop is not a crash.
  speed_drop_min_factor: 1.5,
  // clipping
  clip_min_g: 1.9,              // floor: quantized sensors repeat values at rest
  clip_run: 3,
  clip_eps_mps2: 0.02,
  // shared
  merge_ms: 300,                // samples this close after the first impact sample refine the same impact
  min_emit_after_ms: 1000,      // wait this long after the impact so the peak and tumble are complete
  candidate_ttl_ms: 8000,
  grav_tau_ms: 1500,            // slow gravity filter
  grav_lead_ms: 1000,           // pre-event gravity = the filter as it was this long before free-fall/impact
  orient_mean_ms: 500,          // orientation is judged on a 0.5 s mean of the accel vector
  gap_reset_ms: 1000,           // a sensor gap longer than this drops partial state
  refractory_ms: 60_000,
};

export type CrashKind = 'fall' | 'impact';
export interface CrashEvent {
  t_mono_ms: number;
  kind: CrashKind;
  peak_g: number;
  freefall_ms: number;
  tumble_dps: number | null;
  orientation_change_deg: number | null;
  speed_before_kmh: number | null;
  speed_after_kmh: number | null;
  confidence: number;
  reasons: string[];
}
export interface CrashContext { speedKmh: number | null }

type V3 = [number, number, number];
const norm = (v: V3) => Math.hypot(v[0], v[1], v[2]);
export function angleDeg(a: V3, b: V3): number {
  const na = norm(a), nb = norm(b);
  if (na < 1e-6 || nb < 1e-6) return 0;
  const c = (a[0] * b[0] + a[1] * b[1] + a[2] * b[2]) / (na * nb);
  return (Math.acos(Math.max(-1, Math.min(1, c))) * 180) / Math.PI;
}

interface Hist { t: number; v: V3; g: number; gyro: number | null; grav: V3 }

interface Candidate {
  t0: number;
  peak_g: number;
  clipped: boolean;
  freefall_ms: number;          // 0 if no free-fall preceded
  gravBefore: V3;
  speedBefore: number | null;   // max speed in the 6 s before the impact
  moving: boolean;
  gyroMax: number | null;
  rotDeg: number;
  settled: boolean;
  settleOrient: number | null;  // orientation change of the settled window
  orientMax: number;            // largest 0.5 s-mean orientation change seen
  orientSince: number | null;   // when the current > orient_deg stretch started
  orientPersist: boolean;       // > orient_deg for orient_persist_ms
  fallOrientPersist: boolean;   // > fall_orient_deg for settle_window_ms
  fallOrientSince: number | null;
  speedMin: number | null;
  speedLast: number | null;
}

export class CrashDetector {
  vehicle: VehicleClass;
  private P = CRASH_PARAMS;
  private hist: Hist[] = [];               // ~8 s of samples
  private speeds: { t: number; v: number }[] = [];
  private grav: V3 | null = null;
  private lastT: number | null = null;
  private ffStart: number | null = null;
  private lastFF: { start: number; end: number; dur: number; gravBefore: V3 } | null = null;
  private clipRun: [number, number, number] = [0, 0, 0];
  private prev: V3 | null = null;
  private cand: Candidate | null = null;
  private refractoryUntil = -Infinity;

  constructor(opts: { vehicle: VehicleClass }) { this.vehicle = opts.vehicle; }

  reset() {
    this.hist = []; this.speeds = []; this.grav = null; this.lastT = null; this.ffStart = null; this.lastFF = null;
    this.clipRun = [0, 0, 0]; this.prev = null; this.cand = null; this.refractoryUntil = -Infinity;
  }

  private gravAt(t: number): V3 | null {
    for (let i = this.hist.length - 1; i >= 0; i--) if (this.hist[i].t <= t) return this.hist[i].grav;
    return this.hist.length ? this.hist[0].grav : this.grav;
  }

  private meanVec(fromT: number, toT: number): V3 | null {
    let n = 0; const m: V3 = [0, 0, 0];
    for (let i = this.hist.length - 1; i >= 0; i--) {
      const h = this.hist[i];
      if (h.t > toT) continue;
      if (h.t < fromT) break;
      m[0] += h.v[0]; m[1] += h.v[1]; m[2] += h.v[2]; n++;
    }
    return n ? [m[0] / n, m[1] / n, m[2] / n] : null;
  }

  push(s: ImuSample, ctx: CrashContext): CrashEvent | null {
    const P = this.P;
    const t = s.t;
    const v: V3 = [s.ax, s.ay, s.az];
    if (![s.ax, s.ay, s.az, t].every(Number.isFinite)) return null;
    // A long gap (page hidden, sensor stall) or time going backwards: drop partial state.
    if (this.lastT != null && (t - this.lastT > P.gap_reset_ms || t < this.lastT)) {
      const until = this.refractoryUntil; this.reset(); this.refractoryUntil = until;
    }
    const dt = this.lastT == null ? 0 : t - this.lastT;
    this.lastT = t;

    const g = norm(v) / G;
    const gyro = s.gx != null && s.gy != null && s.gz != null ? Math.hypot(s.gx, s.gy, s.gz) : null;
    // Slow gravity filter (exponential, time-based).
    if (!this.grav) this.grav = [...v] as V3;
    else {
      const k = 1 - Math.exp(-dt / P.grav_tau_ms);
      for (let i = 0; i < 3; i++) this.grav[i] += k * (v[i] - this.grav[i]);
    }
    this.hist.push({ t, v, g, gyro, grav: [...this.grav] as V3 });
    while (this.hist.length && t - this.hist[0].t > 8000) this.hist.shift();
    if (ctx.speedKmh != null && Number.isFinite(ctx.speedKmh)) this.speeds.push({ t, v: ctx.speedKmh });
    while (this.speeds.length && t - this.speeds[0].t > 15000) this.speeds.shift();

    // Free-fall tracking.
    if (g < P.freefall_g) { if (this.ffStart == null) this.ffStart = t; }
    else if (this.ffStart != null) {
      const dur = t - this.ffStart;
      if (dur >= P.freefall_min_ms) {
        this.lastFF = { start: this.ffStart, end: t, dur, gravBefore: this.gravAt(this.ffStart - P.grav_lead_ms) ?? [...this.grav] as V3 };
      }
      this.ffStart = null;
    }

    // Per-axis clipping: the same value repeated clip_run times above clip_min_g.
    let clippedNow = false;
    for (let i = 0; i < 3; i++) {
      const same = this.prev != null && Math.abs(v[i] - this.prev[i]) <= P.clip_eps_mps2 && Math.abs(v[i]) >= P.clip_min_g * G;
      this.clipRun[i] = same ? this.clipRun[i] + 1 : (Math.abs(v[i]) >= P.clip_min_g * G ? 1 : 0);
      if (this.clipRun[i] >= P.clip_run) clippedNow = true;
    }
    this.prev = v;

    if (t < this.refractoryUntil) { this.cand = null; return null; }

    const vthr = P.impact_g[this.vehicle] ?? P.impact_g.car;
    const ffRecent = this.lastFF && t - this.lastFF.end <= P.fall_impact_within_ms ? this.lastFF : null;

    // Open a candidate.
    if (!this.cand) {
      const fallTrig = ffRecent != null && g >= P.fall_impact_g;
      if (fallTrig || g >= vthr || clippedNow) {
        const gravBefore = ffRecent ? ffRecent.gravBefore : (this.gravAt(t - P.grav_lead_ms) ?? [...this.grav] as V3);
        let speedBefore: number | null = null;
        for (const sp of this.speeds) if (t - sp.t <= P.speed_drop_within_ms && sp.t <= t) speedBefore = Math.max(speedBefore ?? -Infinity, sp.v);
        // Tumble window starts tumble_window_ms before the impact.
        let gyroMax: number | null = null, rot = 0;
        for (let i = 1; i < this.hist.length; i++) {
          const h = this.hist[i];
          if (t - h.t > P.tumble_window_ms) continue;
          if (h.gyro != null) { gyroMax = Math.max(gyroMax ?? 0, h.gyro); rot += h.gyro * (h.t - this.hist[i - 1].t) / 1000; }
        }
        this.cand = {
          t0: t, peak_g: g, clipped: clippedNow, freefall_ms: ffRecent ? ffRecent.dur : 0, gravBefore, speedBefore,
          moving: (ctx.speedKmh ?? speedBefore ?? 0) > P.fall_moving_kmh || (speedBefore ?? 0) > P.fall_moving_kmh,
          gyroMax, rotDeg: rot, settled: false, settleOrient: null, orientMax: 0, orientSince: null, orientPersist: false,
          fallOrientPersist: false, fallOrientSince: null, speedMin: ctx.speedKmh, speedLast: ctx.speedKmh,
        };
        return null;
      }
      return null;
    }

    // Update the open candidate.
    const c = this.cand;
    const since = t - c.t0;
    if (since <= P.merge_ms) { c.peak_g = Math.max(c.peak_g, g); if (clippedNow) c.clipped = true; }
    if (since <= P.tumble_window_ms && gyro != null) {
      c.gyroMax = Math.max(c.gyroMax ?? 0, gyro);
      c.rotDeg += (gyro * dt) / 1000;
    }
    if (ctx.speedKmh != null) {
      c.speedLast = ctx.speedKmh;
      if (since <= P.speed_drop_within_ms) c.speedMin = Math.min(c.speedMin ?? Infinity, ctx.speedKmh);
    }
    // Orientation on a 0.5 s mean, only once the impact has passed.
    if (since >= P.orient_mean_ms) {
      const m = this.meanVec(t - P.orient_mean_ms, t);
      if (m) {
        const ang = angleDeg(m, c.gravBefore);
        // only trust it while the mean looks like gravity (not mid-tumble)
        const mg = norm(m) / G;
        const gravLike = mg > 0.7 && mg < 1.3;
        if (gravLike) c.orientMax = Math.max(c.orientMax, ang);
        if (gravLike && ang > P.orient_deg && since <= P.orient_within_ms) {
          if (c.orientSince == null) c.orientSince = t;
          if (t - c.orientSince >= P.orient_persist_ms) c.orientPersist = true;
        } else c.orientSince = null;
        if (gravLike && ang > P.fall_orient_deg && since <= P.settle_within_ms + P.settle_window_ms) {
          if (c.fallOrientSince == null) c.fallOrientSince = t;
          if (t - c.fallOrientSince >= P.settle_window_ms) c.fallOrientPersist = true;
        } else c.fallOrientSince = null;
      }
    }
    // Settle: the last settle_window_ms are still, starting after the impact and within settle_within_ms.
    if (!c.settled && since >= P.settle_window_ms && since <= P.settle_within_ms + P.settle_window_ms) {
      const from = t - P.settle_window_ms;
      if (from > c.t0) {
        let n = 0, sum = 0, sum2 = 0, gmax = 0, gyroSeen = false;
        for (let i = this.hist.length - 1; i >= 0 && this.hist[i].t >= from; i--) {
          const h = this.hist[i]; n++; sum += h.g; sum2 += h.g * h.g;
          if (h.gyro != null) { gyroSeen = true; gmax = Math.max(gmax, h.gyro); }
        }
        if (n >= 5) {
          const mean = sum / n, sd = Math.sqrt(Math.max(0, sum2 / n - mean * mean));
          if (mean >= P.settle_mean_lo_g && mean <= P.settle_mean_hi_g && sd <= P.settle_sd_g && (!gyroSeen || gmax <= P.settle_gyro_dps)) {
            c.settled = true;
            const m = this.meanVec(from, t);
            c.settleOrient = m ? angleDeg(m, c.gravBefore) : null;
          }
        }
      }
    }

    if (since < P.min_emit_after_ms) return null;

    // (b) vehicle crash
    const strong = c.peak_g >= vthr || c.clipped;
    const tumble = c.gyroMax != null && c.gyroMax > P.tumble_dps && c.rotDeg >= P.tumble_min_rot_deg;
    const speedDrop = c.speedBefore != null && c.speedBefore >= P.speed_before_kmh && c.speedMin != null && c.speedMin < P.speed_after_kmh;
    const hardHit = !c.clipped && c.peak_g >= vthr * P.speed_drop_min_factor;
    const vehicleOk = strong && (tumble || c.orientPersist || (speedDrop && hardHit));
    // (a) fall
    const fallImpact = c.freefall_ms >= P.freefall_min_ms && c.peak_g >= P.fall_impact_g;
    const fallOrient = c.fallOrientPersist || (c.settleOrient != null && c.settleOrient > P.fall_orient_deg);
    const fallOk = fallImpact && (fallOrient || (c.settled && !c.moving));

    if (vehicleOk || fallOk) {
      const kind: CrashKind = fallOk && !(vehicleOk && speedDrop) ? 'fall' : 'impact';
      const reasons: string[] = [];
      if (c.freefall_ms) reasons.push(`freefall_${Math.round(c.freefall_ms)}ms`);
      reasons.push(`peak_${c.peak_g.toFixed(1)}g`);
      if (c.clipped) reasons.push('clipped');
      if (c.peak_g >= vthr) reasons.push(`impact>=${vthr}g`);
      if (tumble) reasons.push('tumble');
      if (c.orientPersist) reasons.push('orientation_persist');
      else if (fallOrient) reasons.push('orientation_change');
      if (speedDrop) reasons.push('speed_drop');
      if (c.settled) reasons.push('settled');
      let conf: number;
      if (kind === 'fall') conf = 0.6 + (c.settled ? 0.15 : 0) + (fallOrient ? 0.15 : 0) + (c.peak_g >= 3 ? 0.05 : 0);
      else conf = 0.5 + [tumble, c.orientPersist, speedDrop].filter(Boolean).length * 0.15 + (c.peak_g >= vthr * 1.5 || c.clipped ? 0.05 : 0);
      const ev: CrashEvent = {
        t_mono_ms: c.t0, kind, peak_g: round2(c.peak_g), freefall_ms: Math.round(c.freefall_ms),
        tumble_dps: c.gyroMax == null ? null : Math.round(c.gyroMax),
        orientation_change_deg: c.orientMax > 0 || c.settleOrient != null ? Math.round(Math.max(c.orientMax, c.settleOrient ?? 0)) : null,
        speed_before_kmh: c.speedBefore == null ? null : round2(c.speedBefore),
        speed_after_kmh: c.speedLast == null ? null : round2(c.speedLast),
        confidence: round2(Math.min(0.99, conf)), reasons,
      };
      this.cand = null;
      this.lastFF = null;
      this.refractoryUntil = t + P.refractory_ms;
      return ev;
    }
    if (since > P.candidate_ttl_ms) { this.cand = null; }
    return null;
  }
}

function round2(x: number) { return Math.round(x * 100) / 100; }
