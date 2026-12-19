import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CRASH_PARAMS, CrashDetector, G, type CrashEvent } from './crash';
import { COUNTDOWN_S, CRASH_SPEECH, CrashSession, fakeCrashEvent, type CrashDeps } from './crashsession';
import type { ImuSample, VehicleClass } from './recorder';

// ---------------------------------------------------------------- deterministic synthetic data (60 Hz)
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
type V3 = [number, number, number];
const unit = (v: V3): V3 => { const n = Math.hypot(...v); return [v[0] / n, v[1] / n, v[2] / n]; };
const MOUNT = unit([0, 6, 7.6]);          // gravity direction in a mounted / pocketed phone
const FWD = unit([0, 7.6, -6]);           // perpendicular to MOUNT: the direction of travel
const HAND = unit([0, 8, 6]);             // phone held in the hand, fairly upright
const FLAT: V3 = [0, 0, 1];               // lying on a bed / table / road
const DT = 1000 / 60;

class Stream {
  t = 10_000;
  out: { s: ImuSample; speed: number | null }[] = [];
  constructor(public rng: () => number, public gyroOn = true) {}
  /** accel in g (vector), gyro norm-ish in deg/s spread over the three axes, speed km/h */
  push(a: V3, gyroDps: number, speed: number | null, noiseG = 0, gyroNoise = 0) {
    const r = this.rng;
    const ax = (a[0] + noiseG * gaussian(r)) * G, ay = (a[1] + noiseG * gaussian(r)) * G, az = (a[2] + noiseG * gaussian(r)) * G;
    const gv = unit([0.3 + r(), 0.3 + r(), 0.3 + r()]);
    const gm = gyroDps + gyroNoise * gaussian(r);
    const s: ImuSample = {
      t: this.t, ax, ay, az, lax: null, lay: null, laz: null,
      gx: this.gyroOn ? gv[0] * gm : null, gy: this.gyroOn ? gv[1] * gm : null, gz: this.gyroOn ? gv[2] * gm : null,
      interval: 16,
    };
    this.out.push({ s, speed });
    this.t += DT;
  }
  pushRaw(ax: number, ay: number, az: number, gyroDps: number, speed: number | null) {
    const gv = unit([1, 1, 1]);
    this.out.push({ s: { t: this.t, ax, ay, az, lax: null, lay: null, laz: null, gx: gv[0] * gyroDps, gy: gv[1] * gyroDps, gz: gv[2] * gyroDps, interval: 16 }, speed });
    this.t += DT;
  }
  hold(dir: V3, ms: number, speed: number | null, noiseG: number, gyroNoise: number) {
    for (let k = 0; k < ms / DT; k++) this.push(dir, 0, speed, noiseG, gyroNoise);
  }
}
const scale = (v: V3, k: number): V3 => [v[0] * k, v[1] * k, v[2] * k];
const add = (a: V3, b: V3): V3 => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const slerpDir = (a: V3, b: V3, f: number) => unit(add(scale(a, 1 - f), scale(b, f)));

function run(vehicle: VehicleClass, st: Stream): CrashEvent[] {
  const det = new CrashDetector({ vehicle });
  const evs: CrashEvent[] = [];
  for (const { s, speed } of st.out) { const e = det.push(s, { speedKmh: speed }); if (e) evs.push(e); }
  return evs;
}

/** Throw the phone from the hand onto a bed: wind-up, ~0.45 s in the air spinning, soft landing, a few bounces, rest flat. */
function bedThrow(st: Stream, speed: number | null) {
  st.hold(HAND, 5000, speed, 0.03, 4);
  for (let k = 0; k < 15; k++) st.push(scale(add(HAND, scale(HAND, 1.2)), 1), 150 + 10 * k, speed, 0.05, 10); // wind-up ~2.2 g
  for (let k = 0; k < 27; k++) st.push([0, 0, 0], 350, speed, 0.04, 20);                                       // airborne
  for (const gl of [2.6, 2.1, 1.5]) st.push(scale(FLAT, gl), 120, speed, 0.05, 10);                            // soft landing
  for (let k = 0; k < 24; k++) st.push(scale(FLAT, 1 + 0.45 * Math.exp(-k / 6) * Math.sin(k * 0.9)), 60 * Math.exp(-k / 6), speed, 0.02, 3);
  st.hold(FLAT, 8000, speed, 0.008, 0.8);
}

/** Riding with the phone in a pocket / on a mount: speed wanders, vibration noise. */
function ride(st: Stream, ms: number, speedAt: (t: number) => number, noiseG = 0.1, gyroNoise = 8) {
  const t0 = st.t;
  for (let k = 0; k < ms / DT; k++) st.push(MOUNT, 0, speedAt(st.t - t0), noiseG, gyroNoise);
}

describe('CrashDetector: fires', () => {
  it('bed throw (speed unknown) -> fall', () => {
    const st = new Stream(mulberry32(1));
    bedThrow(st, null);
    const evs = run('two_wheeler', st);
    expect(evs).toHaveLength(1);
    expect(evs[0].kind).toBe('fall');
    expect(evs[0].freefall_ms).toBeGreaterThanOrEqual(CRASH_PARAMS.freefall_min_ms);
    expect(evs[0].peak_g).toBeGreaterThanOrEqual(2);
    expect(evs[0].reasons).toContain('settled');
    expect(evs[0].orientation_change_deg!).toBeGreaterThan(45);
  });

  it('bed throw on a phone with no gyro, speed 0 -> fall', () => {
    const st = new Stream(mulberry32(2), false);
    bedThrow(st, 0);
    const evs = run('car', st);
    expect(evs).toHaveLength(1);
    expect(evs[0].kind).toBe('fall');
    expect(evs[0].tumble_dps).toBeNull();
  });

  it('bike crash: 5 g + 400 deg/s tumble + 30 -> 0 km/h -> impact', () => {
    const r = mulberry32(3);
    const st = new Stream(r);
    ride(st, 30_000, () => 30);
    for (const gl of [3.2, 5.2, 4.6, 2.8]) st.push(scale(slerpDir(MOUNT, FWD, 0.6), gl), 200, 30, 0.1, 20);
    for (let k = 0; k < 60; k++) st.push(scale(unit([r() - 0.5, r() - 0.5, r() - 0.5]), 1 + 1.5 * r()), 400, 30 - (k / 60) * 10, 0.1, 30);
    // lies on the road on its side; GPS speed updates at 1 Hz and falls to 0
    const t1 = st.t;
    for (let k = 0; k < 10_000 / DT; k++) {
      const sec = Math.floor((st.t - t1) / 1000);
      st.push([1, 0, 0], 0, Math.max(0, 20 - sec * 8), 0.01, 1);
    }
    const evs = run('two_wheeler', st);
    expect(evs).toHaveLength(1);
    expect(evs[0].kind).toBe('impact');
    expect(evs[0].peak_g).toBeGreaterThanOrEqual(5);
    expect(evs[0].tumble_dps!).toBeGreaterThan(250);
    expect(evs[0].reasons).toContain('tumble');
    expect(evs[0].speed_before_kmh).toBe(30);
  });

  it('car on a phone clipping at 3.9 g: plateau + tumble -> impact', () => {
    const r = mulberry32(4);
    const st = new Stream(r);
    ride(st, 20_000, () => 40, 0.05, 4);
    const CLIP = 3.9 * G;
    for (let k = 0; k < 4; k++) st.pushRaw(0.4 * G * gaussian(r), 0.4 * G * gaussian(r), CLIP, 200, 40);
    for (let k = 0; k < 48; k++) st.push(scale(unit([r() - 0.5, r() - 0.5, r() - 0.5]), 1 + r()), 400, 40, 0.1, 30);
    st.hold(MOUNT, 8000, 38, 0.05, 4); // still rolling: no speed drop, no orientation change
    const evs = run('car', st);
    expect(evs).toHaveLength(1);
    expect(evs[0].kind).toBe('impact');
    expect(evs[0].peak_g).toBeLessThan(5);
    expect(evs[0].reasons).toContain('clipped');
    expect(evs[0].reasons).toContain('tumble');
  });

  it('a measured 8 g hit then the vehicle stopping is still an impact (speed drop confirms a hard hit)', () => {
    const st = new Stream(mulberry32(12));
    ride(st, 10_000, () => 40);
    for (const gl of [3, 8, 5, 2]) st.push(scale(MOUNT, gl), 60, 40, 0.05, 10);
    ride(st, 2000, (t) => Math.max(0, 40 - t / 50));
    st.hold(MOUNT, 10_000, 0, 0.02, 1);
    const e = run('car', st);
    expect(e.map((x) => x.kind)).toEqual(['impact']);
    expect(e[0].reasons).toContain('speed_drop');
  });

  it('60 s refractory: a second throw 20 s later is not reported', () => {
    const st = new Stream(mulberry32(5));
    bedThrow(st, null);
    st.hold(HAND, 5000, null, 0.03, 4);
    bedThrow(st, null);
    expect(run('car', st)).toHaveLength(1);
  });
});

describe('CrashDetector: stays quiet', () => {
  it('20 min of two-wheeler riding with 30 smooth +/-1.5 g speed breakers and an airborne hop', () => {
    const r = mulberry32(6);
    const st = new Stream(r);
    const speedAt = (t: number) => 25 + 12 * Math.sin(t / 47_000) + 3 * Math.sin(t / 7_000);
    let hops = 0;
    for (let i = 0; i < 30; i++) {
      ride(st, 38_000, speedAt);
      // a smooth hump: vertical +/-1.5 g over one 0.6 s period, the bike pitches ~40 deg/s
      const T = 600;
      for (let k = 0; k < T / DT; k++) {
        const ph = (2 * Math.PI * k * DT) / T;
        st.push(scale(MOUNT, 1 + 1.5 * Math.sin(ph)), 40 * Math.abs(Math.sin(ph)), 20, 0.1, 8);
      }
      if (i % 10 === 5) {
        // taken too fast: ~150 ms airborne, 2.5 g landing, rides on level
        for (let k = 0; k < 9; k++) st.push([0, 0, 0], 60, 30, 0.04, 10);
        for (const gl of [2.5, 1.8, 1.2]) st.push(scale(MOUNT, gl), 80, 30, 0.05, 10);
        hops++;
      }
    }
    ride(st, 1200_000 - (st.t - 10_000), speedAt);
    expect(hops).toBe(3);
    expect(st.t - 10_000).toBeGreaterThanOrEqual(1200_000);
    expect(run('two_wheeler', st)).toEqual([]);
  });

  it('an airborne hop on a glass-smooth road at 30 km/h (free-fall + 2.5 g + still) needs the orientation change', () => {
    const st = new Stream(mulberry32(13));
    ride(st, 10_000, () => 30, 0.01, 1);
    for (let k = 0; k < 12; k++) st.push([0, 0, 0], 20, 30, 0.02, 3);
    for (const gl of [2.5, 1.8, 1.2]) st.push(scale(MOUNT, gl), 40, 30, 0.03, 5);
    ride(st, 10_000, () => 30, 0.01, 1);
    expect(run('two_wheeler', st)).toEqual([]);
    // the same signal with no speed known is a fall (the phone dropped and lay still): the moving gate is what saves it
    const st2 = new Stream(mulberry32(13));
    ride(st2, 10_000, () => 30, 0.01, 1);
    st2.out = st2.out.map((o) => ({ ...o, speed: null }));
    for (let k = 0; k < 12; k++) st2.push([0, 0, 0], 20, null, 0.02, 3);
    for (const gl of [2.5, 1.8, 1.2]) st2.push(scale(MOUNT, gl), 40, null, 0.03, 5);
    st2.hold(MOUNT, 10_000, null, 0.01, 1);
    expect(run('two_wheeler', st2).map((e) => e.kind)).toEqual(['fall']);
  });

  it('a hard brake (car, 50 -> 0 km/h at 0.9 g)', () => {
    const st = new Stream(mulberry32(7));
    ride(st, 10_000, () => 50, 0.05, 3);
    for (let k = 0; k < 3500 / DT; k++) st.push(add(MOUNT, scale(FWD, -0.9)), 15, 50 - (k * DT / 3500) * 50, 0.08, 5);
    st.hold(MOUNT, 10_000, 0, 0.02, 1);
    expect(run('car', st)).toEqual([]);
    expect(run('two_wheeler', st)).toEqual([]);
  });

  it('picking the phone up off a table and putting it down (a few times, with a clack)', () => {
    const st = new Stream(mulberry32(8));
    for (let rep = 0; rep < 5; rep++) {
      st.hold(FLAT, 4000, 0, 0.008, 0.8);
      for (let k = 0; k < 30; k++) st.push(scale(slerpDir(FLAT, HAND, k / 30), 1.3), 150, 0, 0.05, 20);
      st.hold(HAND, 3000, 0, 0.03, 5);
      for (let k = 0; k < 24; k++) st.push(scale(slerpDir(HAND, FLAT, k / 24), 0.75), 120, 0, 0.05, 20);
      for (const gl of [2.4, 1.6, 1.1]) st.push(scale(FLAT, gl), 20, 0, 0.02, 3);
    }
    st.hold(FLAT, 8000, 0, 0.008, 0.8);
    for (const v of ['car', 'two_wheeler'] as VehicleClass[]) expect(run(v, st)).toEqual([]);
  });

  it('a 3 g pothole spike with no tumble, orientation change or speed drop', () => {
    const st = new Stream(mulberry32(9));
    ride(st, 10_000, () => 30);
    for (const gl of [1.8, 3.0, 2.4, 0.6]) st.push(scale(MOUNT, gl), 120, 30, 0.05, 10);
    ride(st, 10_000, () => 30);
    for (const v of ['car', 'auto', 'two_wheeler', 'bus'] as VehicleClass[]) expect(run(v, st)).toEqual([]);
  });

  it('a pothole on a phone clipping at 2 g (plateau, but nothing confirms a crash)', () => {
    const st = new Stream(mulberry32(10));
    ride(st, 10_000, () => 30, 0.05, 4);
    for (let k = 0; k < 4; k++) st.pushRaw(0, 2 * G, 2 * G, 60, 30);
    ride(st, 10_000, () => 30, 0.05, 4);
    expect(run('car', st)).toEqual([]);
  });

  it('a breaker clipping a 2 g phone, then an ordinary stop (30 -> 0 km/h in 3 s), is not a crash', () => {
    const st = new Stream(mulberry32(10));
    ride(st, 10_000, () => 30, 0.05, 4);
    for (let k = 0; k < 4; k++) st.pushRaw(0, 2 * G, 2 * G, 60, 30);
    ride(st, 3000, (t) => Math.max(0, 30 - t / 100), 0.05, 4);
    st.hold(MOUNT, 10_000, 0, 0.02, 1);
    expect(run('car', st)).toEqual([]);
  });

  it('a 4.2 g breaker spike on a two-wheeler, then an ordinary stop, is not a crash', () => {
    const st = new Stream(mulberry32(11));
    ride(st, 10_000, () => 30);
    for (const gl of [1.8, 4.2, 2.4, 0.6]) st.push(scale(MOUNT, gl), 120, 30, 0.05, 10);
    ride(st, 3000, (t) => Math.max(0, 30 - t / 100));
    st.hold(MOUNT, 10_000, 0, 0.02, 1);
    expect(run('two_wheeler', st)).toEqual([]);
  });

  it('a phone resting flat whose quantized z repeats exactly at 1 g is not a clipped plateau', () => {
    const st = new Stream(mulberry32(11));
    for (let k = 0; k < 3000; k++) st.pushRaw(0, 0, G, 0, 0);
    expect(run('car', st)).toEqual([]);
  });
});

// ---------------------------------------------------------------- the countdown / alert state machine
function makeDeps(over: Partial<CrashDeps> = {}) {
  const calls = { say: [] as string[], vibrate: [] as (number | number[])[], posts: [] as unknown[], logs: [] as string[], markers: [] as Record<string, unknown>[] };
  let motion: ((s: ImuSample) => void) | null = null;
  const deps: CrashDeps = {
    monoNow: () => Date.now(),
    epochNow: () => Date.now(),
    setTimeout: (f, ms) => setTimeout(f, ms),
    clearTimeout: (h) => clearTimeout(h as ReturnType<typeof setTimeout>),
    setInterval: (f, ms) => setInterval(f, ms),
    clearInterval: (h) => clearInterval(h as ReturnType<typeof setInterval>),
    say: (t) => { calls.say.push(t); },
    stopSpeech: () => {},
    vibrate: (p) => { calls.vibrate.push(p); },
    post: async (b) => { calls.posts.push(b); return { ok: false, status: 404 }; },
    position: () => ({ lat: 12.97, lon: 77.59 }),
    speedKmh: () => 0,
    subscribeMotion: (f) => { motion = f; return () => { motion = null; }; },
    rec: { active: true, log: (t) => { calls.logs.push(t); }, addMarker: (t, e) => { calls.markers.push({ type: t, ...e }); return 0; } },
    ...over,
  };
  return { deps, calls, feed: (s: ImuSample) => motion?.(s), subscribed: () => motion != null };
}

describe('CrashSession', () => {
  beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(1_700_000_000_000); });
  afterEach(() => { vi.useRealTimers(); });

  it('countdown expires -> one POST (404 recorded, not thrown) -> alerted', async () => {
    const { deps, calls } = makeDeps();
    const s = new CrashSession(deps);
    s.trigger(fakeCrashEvent('fall', Date.now()));
    expect(s.state).toBe('countdown');
    expect(s.remainingS()).toBe(COUNTDOWN_S);
    expect(calls.say).toContain(CRASH_SPEECH);
    expect(calls.logs).toContain('crash_detected');
    await vi.advanceTimersByTimeAsync(10_000);
    expect(s.remainingS()).toBe(20);
    await vi.advanceTimersByTimeAsync(20_500);
    expect(s.state).toBe('alerted');
    expect(calls.posts).toHaveLength(1);
    expect(calls.posts[0]).toMatchObject({ kind: 'fall', lat: 12.97, lon: 77.59, speed_kmh: 0, peak_g: 2.6, reasons: ['simulated'], t_epoch_ms: 1_700_000_000_000 });
    expect(s.lastAlert).toMatchObject({ ok: false, status: 404, error: 'HTTP 404' });
    expect(calls.logs).toContain('crash_alerted');
    expect(calls.markers.map((m) => m.type)).toEqual(['crash', 'crash']);
  });

  it("I'm OK cancels: no POST ever", async () => {
    const { deps, calls } = makeDeps();
    const s = new CrashSession(deps);
    s.trigger(fakeCrashEvent());
    await vi.advanceTimersByTimeAsync(5000);
    s.imOk();
    expect(s.state).toBe('cancelled');
    expect(calls.logs).toContain('crash_ok');
    await vi.advanceTimersByTimeAsync(60_000);
    expect(calls.posts).toHaveLength(0);
    s.dismiss();
    expect(s.state).toBe('idle');
  });

  it('sendNow sends once even if the expiry would also fire; network errors are recorded', async () => {
    const { deps, calls } = makeDeps({ post: async (b) => { calls.posts.push(b); throw new Error('offline'); } });
    const s = new CrashSession(deps);
    s.trigger(fakeCrashEvent('impact'));
    const p = s.sendNow();
    void s.sendNow();
    await p;
    await vi.advanceTimersByTimeAsync(40_000);
    expect(calls.posts).toHaveLength(1);
    expect(s.state).toBe('alerted');
    expect(s.lastAlert).toMatchObject({ ok: false, status: null, error: 'offline' });
  });

  it('ignores a second event during the countdown; no recorder writes when not recording', async () => {
    const { deps, calls } = makeDeps({ rec: { active: false, log: () => { throw new Error('no'); }, addMarker: () => { throw new Error('no'); } } });
    const s = new CrashSession(deps);
    s.trigger(fakeCrashEvent('fall', Date.now()));
    s.trigger(fakeCrashEvent('impact', Date.now()));
    expect(s.event!.kind).toBe('fall');
    await vi.advanceTimersByTimeAsync(31_000);
    expect(calls.posts).toHaveLength(1);
  });

  it('enable subscribes and a real bed throw through the detector starts the countdown; disable stops it', async () => {
    const { deps, feed, subscribed } = makeDeps({ speedKmh: () => null });
    const s = new CrashSession(deps);
    s.enable('two_wheeler');
    expect(subscribed()).toBe(true);
    const st = new Stream(mulberry32(12));
    bedThrow(st, null);
    for (const { s: smp } of st.out) feed(smp);
    expect(s.state).toBe('countdown');
    s.disable();
    expect(subscribed()).toBe(false);
    expect(s.state).toBe('idle');
    await vi.advanceTimersByTimeAsync(40_000);
    expect(s.lastAlert).toBeNull();
  });
});
