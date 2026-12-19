// One mapping from every source's hazard names to the theme's HazardKind, and from server/live data to LiveMap marks.
// Used by /live, /record and /drives/:id so a live "pothole?", a detector "bump_unknown" and a passenger "pothole" tap
// are drawn the same way everywhere.
import type { HazardKind } from '../theme/themes';
import type { MapMark } from '../components/LiveMap';
import type { DriveDetail, TrackPoint } from './drivesapi';
import { LIVE_BREAKER_MAX_HF, LIVE_PARAMS } from './live';

/** Live detector kinds (live.ts LiveKind) and offline detector classes (detections.json `class`). */
export function hazardKindOf(k: string | null | undefined): HazardKind | null {
  switch (k) {
    case 'breaker': return 'breaker';
    case 'pothole': case 'pothole?': return 'pothole';
    case 'bump': case 'bump_unknown': return 'bump';
    case 'rough': case 'rough_stretch': case 'rumble': return 'rough';
    default: return null;
  }
}

/** Passenger label types that are a spot on the map (road_* stretches are not drawn as marks). */
export function labelKindOf(t: string | null | undefined): HazardKind | null {
  return t === 'breaker' ? 'breaker' : t === 'pothole' ? 'pothole' : null;
}

/** 1..3 from a number or a numeric string; anything else none. */
export function gradeOf(g: unknown): 1 | 2 | 3 | undefined {
  const n = typeof g === 'string' ? Number(g) : g;
  return n === 1 || n === 2 || n === 3 ? n : undefined;
}

const ok = (v: number | null | undefined): v is number => v != null && Number.isFinite(v);

/** The breaker rule the live detector speaks on (hit_len >= 1 m and hf_frac < 0.25; IN-SAMPLE, live.ts), applied to
 * an offline detection. Without the two features (a server from before 2026-12-19) the detector's own class decides. */
export function offlineBreaker(x: DriveDetail['detections'][number]): boolean {
  if (ok(x.hit_len_m) && ok(x.hf_frac)) return breakerRule(x.hit_len_m, x.hf_frac);
  return x.class === 'breaker';
}
const breakerRule = (len: number, hf: number | null | undefined) => len >= LIVE_PARAMS.breaker_min_len_m && (!ok(hf) || hf < LIVE_BREAKER_MAX_HF);

/** A live event worth showing: it popped/spoke (`notable`). Drives recorded before the phone set `notable` (null) get
 * today's rule on the event's own hit_len / hf_frac, the rule the phone now pops on (live.ts breakerLike). */
export function liveShown(e: DriveDetail['live_events'][number]): boolean {
  if (typeof e.notable === 'boolean') return e.notable;
  return ok(e.hit_len_m) && breakerRule(e.hit_len_m, e.hf_frac);
}

/** Everything in a drive detail that has a position, as marks (t = epoch ms from started_at + t_s). `confident`: a live
 * event that popped/spoke (notable), an offline detection passing the breaker rule (drawn as a breaker). */
export function detailMarks(d: DriveDetail): MapMark[] {
  const t0 = d.drive.started_at ?? 0;
  const at = (t_s: number | null | undefined) => t0 + (ok(t_s) ? t_s * 1000 : 0);
  const out: MapMark[] = [];
  d.labels.forEach((l, i) => {
    const kind = labelKindOf(l.type);
    if (kind && ok(l.lat) && ok(l.lon)) out.push({ id: `l${i}`, lat: l.lat, lon: l.lon, kind, source: 'label', t: at(l.t_s) });
  });
  d.live_events.forEach((e, i) => {
    const conf = liveShown(e);
    const kind = conf && typeof e.notable !== 'boolean' ? 'breaker' : hazardKindOf(e.kind); // old drive: today's call
    if (kind && ok(e.lat) && ok(e.lon)) out.push({ id: `v${i}`, lat: e.lat, lon: e.lon, kind, grade: gradeOf(e.grade), source: 'live', t: at(e.t_s), confident: conf });
  });
  d.detections.forEach((x, i) => {
    const conf = offlineBreaker(x);
    const kind = conf ? 'breaker' : hazardKindOf(x.class);
    if (kind && ok(x.lat) && ok(x.lon)) out.push({ id: `d${i}`, lat: x.lat, lon: x.lon, kind, source: 'detection', t: at(x.t_s), confident: conf });
  });
  return out;
}

/** [lon, lat][] for LiveMap from the server's [t_s, lat, lon, speed] points (unknown positions dropped). */
export function trackLonLat(track: TrackPoint[]): [number, number][] {
  const out: [number, number][] = [];
  for (const p of track) if (ok(p[1]) && ok(p[2])) out.push([p[2], p[1]]);
  return out;
}

/** [[west, south], [east, north]] around points, or null with none. */
export function boundsOf(pts: [number, number][]): [[number, number], [number, number]] | null {
  if (!pts.length) return null;
  let w = Infinity, s = Infinity, e = -Infinity, n = -Infinity;
  for (const [lon, lat] of pts) { w = Math.min(w, lon); e = Math.max(e, lon); s = Math.min(s, lat); n = Math.max(n, lat); }
  return [[w, s], [e, n]];
}
