// Navigate: POST /v1/route (docs/CONTRACTS.md §15) and the pure helpers the /navigate page draws with.
// Road quality in every reply is SIMULATED (`quality_source`); on the laptop the routes themselves are too
// (`routes_source: "SIMULATED"`). Breakers come from the published pack (real drives).
import { authHeader, authUrl, handleAuthStatus } from './auth';
import { AuthRequiredError } from './drivesapi';

export interface LatLon { lat: number; lon: number }

export interface RouteBreaker { id: string; lat: number; lon: number; at_km: number; state: string | null; off_m: number }

export interface ScoredRoute {
  id: string;
  label: string;
  via: string | null;
  geometry: 'amazon-location' | 'recorded-drive' | 'SIMULATED' | string | null;
  drive_id?: string | null;
  distance_km: number;
  duration_min: number;
  breakers: { count: number; positions: RouteBreaker[] };
  quality_mean: number;
  poor_km: number;
  poor_stretches: [number, number][][];
  score: number;
  polyline: [number, number][];
  recommended: boolean;
}

export interface RoutePlan {
  from: LatLon;
  to: LatLon;
  quality_source: 'SIMULATED' | string;
  routes_source: 'amazon-location' | 'SIMULATED' | string;
  breakers_source: { pack_version: string | null; provenance: string | null; n_breakers_in_pack: number };
  scoring: { formula: string; w_breaker_min: number; w_poor_km_min: number; poor_below: number };
  routes: ScoredRoute[];
}

export class RouteError extends Error { constructor(public status: number, msg: string) { super(msg); this.name = 'RouteError'; } }

type Fetch = (url: string, init: RequestInit) => Promise<Response>;
const defaultFetch: Fetch = (u, i) => fetch(u, i);

/** Amazon Location plus scoring can take a few seconds on a cold Lambda: a longer timeout than the 6 s default. */
export const ROUTE_TIMEOUT_MS = 20000;

export async function planRoute(from: LatLon, to: LatLon, f: Fetch = defaultFetch, base?: string): Promise<RoutePlan> {
  const ac = new AbortController();
  const timer = setTimeout(() => ac.abort(), ROUTE_TIMEOUT_MS);
  let r: Response;
  try {
    r = await f(authUrl('route', base), {
      method: 'POST',
      headers: { ...authHeader(), 'content-type': 'application/json', 'ngrok-skip-browser-warning': '1' },
      body: JSON.stringify({ from, to }),
      signal: ac.signal,
    });
  } finally { clearTimeout(timer); }
  if (r.status === 401) { handleAuthStatus(401); throw new AuthRequiredError(); }
  let body: unknown = null;
  try { body = await r.json(); } catch { body = null; }
  if (!r.ok) {
    const e = (body as { error?: { message?: string } } | null)?.error;
    throw new RouteError(r.status, e?.message ?? `HTTP ${r.status}`);
  }
  const p = body as Partial<RoutePlan> | null;
  if (!p || !Array.isArray(p.routes)) throw new RouteError(r.status, 'the server answered without routes');
  return p as RoutePlan;
}

// ---------- presets (approximate centres of well-known areas; the HAL and Marathahalli points sit on the recorded drives) ----------
export interface Place { id: string; name: string; lat: number; lon: number }
export const PRESETS: Place[] = [
  { id: 'indiranagar', name: 'Indiranagar', lat: 12.9719, lon: 77.6412 },
  { id: 'koramangala', name: 'Koramangala', lat: 12.9352, lon: 77.6245 },
  { id: 'hal', name: 'HAL · Old Airport Rd', lat: 12.9582, lon: 77.6675 },
  { id: 'mgroad', name: 'MG Road', lat: 12.9755, lon: 77.6066 },
  { id: 'marathahalli', name: 'Marathahalli', lat: 12.9569, lon: 77.7011 },
];

// ---------- formatting ----------
export function fmtKm(km: number): string { return km < 100 ? km.toFixed(1) : km.toFixed(0); }
export function fmtMin(min: number): string {
  if (min < 60) return `${Math.max(1, Math.round(min))} min`;
  const h = Math.floor(min / 60), m = Math.round(min - h * 60);
  return m ? `${h} h ${m} min` : `${h} h`;
}
export function breakerWord(n: number): string { return n === 1 ? '1 speed breaker' : `${n} speed breakers`; }

/** "Route A · 12.3 km · 28 min · 3 speed breakers · road quality 7.8/10" (quality is SIMULATED; the card tags it). */
export function routeLine(r: ScoredRoute): string {
  return `${r.label} · ${fmtKm(r.distance_km)} km · ${fmtMin(r.duration_min)} · ${breakerWord(r.breakers.count)} · road quality ${r.quality_mean.toFixed(1)}/10`;
}

/** Quality in words for a 0-10 SIMULATED score. */
export function qualityWord(q: number): string {
  if (q >= 7.5) return 'Smooth';
  if (q >= 6) return 'Fair';
  if (q >= 4) return 'Patchy';
  return 'Poor';
}

/** Why the recommended route wins, in one line, against the fastest one. */
export function whyLine(routes: ScoredRoute[]): string | null {
  const best = routes.find((r) => r.recommended);
  if (!best || routes.length < 2) return null;
  const fastest = [...routes].sort((a, b) => a.duration_min - b.duration_min)[0];
  if (fastest.id === best.id) {
    const others = routes.filter((r) => r.id !== best.id);
    const fewer = others.every((o) => o.breakers.count >= best.breakers.count);
    return fewer ? `${best.label} is the fastest and has the fewest speed breakers.` : `${best.label} is the fastest overall.`;
  }
  const dt = Math.round(best.duration_min - fastest.duration_min);
  const db = fastest.breakers.count - best.breakers.count;
  const dq = best.quality_mean - fastest.quality_mean;
  const parts: string[] = [];
  if (db > 0) parts.push(`${db} fewer speed breaker${db === 1 ? '' : 's'}`);
  if (dq >= 0.3) parts.push('smoother road');
  if (best.poor_km + 0.05 < fastest.poor_km) parts.push(`${fmtKm(fastest.poor_km - best.poor_km)} km less poor road`);
  const gain = parts.length ? parts.join(', ') : 'a better overall score';
  return `${best.label}: ${gain} than ${fastest.label}${dt > 0 ? `, for ${dt} min more` : ''}.`;
}

// ---------- map data ----------
type LineFeature = { type: 'Feature'; properties: Record<string, unknown>; geometry: { type: 'LineString'; coordinates: [number, number][] } };
type PointFeature = { type: 'Feature'; properties: Record<string, unknown>; geometry: { type: 'Point'; coordinates: [number, number] } };
export interface FC<F> { type: 'FeatureCollection'; features: F[] }

/** Route lines, the selected one LAST so it draws on top. */
export function routesFC(routes: ScoredRoute[], selected: string | null): FC<LineFeature> {
  const sorted = [...routes].sort((a, b) => Number(a.id === selected) - Number(b.id === selected));
  return {
    type: 'FeatureCollection',
    features: sorted.filter((r) => r.polyline.length >= 2).map((r) => ({
      type: 'Feature', properties: { id: r.id, sel: r.id === selected ? 1 : 0, rec: r.recommended ? 1 : 0 },
      geometry: { type: 'LineString', coordinates: r.polyline },
    })),
  };
}

/** SIMULATED poor-road stretches of the selected route. */
export function poorFC(routes: ScoredRoute[], selected: string | null): FC<LineFeature> {
  const r = routes.find((x) => x.id === selected);
  return {
    type: 'FeatureCollection',
    features: (r?.poor_stretches ?? []).filter((s) => s.length >= 2).map((s) => ({
      type: 'Feature', properties: { id: r!.id }, geometry: { type: 'LineString', coordinates: s },
    })),
  };
}

/** Breakers of the routes that are not selected (small dots; the selected route's get full icons). */
export function otherBreakersFC(routes: ScoredRoute[], selected: string | null): FC<PointFeature> {
  const seen = new Set<string>();
  const sel = new Set((routes.find((r) => r.id === selected)?.breakers.positions ?? []).map((b) => b.id));
  const out: PointFeature[] = [];
  for (const r of routes) {
    if (r.id === selected) continue;
    for (const b of r.breakers.positions) {
      if (seen.has(b.id) || sel.has(b.id)) continue;
      seen.add(b.id);
      out.push({ type: 'Feature', properties: { id: b.id }, geometry: { type: 'Point', coordinates: [b.lon, b.lat] } });
    }
  }
  return { type: 'FeatureCollection', features: out };
}

/** Breakers on the selected route (drawn bold). */
export function selectedBreakersFC(routes: ScoredRoute[], selected: string | null): FC<PointFeature> {
  const r = routes.find((x) => x.id === selected);
  return {
    type: 'FeatureCollection',
    features: (r?.breakers.positions ?? []).map((b) => ({ type: 'Feature', properties: { id: b.id, at_km: b.at_km }, geometry: { type: 'Point', coordinates: [b.lon, b.lat] } })),
  };
}
