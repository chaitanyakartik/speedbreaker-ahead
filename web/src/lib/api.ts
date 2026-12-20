// Fetch helpers. Every request carries `ngrok-skip-browser-warning: 1` (STACK-LOCAL §6), so the ngrok free-plan
// warning page never replaces a JSON response. Paths: `/v1/*` goes through VITE_API_BASE (default "/v1"); static files
// (`/packs/*`, `/voice/*`) are same-origin (Vite proxies them to the API in local mode).

const API_BASE: string = (import.meta.env?.VITE_API_BASE as string | undefined) ?? '/v1';

export const NGROK_HEADER = { 'ngrok-skip-browser-warning': '1' } as const;

/** Resolve "/v1/hazards" (or "hazards") against VITE_API_BASE; other absolute paths stay as they are. */
export function apiUrl(path: string): string {
  if (/^https?:\/\//.test(path)) return path;
  if (path.startsWith('/v1/')) return API_BASE.replace(/\/$/, '') + path.slice(3);
  if (path.startsWith('/')) return path;
  return API_BASE.replace(/\/$/, '') + '/' + path;
}

/** Default timeout: a stalled request on a flaky network must not hang Start (the cached pack is the fallback). */
export const FETCH_TIMEOUT_MS = 6000;

export async function apiFetch(path: string, init: RequestInit = {}, timeoutMs: number = FETCH_TIMEOUT_MS): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set('ngrok-skip-browser-warning', '1');
  const ac = new AbortController();
  // Not cleared on headers: the timeout also covers reading the body. Aborting after the body is read is a no-op.
  setTimeout(() => ac.abort(), timeoutMs);
  return fetch(apiUrl(path), { ...init, headers, signal: init.signal ?? ac.signal });
}

/** GET JSON. Throws on a non-2xx status or a body that is not JSON (e.g. the SPA's index.html served with a 200). */
export async function getJSON<T = unknown>(path: string, init: RequestInit = {}, timeoutMs?: number): Promise<T> {
  const r = await apiFetch(path, { cache: 'no-store', ...init }, timeoutMs);
  if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
  const text = await r.text();
  try { return JSON.parse(text) as T; } catch { throw new Error(`${path}: not JSON`); }
}

export async function getBytes(path: string, init: RequestInit = {}, timeoutMs = 15000): Promise<ArrayBuffer> {
  const r = await apiFetch(path, init, timeoutMs);
  if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
  const ct = r.headers.get('content-type') ?? '';
  if (ct.includes('text/html')) throw new Error(`${path}: got HTML, not audio`);
  return r.arrayBuffer();
}

/** `GET /v1/config` (STACK-LOCAL §7). Null when the API is not reachable. */
export interface ApiConfig {
  pack_url?: string;
  voice_manifest_url?: string;
  thresholds?: { speak: number; chime: number };
  map?: Record<string, unknown>;
}
export async function getConfig(): Promise<ApiConfig | null> {
  try { return await getJSON<ApiConfig>('/v1/config', {}, 3000); } catch { return null; }
}
