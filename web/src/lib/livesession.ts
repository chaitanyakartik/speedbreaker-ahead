// Browser wiring for the live feed and the flat-road calibration (live.ts is the pure part).
// Additive only: it subscribes to the page-wide motion listener and never touches what the recorder stores, except
// that it appends a `calibration` marker and `live_event` client-log lines to the current drive for later comparison
// with the offline detector.
import { useEffect, useState } from 'preact/hooks';
import { onMotionSample } from './sensors';
import { getStatus } from './status';
import { gpsState } from './gps';
import { recorder } from './recorder';
import type { ImuSample } from './recorder';
import { LiveDetector, computeCalibration, type Calibration, type LiveEvent } from './live';

const CAL_KEY = 'sba.calib.v1';
const MAX_EVENTS = 50;

function calKey(vehicle: string, mount: string) { return `${vehicle}|${mount}`; }
export function loadCalibration(vehicle: string, mount: string): Calibration | null {
  try { return (JSON.parse(localStorage.getItem(CAL_KEY) ?? '{}') as Record<string, Calibration>)[calKey(vehicle, mount)] ?? null; } catch { return null; }
}
function saveCalibration(c: Calibration) {
  try {
    const all = JSON.parse(localStorage.getItem(CAL_KEY) ?? '{}') as Record<string, Calibration>;
    all[calKey(c.vehicle, c.mount)] = c;
    localStorage.setItem(CAL_KEY, JSON.stringify(all));
  } catch { /* private mode */ }
}
export function clearCalibration(vehicle: string, mount: string) {
  try {
    const all = JSON.parse(localStorage.getItem(CAL_KEY) ?? '{}') as Record<string, Calibration>;
    delete all[calKey(vehicle, mount)];
    localStorage.setItem(CAL_KEY, JSON.stringify(all));
  } catch { /* none */ }
}

export interface CalRun { startedAt: number; durationS: number; samples: ImuSample[]; speeds: number[] }

const KIND_WORD: Record<string, string> = { breaker: 'Breaker', bump: 'Bump', 'pothole?': 'Pothole', rough: 'Rough patch' };
export function kindWord(k: string) { return KIND_WORD[k] ?? k; }

class LiveSession {
  vehicle = 'car';
  mount = 'rigid';
  running = false;
  det: LiveDetector | null = null;
  calib: Calibration | null = null;
  cal: CalRun | null = null;           // a calibration in progress
  lastCalResult: Calibration | null = null;
  events: LiveEvent[] = [];
  quiet: string | null = null;         // e.g. 'sync' while the sync-tap prompt is up
  speak = false;
  private unsub: (() => void) | null = null;
  private subs = new Set<() => void>();
  private emitAt = 0;

  subscribe(f: () => void) { this.subs.add(f); return () => { this.subs.delete(f); }; }
  private emit() { this.subs.forEach((f) => f()); }

  configure(vehicle: string, mount: string) {
    this.vehicle = vehicle; this.mount = mount;
    this.calib = loadCalibration(vehicle, mount);
    if (this.det) { this.det.vehicle = vehicle; this.det.setCalibration(this.calib); }
    this.emit();
  }

  /** Listen to motion (the caller makes sure motion permission was asked inside a gesture). */
  start(vehicle: string, mount: string) {
    this.vehicle = vehicle; this.mount = mount;
    this.calib = loadCalibration(vehicle, mount);
    this.det = new LiveDetector({ vehicle, calib: this.calib });
    this.events = [];
    this.running = true;
    if (!this.unsub) this.unsub = onMotionSample((s) => this.onSample(s));
    this.emit();
  }

  stop() {
    const ev = this.det?.flush();
    if (ev) this.addEvent(ev);
    this.running = false;
    this.cal = null;
    this.unsub?.(); this.unsub = null;
    this.emit();
  }

  /** Begin a flat-road calibration of durationS seconds. Works whether or not a drive is recording. */
  startCalibration(durationS: number) {
    this.cal = { startedAt: performance.now(), durationS, samples: [], speeds: [] };
    if (!this.unsub) this.unsub = onMotionSample((s) => this.onSample(s));
    this.lastCalResult = null;
    if (recorder.active) recorder.log('calibration_start', { duration_s: durationS });
    this.emit();
  }
  cancelCalibration() {
    if (recorder.active && this.cal) recorder.log('calibration_cancel', {});
    this.cal = null;
    if (!this.running) { this.unsub?.(); this.unsub = null; }
    this.emit();
  }

  calProgress(): number { return this.cal ? Math.min(1, (performance.now() - this.cal.startedAt) / (this.cal.durationS * 1000)) : 0; }

  /** Keep or throw away the last calibration result. */
  acceptCalibration(keep: boolean) {
    const c = this.lastCalResult;
    if (keep && c) {
      saveCalibration(c);
      this.calib = c;
      this.det?.setCalibration(c);
      if (recorder.active) recorder.addMarker('calibration', { ...c });
    }
    this.lastCalResult = null;
    this.emit();
  }

  setSpeak(on: boolean) {
    this.speak = on;
    if (on) this.say('Live feed on'); // inside the tap: unlocks speech on iOS
    this.emit();
  }

  private say(text: string) {
    try {
      const ss = window.speechSynthesis;
      if (!ss) return;
      ss.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.rate = 1.15;
      ss.speak(u);
    } catch { /* no speech */ }
  }

  private onSample(s: ImuSample) {
    const st = getStatus();
    if (this.cal) {
      this.cal.samples.push(s);
      if (st.speedKmh != null) this.cal.speeds.push(st.speedKmh);
      if (performance.now() - this.cal.startedAt >= this.cal.durationS * 1000) {
        const c = computeCalibration(this.cal.samples, this.cal.speeds, { vehicle: this.vehicle, mount: this.mount, now_epoch_ms: Date.now() });
        this.cal = null;
        this.lastCalResult = c;
        if (recorder.active) recorder.log('calibration_result', { quality: c.quality, sigma_mps2: c.sigma_mps2, threshold_mps2: c.threshold_mps2 });
        if (this.speak) this.say(`Calibration ${c.quality}`);
        if (!this.running) { this.unsub?.(); this.unsub = null; }
        this.emit();
        return;
      }
    }
    if (!this.det || !this.running) { this.throttledEmit(); return; }
    const last = gpsState.last;
    const fresh = last && performance.now() - last.t_recv_mono_ms < 5000;
    const ev = this.det.push(s, {
      speedKmh: st.speedKmh, lat: fresh ? last!.lat : null, lon: fresh ? last!.lon : null,
      quiet: this.cal ? 'calibrating' : this.quiet,
    });
    if (ev) this.addEvent(ev);
    this.throttledEmit();
  }

  private addEvent(ev: LiveEvent) {
    this.events.unshift(ev);
    if (this.events.length > MAX_EVENTS) this.events.length = MAX_EVENTS;
    if (recorder.active) recorder.log('live_event', { ...ev });
    const quiet = ev.tags.some((t) => t.startsWith('quiet:'));
    if (!quiet) {
      try { navigator.vibrate?.(ev.grade >= 3 ? [60, 40, 60] : 40); } catch { /* iOS none */ }
      // Speech only for notable events (breakers; owner 12-18); the rest stay silent marks + a buzz.
      if (this.speak && ev.notable) this.say(`${kindWord(ev.kind)}, grade ${ev.grade}`);
    }
    this.emit();
  }

  private throttledEmit() {
    const now = performance.now();
    if (now - this.emitAt > 250) { this.emitAt = now; this.emit(); }
  }
}

export const live = new LiveSession();

export function useLive(): LiveSession {
  const [, tick] = useState(0);
  useEffect(() => live.subscribe(() => tick((n) => n + 1)), []);
  return live;
}
