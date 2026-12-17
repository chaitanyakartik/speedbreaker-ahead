// Shared live status for the debug overlay (STACK-LOCAL §3.1) and the F10 safety lock (SPEC §3.1).
// Any module may set fields; pages subscribe. Owned by the integrator; agents only call set()/use().
import { useEffect, useState } from 'preact/hooks';

export interface Status {
  imuHz: number | null;          // measured from event.timeStamp deltas
  imuIntervalRaw: number | null; // event.interval exactly as the browser reports it
  gpsAccM: number | null;
  speedKmh: number | null;       // GPS speed; drives the >10 km/h control lock
  packVersion: string | null;
  packGeneratedAt: string | null;
  packHazards: number | null;
  clipsLoaded: number | null;
  clipsTotal: number | null;
  voiceMode: 'clips' | 'placeholder' | null;
  online: boolean;
  queuedChunks: number | null;
  recording: boolean;
  wakeLock: 'held' | 'lost' | 'unsupported' | null;
}

const state: Status = {
  imuHz: null, imuIntervalRaw: null, gpsAccM: null, speedKmh: null,
  packVersion: null, packGeneratedAt: null, packHazards: null,
  clipsLoaded: null, clipsTotal: null, voiceMode: null,
  online: typeof navigator !== 'undefined' ? navigator.onLine : true,
  queuedChunks: null, recording: false, wakeLock: null,
};
const subs = new Set<() => void>();

export function getStatus(): Status { return state; }
export function setStatus(patch: Partial<Status>) {
  Object.assign(state, patch);
  subs.forEach((f) => f());
}
export function useStatus(): Status {
  const [, tick] = useState(0);
  useEffect(() => {
    const f = () => tick((n) => n + 1);
    subs.add(f);
    return () => { subs.delete(f); };
  }, []);
  return state;
}
/** SPEC §3.1: above 10 km/h every control is disabled (driver uses no gesture at all). */
export function controlsLocked(s: Status = state): boolean {
  return s.speedKmh != null && s.speedKmh > 10;
}

if (typeof window !== 'undefined') {
  window.addEventListener('online', () => setStatus({ online: true }));
  window.addEventListener('offline', () => setStatus({ online: false }));
}
