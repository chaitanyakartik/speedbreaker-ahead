// Geolocation (SPEC §8.1): watchPosition, high accuracy, maximumAge 0. Negative speed/heading -> null.
// performance.now() is recorded at receipt. One page-wide watch shared by /check, /record and the pill.
import { useEffect, useState } from 'preact/hooks';
import { setStatus } from './status';
import { haversineM, type GpsFix } from './recorder';

export interface GpsState {
  watching: boolean;
  error: { code: number; message: string } | null;
  last: GpsFix | null;
  fixes: number;
  speedSource: 'gps' | 'computed' | null; // where status.speedKmh came from
  startedAt: number | null;               // performance.now() when the watch started
}
export const gpsState: GpsState = { watching: false, error: null, last: null, fixes: 0, speedSource: null, startedAt: null };

const fixSubs = new Set<(f: GpsFix) => void>();
const stateSubs = new Set<() => void>();
let watchId: number | null = null;

export function gpsSupported(): boolean {
  return typeof navigator !== 'undefined' && 'geolocation' in navigator;
}

export function onGpsFix(f: (fix: GpsFix) => void): () => void {
  fixSubs.add(f);
  return () => { fixSubs.delete(f); };
}
function emit() { stateSubs.forEach((f) => f()); }

export function useGps(): GpsState {
  const [, tick] = useState(0);
  useEffect(() => {
    const f = () => tick((n) => n + 1);
    stateSubs.add(f);
    const id = setInterval(f, 1000);
    return () => { stateSubs.delete(f); clearInterval(id); };
  }, []);
  return gpsState;
}

/**
 * Speed for the F10 lock when coords.speed is null (iOS can report null): SPEC §8.3 "displacement over time
 * (3-fix median)". A step shorter than the fixes' accuracy counts as standing still, so GPS jitter on a parked
 * phone never reads as moving. `recent` is oldest first; the last 3 steps are used.
 */
export function computedSpeedMps(recent: GpsFix[]): number | null {
  const steps: number[] = [];
  for (let i = Math.max(1, recent.length - 3); i < recent.length; i++) {
    const a = recent[i - 1], b = recent[i];
    if ((a.acc_m ?? 99) > 30 || (b.acc_m ?? 99) > 30) continue;
    const dt = (b.t_epoch_ms - a.t_epoch_ms) / 1000;
    if (dt < 0.5 || dt > 10) continue;
    const d = haversineM(a.lat, a.lon, b.lat, b.lon);
    steps.push(d <= Math.max(a.acc_m ?? 0, b.acc_m ?? 0) ? 0 : d / dt);
  }
  if (!steps.length) return null;
  steps.sort((x, y) => x - y);
  const m = steps.length >> 1;
  return steps.length % 2 ? steps[m] : (steps[m - 1] + steps[m]) / 2;
}

const recentFixes: GpsFix[] = [];

/** Starts the watch synchronously (call it inside the Start click handler). Idempotent. */
export function startGps() {
  if (watchId != null || !gpsSupported()) return;
  gpsState.watching = true;
  gpsState.startedAt = performance.now();
  watchId = navigator.geolocation.watchPosition(
    (p) => {
      const c = p.coords;
      const sp = c.speed != null && Number.isFinite(c.speed) && c.speed >= 0 ? c.speed : null;
      const hd = c.heading != null && Number.isFinite(c.heading) && c.heading >= 0 ? c.heading : null;
      const fix: GpsFix = {
        t_epoch_ms: p.timestamp, t_recv_mono_ms: performance.now(), lat: c.latitude, lon: c.longitude,
        acc_m: Number.isFinite(c.accuracy) ? c.accuracy : null, speed_mps: sp, heading_deg: hd,
      };
      recentFixes.push(fix);
      if (recentFixes.length > 4) recentFixes.shift();
      gpsState.last = fix;
      gpsState.fixes++;
      gpsState.error = null;
      let speed = sp;
      gpsState.speedSource = sp != null ? 'gps' : null;
      if (speed == null) {
        speed = computedSpeedMps(recentFixes);
        if (speed != null) gpsState.speedSource = 'computed';
      }
      setStatus({
        gpsAccM: fix.acc_m != null ? Math.round(fix.acc_m) : null,
        speedKmh: speed != null ? Math.round(speed * 3.6 * 10) / 10 : null,
      });
      fixSubs.forEach((f) => { try { f(fix); } catch (e) { console.error(e); } });
      emit();
    },
    (err) => {
      gpsState.error = { code: err.code, message: err.message };
      if (err.code === 1) { // PERMISSION_DENIED: the watch is dead
        if (watchId != null) navigator.geolocation.clearWatch(watchId);
        watchId = null;
        gpsState.watching = false;
      }
      emit();
    },
    { enableHighAccuracy: true, maximumAge: 0, timeout: 30_000 },
  );
  emit();
}

export function stopGps() {
  if (watchId != null && gpsSupported()) navigator.geolocation.clearWatch(watchId);
  watchId = null;
  gpsState.watching = false;
  setStatus({ speedKmh: null });
  emit();
}

/** GPS no better than this is blurred (an "approximate" site permission or cell-tower position gives ~2000 m). */
export const GPS_COARSE_M = 100;
/** No new fix for this long while watching = GPS has stalled. */
export const GPS_STALE_S = 15;
/** How long after the watch starts before "no fix yet" counts as a problem (a cold start can take a while). */
export const GPS_FIRST_FIX_S = 20;
const SITE_FIX = 'In Chrome: tap the icon left of the address › Permissions › Location › Precise (or Reset permissions), then reload.';

/** The GPS problem a recording screen must show, or null. 2026-12-19: a whole survey recorded one 2000 m fix and
 * nothing else (the AWS site's Chrome location permission was approximate) and the screen never said so. */
export function gpsProblem(g: GpsState, nowMono: number): { kind: 'denied' | 'coarse' | 'stale' | 'none'; text: string } | null {
  if (g.error?.code === 1) return { kind: 'denied', text: `Location is off for this site. ${SITE_FIX}` };
  if (!g.watching || g.startedAt == null) return null;
  const since = (nowMono - g.startedAt) / 1000;
  if (!g.last) return since >= GPS_FIRST_FIX_S ? { kind: 'none', text: `No GPS after ${Math.round(since)} s. Check Location is on. ${SITE_FIX}` } : null;
  const age = (nowMono - g.last.t_recv_mono_ms) / 1000;
  if (g.last.acc_m != null && g.last.acc_m > GPS_COARSE_M) return { kind: 'coarse', text: `GPS is blurred (±${Math.round(g.last.acc_m)} m): this drive won't map. ${SITE_FIX}` };
  if (age >= GPS_STALE_S) return { kind: 'stale', text: `GPS stopped updating ${Math.round(age)} s ago. Check Location is on. ${SITE_FIX}` };
  return null;
}

export function gpsErrorText(e: GpsState['error']): string | null {
  if (!e) return null;
  if (e.code === 1) return 'Location access is off for this site. Allow location in Settings, then reload.';
  if (e.code === 2) return 'Position unavailable. Move to open sky.';
  if (e.code === 3) return 'Waiting for GPS';
  return e.message || 'GPS error';
}
