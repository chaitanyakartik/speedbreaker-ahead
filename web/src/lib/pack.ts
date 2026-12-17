// The hazard pack (CONTRACTS §5, SPEC §14.7 Tier 1 shape): fetched at Start and on `online`, the last good one kept
// in localStorage with its version, so a reload with no network still has it. Never overwritten by a bad response.
import { getConfig, getJSON } from './api';
import { setStatus } from './status';

export interface PackHazard {
  id: string;
  t: string;            // "breaker" | "bump_unknown" | "bump"
  lat: number;
  lon: number;
  hd: number;           // heading of travel the hazard applies to (deg)
  sev: number | null;   // grade 1..3, null = no grade
  v: number | null;     // advised km/h; null = no number may be spoken
  s: number;            // §10.8 count score at tl
  tl: number;           // epoch ms of the last pass
  H: number;            // half-life, days
  ec: boolean;          // ever confirmed
  n?: number;           // passes / hits
  st?: string;          // state at build time (display only; the phone recomputes)
}

export interface Pack {
  schema: 'sba.pack/1';
  version: string;
  params_version?: string;
  generated_at: string;
  provenance?: 'real' | 'open-data' | 'SIMULATED' | string;
  thresholds: { speak: number; chime: number };
  hazards: PackHazard[];
  coverage?: unknown[];
}

export const PACK_PATH = '/packs/blr/latest.json';
const LS_KEY = 'sba.pack.blr.v1';

/** A hazard the warner can use. */
export function validHazard(h: PackHazard | null | undefined): h is PackHazard {
  return !!h && typeof h.id === 'string' && Number.isFinite(h.lat) && Number.isFinite(h.lon) && Number.isFinite(h.hd)
    && Number.isFinite(h.s) && Number.isFinite(h.tl);
}

/** Envelope check, so the SPA's index.html or the ngrok warning page never becomes "the pack". */
export function validPack(x: unknown): x is Pack {
  const p = x as Pack;
  return !!p && typeof p === 'object' && p.schema === 'sba.pack/1' && typeof p.version === 'string' && Array.isArray(p.hazards);
}

/** Drop individual malformed hazards (one bad row must not reject the whole pack). */
export function cleanPack(p: Pack): Pack {
  const hazards = p.hazards.filter(validHazard);
  const thresholds = p.thresholds && Number.isFinite(p.thresholds.speak) && Number.isFinite(p.thresholds.chime)
    ? p.thresholds : { speak: 1.5, chime: 0.5 };
  return hazards.length === p.hazards.length && thresholds === p.thresholds ? p : { ...p, hazards, thresholds };
}

export function isSimulated(p: Pick<Pack, 'provenance'> | null | undefined): boolean {
  return !!p && String(p.provenance ?? '').toUpperCase() === 'SIMULATED';
}

/** Age of the pack in ms at `now` (from generated_at). Null if unparseable. */
export function packAgeMs(p: Pick<Pack, 'generated_at'>, now: number = Date.now()): number | null {
  const t = Date.parse(p.generated_at);
  return Number.isFinite(t) ? Math.max(0, now - t) : null;
}

export function fmtAge(ms: number | null): string {
  if (ms == null) return 'age unknown';
  const m = ms / 60000;
  if (m < 60) return `${Math.round(m)} min old`;
  if (m < 48 * 60) return `${Math.round(m / 60)} h old`;
  return `${Math.round(m / 1440)} d old`;
}

export function cachedPack(): Pack | null {
  try {
    const raw = localStorage.getItem(LS_KEY);
    if (!raw) return null;
    const p = JSON.parse(raw);
    return validPack(p) ? cleanPack(p) : null;
  } catch { return null; }
}

function savePack(p: Pack) {
  try { localStorage.setItem(LS_KEY, JSON.stringify(p)); } catch { /* quota / private mode: memory only */ }
}

export function publishStatus(p: Pack | null) {
  setStatus({
    packVersion: p?.version ?? null,
    packGeneratedAt: p?.generated_at ?? null,
    packHazards: p ? p.hazards.length : null,
  });
}

export interface LoadedPack { pack: Pack; source: 'network' | 'cache'; error: string | null }

/** Network first, then the last good cached pack. Null if neither exists. */
export async function loadPack(): Promise<LoadedPack | null> {
  let error: string | null = null;
  try {
    const cfg = await getConfig();
    const raw = await getJSON<unknown>(cfg?.pack_url || PACK_PATH);
    if (validPack(raw)) {
      const p = cleanPack(raw);
      savePack(p);
      publishStatus(p);
      return { pack: p, source: 'network', error: null };
    }
    error = 'server pack failed the shape check';
  } catch (e) {
    error = (e as Error).message;
  }
  const c = cachedPack();
  publishStatus(c);
  return c ? { pack: c, source: 'cache', error } : null;
}
