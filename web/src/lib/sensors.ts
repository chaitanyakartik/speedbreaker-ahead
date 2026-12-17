// devicemotion capture (SPEC §8.1). One page-wide listener; the recorder, /check and /debug subscribe to it.
// The rate is measured from event.timeStamp deltas; event.interval is stored raw and never trusted (some browsers
// have reported seconds).
import { useEffect, useState } from 'preact/hooks';
import { setStatus } from './status';
import type { ImuSample } from './recorder';
import { median } from './recorder';

// 'prompt' / 'default': newer Chromium also has requestPermission() and can answer 'prompt'; only events decide then.
export type MotionPermission = 'granted' | 'denied' | 'prompt' | 'not-needed' | 'unsupported' | 'error';

type DMEStatic = { requestPermission?: () => Promise<string> };

export function motionSupported(): boolean {
  return typeof window !== 'undefined' && 'DeviceMotionEvent' in window;
}
export function motionNeedsPermission(): boolean {
  return motionSupported() && typeof (window.DeviceMotionEvent as unknown as DMEStatic).requestPermission === 'function';
}

/**
 * Call this synchronously inside a click handler, before any other await (iOS needs the user gesture).
 * It starts the request at once and returns its promise; it also attaches the listener.
 */
export function requestMotionPermission(): Promise<MotionPermission> {
  if (!motionSupported()) return Promise.resolve('unsupported');
  const DME = window.DeviceMotionEvent as unknown as DMEStatic;
  if (typeof DME.requestPermission !== 'function') {
    ensureMotionListener();
    return Promise.resolve('not-needed');
  }
  let p: Promise<string>;
  try {
    p = DME.requestPermission(); // the synchronous part: this is what must run inside the gesture
  } catch (e) {
    motionState.lastError = String(e);
    return Promise.resolve('error');
  }
  ensureMotionListener(); // harmless before the answer; events flow once granted
  return p.then(
    (r) => {
      motionState.permission = r === 'granted' ? 'granted' : r === 'denied' ? 'denied' : 'prompt';
      emit();
      return motionState.permission;
    },
    (e) => { motionState.lastError = String(e); motionState.permission = 'error'; emit(); return 'error' as const; },
  );
}

// ---------- live state ----------
export interface MotionState {
  permission: MotionPermission | null;
  listening: boolean;
  count: number;              // events seen since the page loaded
  hz: number | null;          // median 1000/Δ timeStamp over the last 3 s
  intervalRaw: number | null; // the last event.interval, as reported
  clock: 'event.timeStamp' | 'performance.now' | null;
  lastAt: number | null;      // performance.now() of the last event
  lastError: string | null;
}
export const motionState: MotionState = {
  permission: null, listening: false, count: 0, hz: null, intervalRaw: null, clock: null, lastAt: null, lastError: null,
};

const RING = 1200; // ~20 s at 60 Hz: enough for the 10 s debug list and the 3 s rate window
export const ring: ImuSample[] = [];
const sampleSubs = new Set<(s: ImuSample) => void>();
const stateSubs = new Set<() => void>();

export function onMotionSample(f: (s: ImuSample) => void): () => void {
  sampleSubs.add(f);
  return () => { sampleSubs.delete(f); };
}
function emit() { stateSubs.forEach((f) => f()); }

export function useMotion(): MotionState {
  const [, tick] = useState(0);
  useEffect(() => {
    const f = () => tick((n) => n + 1);
    stateSubs.add(f);
    const id = setInterval(f, 1000);
    return () => { stateSubs.delete(f); clearInterval(id); };
  }, []);
  return motionState;
}

// Clock choice: event.timeStamp is the IMU clock (SPEC §8.1) when it agrees with performance.now() (the clock the
// clock pairs use). If it is zero, epoch-sized or far off, the whole page uses performance.now() instead.
let clockChecks = 0;
function pickTime(ev: Event): number {
  const now = performance.now();
  if (motionState.clock === null) {
    const ts = ev.timeStamp;
    const ok = typeof ts === 'number' && ts > 0 && Math.abs(ts - now) < 1000;
    clockChecks++;
    if (!ok) { motionState.clock = 'performance.now'; }
    else if (clockChecks >= 3) { motionState.clock = 'event.timeStamp'; }
    return ok ? ts : now;
  }
  if (motionState.clock === 'performance.now') return now;
  const ts = ev.timeStamp;
  return ts > 0 && Math.abs(ts - now) < 5000 ? ts : now;
}

let lastT = -Infinity;
let lastStatusAt = 0;

function handle(ev: Event) {
  const e = ev as DeviceMotionEvent;
  const g = e.accelerationIncludingGravity;
  if (!g || g.x == null || g.y == null || g.z == null) return; // nothing usable (some desktops fire empty events)
  let t = pickTime(ev);
  if (t <= lastT) t = lastT + 0.001; // keep t strictly increasing
  lastT = t;
  const a = e.acceleration;
  const r = e.rotationRate;
  const s: ImuSample = {
    t, ax: g.x, ay: g.y, az: g.z,
    lax: a?.x ?? null, lay: a?.y ?? null, laz: a?.z ?? null,
    // SPEC §8.1: gz = alpha (about device z), gx = beta, gy = gamma
    gx: r?.beta ?? null, gy: r?.gamma ?? null, gz: r?.alpha ?? null,
    interval: typeof e.interval === 'number' ? e.interval : null,
  };
  motionState.count++;
  motionState.lastAt = performance.now();
  motionState.intervalRaw = s.interval;
  ring.push(s);
  if (ring.length > RING) ring.splice(0, ring.length - RING);
  sampleSubs.forEach((f) => { try { f(s); } catch (err) { console.error(err); } });
  const now = performance.now();
  if (now - lastStatusAt > 700) {
    lastStatusAt = now;
    motionState.hz = measureHz(3000);
    setStatus({ imuHz: motionState.hz != null ? Math.round(motionState.hz * 10) / 10 : null, imuIntervalRaw: s.interval });
    emit();
  }
}

/** Median 1000/Δt over the last windowMs of the ring. */
export function measureHz(windowMs: number): number | null {
  if (ring.length < 3) return null;
  const tEnd = ring[ring.length - 1].t;
  const d: number[] = [];
  for (let i = ring.length - 1; i > 0 && ring[i].t >= tEnd - windowMs; i--) {
    const dt = ring[i].t - ring[i - 1].t;
    if (dt > 0 && dt <= 1000) d.push(dt);
  }
  const m = median(d);
  return m ? 1000 / m : null;
}

/** Max |a| (including gravity) over the last windowMs: the sync-tap check. */
export function peakAbsA(windowMs: number, sinceT = -Infinity): number | null {
  if (!ring.length) return null;
  const tEnd = Math.max(performance.now(), ring[ring.length - 1].t);
  let peak: number | null = null;
  for (let i = ring.length - 1; i >= 0; i--) {
    const s = ring[i];
    if (s.t < tEnd - windowMs || s.t < sinceT) break;
    const m = Math.hypot(s.ax, s.ay, s.az);
    if (peak == null || m > peak) peak = m;
  }
  return peak;
}

export function ensureMotionListener() {
  if (motionState.listening || typeof window === 'undefined') return;
  window.addEventListener('devicemotion', handle);
  motionState.listening = true;
  emit();
}

/** Seconds since the last motion event, or null if none ever arrived. */
export function motionSilentS(): number | null {
  return motionState.lastAt == null ? null : (performance.now() - motionState.lastAt) / 1000;
}

// Android and desktop need no permission: listen from page load so /debug and the pill show the rate at once.
if (typeof window !== 'undefined' && motionSupported() && !motionNeedsPermission()) ensureMotionListener();
