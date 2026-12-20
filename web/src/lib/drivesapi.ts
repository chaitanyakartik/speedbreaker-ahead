// Past drives from the server (docs/CONTRACTS.md "Drives list"): GET /v1/drives?device_id=&stage=&limit= and
// GET /v1/drives/{id}. Both need the login token (auth.ts); a 401 drops the token and throws AuthRequiredError.
import { authHeader, authUrl, handleAuthStatus } from './auth';
import type { Stage } from './recorder';

export type DriveStatus = 'uploading' | 'uploaded' | 'processing' | 'processed' | 'failed';

export interface DriveListItem {
  drive_id: string;
  device_id: string;
  device_name: string | null;
  stage: Stage;
  vehicle: unknown;
  mount: string | null;
  started_at: number | null;
  ended_at: number | null;
  minutes: number | null;
  km: number | null;
  n_labels: { breaker: number; pothole: number; road_good: number; road_bad: number };
  n_live_events: number;
  n_detections: { breaker: number; bump_unknown: number; rough_stretch: number; rumble: number; bump: number } | null;
  status: DriveStatus;
  simulated: boolean;
}

export interface DeviceItem { device_id: string; device_name: string | null; n_drives: number }

export interface DriveList { drives: DriveListItem[]; devices: DeviceItem[] }

/** [t_s, lat, lon, speed_kmh]; lat/lon/speed null where unknown. */
export type TrackPoint = [number, number | null, number | null, number | null];

export interface DriveDetail {
  drive: DriveListItem;
  track: TrackPoint[];
  labels: { t_s: number; type: string; lat: number | null; lon: number | null }[];
  live_events: { t_s: number; kind: string; grade: number | string | null; notable: boolean | null; lat: number | null; lon: number | null; hit_len_m?: number | null; hf_frac?: number | null }[];
  detections: { t_s: number; class: string; lat: number | null; lon: number | null; jolt_peak: number | null; hit_len_m?: number | null; hf_frac?: number | null }[];
}

export class AuthRequiredError extends Error { constructor() { super('log in to see drives'); this.name = 'AuthRequiredError'; } }
export class ApiError extends Error { constructor(public status: number, msg: string) { super(msg); this.name = 'ApiError'; } }

type Fetch = (url: string, init: RequestInit) => Promise<Response>;
const defaultFetch: Fetch = (u, i) => fetch(u, i);

export interface ListOpts { device_id?: string | null; stage?: Stage | null; limit?: number }

/** Query string with only the filters that are set (limit defaults to 100 on the server). */
export function listQuery(o: ListOpts = {}): string {
  const q = new URLSearchParams();
  if (o.device_id) q.set('device_id', o.device_id);
  if (o.stage) q.set('stage', o.stage);
  if (o.limit != null) q.set('limit', String(o.limit));
  const s = q.toString();
  return s ? `?${s}` : '';
}

async function authedJson<T>(path: string, f: Fetch, base?: string): Promise<T> {
  const r = await f(authUrl(path, base), {
    method: 'GET',
    headers: { ...authHeader(), 'ngrok-skip-browser-warning': '1' },
    cache: 'no-store',
  });
  if (r.status === 401) { handleAuthStatus(401); throw new AuthRequiredError(); }
  let body: unknown = null;
  try { body = await r.json(); } catch { body = null; }
  if (!r.ok) {
    const e = (body as { error?: unknown } | null)?.error;
    const msg = typeof e === 'string' ? e : (e as { message?: string } | null)?.message ?? `HTTP ${r.status}`;
    throw new ApiError(r.status, msg);
  }
  if (body == null || typeof body !== 'object') throw new ApiError(r.status, 'the server answered with a web page, not JSON');
  return body as T;
}

export async function listDrives(o: ListOpts = {}, f: Fetch = defaultFetch, base?: string): Promise<DriveList> {
  const b = await authedJson<Partial<DriveList>>(`drives${listQuery(o)}`, f, base);
  return { drives: Array.isArray(b.drives) ? b.drives : [], devices: Array.isArray(b.devices) ? b.devices : [] };
}

export async function getDrive(id: string, f: Fetch = defaultFetch, base?: string): Promise<DriveDetail> {
  const b = await authedJson<Partial<DriveDetail>>(`drives/${encodeURIComponent(id)}?track=raw`, f, base);
  if (!b.drive) throw new ApiError(200, 'drive missing in the reply');
  return {
    drive: b.drive,
    track: Array.isArray(b.track) ? b.track : [],
    labels: Array.isArray(b.labels) ? b.labels : [],
    live_events: Array.isArray(b.live_events) ? b.live_events : [],
    detections: Array.isArray(b.detections) ? b.detections : [],
  };
}

/** "Chai Pixel" or "phone 3f9a1c" when the phone has no name. */
export function deviceLabel(d: { device_id: string; device_name: string | null }): string {
  return d.device_name || `phone ${d.device_id.replace(/^d_/, '').slice(0, 6)}`;
}
