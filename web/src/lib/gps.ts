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

/** Speed for the F10 lock when coords.speed is null (iOS can report null): displacement over time. */
export function computedSpeedMps(prev: GpsFix | null, cur: GpsFix): number | null {
  if (!prev) return null;
  if ((prev.acc_m ?? 99) > 30 || (cur.acc_m ?? 99) > 30) return null;
  const dt = (cur.t_epoch_ms - prev.t_epoch_ms) / 1000;
  if (dt < 0.5 || dt > 10) return null;
  return haversineM(prev.lat, prev.lon, cur.lat, cur.lon) / dt;
}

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
      const prev = gpsState.last;
      gpsState.last = fix;
      gpsState.fixes++;
      gpsState.error = null;
      let speed = sp;
      gpsState.speedSource = sp != null ? 'gps' : null;
      if (speed == null) {
        speed = computedSpeedMps(prev, fix);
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

export function gpsErrorText(e: GpsState['error']): string | null {
  if (!e) return null;
  if (e.code === 1) return 'Location access is off for this site. Allow location in Settings, then reload.';
  if (e.code === 2) return 'Position unavailable. Move to open sky.';
  if (e.code === 3) return 'Waiting for GPS';
  return e.message || 'GPS error';
}
