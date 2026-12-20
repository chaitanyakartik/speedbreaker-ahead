// Browser wiring for crash detection (crash.ts is the pure part), like livesession.ts.
// enable(vehicle) subscribes to the page-wide motion listener; a CrashEvent starts a 30 s countdown with speech and
// vibration. imOk() cancels; expiry or sendNow() makes one best-effort POST /v1/alerts (stored server-side, nobody notified yet: the result is
// recorded, never thrown). If a drive is recording, crash_detected / crash_ok / crash_alerted go to its client log and a
// `crash` marker is added. All browser APIs sit behind CrashDeps so the state machine is testable in node.
import { authHeader } from './auth';
import { useEffect, useState } from 'preact/hooks';
import { onMotionSample } from './sensors';
import { getStatus } from './status';
import { gpsState } from './gps';
import { recorder } from './recorder';
import type { ImuSample, VehicleClass } from './recorder';
import { apiFetch } from './api';
import { CrashDetector, type CrashEvent } from './crash';

export const COUNTDOWN_S = 30;
export const CRASH_SPEECH = "Crash detected. Tap I'm OK if you are fine.";
export type CrashState = 'idle' | 'countdown' | 'cancelled' | 'alerted';

export interface AlertBody {
  kind: CrashEvent['kind']; t_epoch_ms: number; lat: number | null; lon: number | null;
  speed_kmh: number | null; peak_g: number; reasons: string[];
}
export interface AlertResult { ok: boolean; status: number | null; error: string | null; at_epoch_ms: number; body: AlertBody }

export interface CrashDeps {
  monoNow(): number;
  epochNow(): number;
  setTimeout(f: () => void, ms: number): unknown;
  clearTimeout(h: unknown): void;
  setInterval(f: () => void, ms: number): unknown;
  clearInterval(h: unknown): void;
  say(text: string): void;
  stopSpeech(): void;
  vibrate(pattern: number | number[]): void;
  post(body: AlertBody): Promise<{ ok: boolean; status: number }>;
  position(): { lat: number; lon: number } | null;
  speedKmh(): number | null;
  subscribeMotion(f: (s: ImuSample) => void): () => void;
  rec: { readonly active: boolean; log(type: string, extra?: Record<string, unknown>): void; addMarker(type: string, extra?: Record<string, unknown>): number };
}

const VIBRATE_START = [500, 200, 500, 200, 500];

export class CrashSession {
  state: CrashState = 'idle';
  enabled = false;
  vehicle: VehicleClass = 'two_wheeler';
  event: CrashEvent | null = null;
  eventEpochMs: number | null = null;
  deadlineMono: number | null = null;
  lastAlert: AlertResult | null = null;
  sending = false;
  private det: CrashDetector | null = null;
  private unsub: (() => void) | null = null;
  private timer: unknown = null;
  private ticker: unknown = null;
  private sent = false;
  private subs = new Set<() => void>();

  constructor(private d: CrashDeps) {}

  subscribe(f: () => void) { this.subs.add(f); return () => { this.subs.delete(f); }; }
  private emit() { this.subs.forEach((f) => { try { f(); } catch { /* a bad subscriber must not break the alert */ } }); }

  /** Start listening. Call inside a tap: the short utterance primes speech on iOS. */
  enable(vehicle: VehicleClass) {
    this.vehicle = vehicle;
    this.det = new CrashDetector({ vehicle });
    this.enabled = true;
    if (!this.unsub) this.unsub = this.d.subscribeMotion((s) => this.onSample(s));
    this.d.say('Crash detection on');
    this.emit();
  }

  disable() {
    this.enabled = false;
    this.unsub?.(); this.unsub = null;
    this.det = null;
    this.clearTimers();
    this.d.stopSpeech();
    this.d.vibrate(0);
    if (this.state === 'countdown') this.state = 'idle';
    this.emit();
  }

  /** Seconds left in the countdown (0 when not counting down). */
  remainingS(): number {
    if (this.state !== 'countdown' || this.deadlineMono == null) return 0;
    return Math.max(0, Math.ceil((this.deadlineMono - this.d.monoNow()) / 1000));
  }

  private onSample(s: ImuSample) {
    if (!this.det) return;
    const ev = this.det.push(s, { speedKmh: this.d.speedKmh() });
    if (ev) this.trigger(ev);
  }

  /** Start the countdown for an event. Ignored while a countdown is already running. */
  trigger(ev: CrashEvent) {
    if (this.state === 'countdown') return;
    this.event = ev;
    this.eventEpochMs = Math.round(this.d.epochNow() - (this.d.monoNow() - ev.t_mono_ms));
    this.state = 'countdown';
    this.sent = false;
    this.lastAlert = null;
    this.deadlineMono = this.d.monoNow() + COUNTDOWN_S * 1000;
    this.clearTimers();
    this.timer = this.d.setTimeout(() => { void this.send('expired'); }, COUNTDOWN_S * 1000);
    let n = 0;
    this.ticker = this.d.setInterval(() => {
      n++;
      if (n % 10 === 0 && this.remainingS() > 0) this.d.say(CRASH_SPEECH);
      if (n % 5 === 0) this.d.vibrate(300);
      this.emit();
    }, 1000);
    this.d.say(CRASH_SPEECH);
    this.d.vibrate(VIBRATE_START);
    if (this.d.rec.active) {
      this.d.rec.log('crash_detected', { ...ev });
      this.d.rec.addMarker('crash', { ...ev, state: 'detected' });
    }
    this.emit();
  }

  imOk() {
    if (this.state !== 'countdown') return;
    this.clearTimers();
    this.d.stopSpeech();
    this.d.vibrate(0);
    this.state = 'cancelled';
    if (this.d.rec.active) this.d.rec.log('crash_ok', { t_mono_ms: this.event?.t_mono_ms ?? null });
    this.emit();
  }

  sendNow(): Promise<void> { return this.send('manual'); }

  /** Back to idle after a cancelled or sent alert (the UI's "Dismiss"). */
  dismiss() {
    if (this.state === 'countdown') return;
    this.state = 'idle';
    this.event = null;
    this.emit();
  }

  private async send(why: 'expired' | 'manual') {
    if (this.state !== 'countdown' || this.sent) return;
    this.sent = true;
    this.clearTimers();
    this.d.stopSpeech();
    this.state = 'alerted';
    this.sending = true;
    const ev = this.event!;
    const pos = this.d.position();
    const body: AlertBody = {
      kind: ev.kind, t_epoch_ms: this.eventEpochMs ?? this.d.epochNow(), lat: pos?.lat ?? null, lon: pos?.lon ?? null,
      speed_kmh: this.d.speedKmh(), peak_g: ev.peak_g, reasons: ev.reasons,
    };
    this.emit();
    let res: AlertResult;
    try {
      const r = await this.d.post(body);
      res = { ok: r.ok, status: r.status, error: r.ok ? null : `HTTP ${r.status}`, at_epoch_ms: this.d.epochNow(), body };
    } catch (e) {
      res = { ok: false, status: null, error: e instanceof Error ? e.message : String(e), at_epoch_ms: this.d.epochNow(), body };
    }
    this.lastAlert = res;
    this.sending = false;
    if (this.d.rec.active) {
      this.d.rec.log('crash_alerted', { why, ok: res.ok, status: res.status, error: res.error, ...body });
      this.d.rec.addMarker('crash', { ...ev, state: 'alerted', why, alert_ok: res.ok, alert_status: res.status });
    }
    this.emit();
  }

  private clearTimers() {
    if (this.timer != null) { this.d.clearTimeout(this.timer); this.timer = null; }
    if (this.ticker != null) { this.d.clearInterval(this.ticker); this.ticker = null; }
  }
}

/** A made-up event for the demo button and tests: bypasses the detector and its refractory. */
export function fakeCrashEvent(kind: CrashEvent['kind'] = 'fall', tMono: number = nowMono()): CrashEvent {
  return {
    t_mono_ms: tMono, kind, peak_g: kind === 'fall' ? 2.6 : 5.2, freefall_ms: kind === 'fall' ? 400 : 0,
    tumble_dps: kind === 'fall' ? 300 : 420, orientation_change_deg: 80, speed_before_kmh: kind === 'fall' ? null : 30,
    speed_after_kmh: kind === 'fall' ? null : 0, confidence: 0.9, reasons: ['simulated'],
  };
}

function nowMono() { return typeof performance !== 'undefined' ? performance.now() : Date.now(); }

export const browserDeps: CrashDeps = {
  monoNow: nowMono,
  epochNow: () => Date.now(),
  setTimeout: (f, ms) => setTimeout(f, ms),
  clearTimeout: (h) => clearTimeout(h as ReturnType<typeof setTimeout>),
  setInterval: (f, ms) => setInterval(f, ms),
  clearInterval: (h) => clearInterval(h as ReturnType<typeof setInterval>),
  say(text) {
    try {
      const ss = typeof window !== 'undefined' ? window.speechSynthesis : undefined;
      if (!ss) return;
      ss.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.rate = 1.05;
      ss.speak(u);
    } catch { /* no speech */ }
  },
  stopSpeech() { try { if (typeof window !== 'undefined') window.speechSynthesis?.cancel(); } catch { /* none */ } },
  vibrate(p) { try { if (typeof navigator !== 'undefined') navigator.vibrate?.(p); } catch { /* iOS has none */ } },
  async post(body) {
    const r = await apiFetch('/v1/alerts', { method: 'POST', headers: { 'content-type': 'application/json', ...authHeader() }, body: JSON.stringify(body) });
    return { ok: r.ok, status: r.status };
  },
  position() { const l = gpsState.last; return l ? { lat: l.lat, lon: l.lon } : null; },
  speedKmh: () => getStatus().speedKmh,
  subscribeMotion: onMotionSample,
  rec: recorder,
};

export const crash = new CrashSession(browserDeps);

export function simulateCrash(kind: CrashEvent['kind'] = 'fall') { crash.trigger(fakeCrashEvent(kind)); }

export function useCrash(): CrashSession {
  const [, tick] = useState(0);
  useEffect(() => crash.subscribe(() => tick((n) => n + 1)), []);
  return crash;
}
