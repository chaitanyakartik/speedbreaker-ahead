// Uploader (STACK-LOCAL §3.1, §7; SPEC §5.1 step 6, §6.8). Sends one finished drive from IndexedDB to the API:
//   PUT /v1/drives/{id}  (drive.json, idempotent)
//   per chunk not yet sent: POST /v1/drives/{id}/chunks/{seq}/url -> PUT the gzip bytes to the returned url
//   POST /v1/drives/{id}/complete {n_chunks, ended_at, attempt}
//   GET /v1/drives/{id} until the server says done (shown as "processed") or failed, keeping the summary.
// Idempotent and resumable: which chunks are done, the attempt and the run id live in IndexedDB ("sba-upload", a
// separate database so the recorder's schema never changes), so a reload, a lost network or a crash continues where
// it stopped. Transient errors (network, 5xx, 429, the ngrok HTML page) back off exponentially, then wait for the
// `online` event, a page load or a tap. 400/401/403 are final ("failed: reason") until the user taps Retry.
//
// The passcode (x-sba-passcode) is typed once on the phone and kept in localStorage, never in the bundle. It is sent to
// the API origin only; a chunk URL on any other origin (an S3 presigned PUT) never sees it.
//
// Logged in (auth.ts): every API call and the local blob PUT carry `Authorization: Bearer <token>` INSTEAD of the
// passcode (the server takes either), so a logged-in phone needs no passcode. The token, like the passcode, never goes
// to a presigned URL on another origin (S3 refuses a request with both a query signature and an Authorization header).
// A JSON 401 from the API while a token was sent clears the token (login expired) and fails with that reason.
// Auto upload: recorder.stop() calls autoUploadOnStop(id) after a successful finalise; when logged in it stores a
// queued record for that drive and starts it if online (offline: the `online` event resumes it).
//
// The core (`runUpload`) takes every side effect as a dependency, so `uploader.test.ts` drives it with a fake fetch.

import { useEffect, useState } from 'preact/hooks';
import { getChunks, getDrive, listDrives } from './idb';
import { setStatus } from './status';
import { getToken, handleAuthStatus } from './auth';

export type UpPhase = 'queued' | 'uploading' | 'completing' | 'processing' | 'processed' | 'failed';

export interface ServerSummary {
  duration_s: number | null;
  detections: number | null;
  hits: number | null;
  cleans: number | null;
  new_hazards: number | null;
}

export interface UploadRec {
  drive_id: string;
  phase: UpPhase;
  n_chunks: number;
  done: number[];             // chunk seqs the server has (PUT answered 2xx)
  attempt: number;            // `complete` attempt; +1 only when retrying after the server's run failed
  run_id: string | null;
  server_status: string | null; // last status from GET /v1/drives/{id}
  error: string | null;       // the reason shown after "failed: "
  failed_in: UpPhase | null;  // where it failed, so Retry resumes from there
  last_error: string | null;  // the last transient error (shown while retrying)
  retries: number;            // consecutive transient errors in the current run
  next_retry_at: number | null;
  summary: ServerSummary | null;
  user_started: boolean;      // the user tapped Upload (or auto upload picked it); resume only these
  updated_at: number;
}

export interface DriveSource {
  drive: { drive_id: string; n_chunks: number; ended_at: number | null; [k: string]: unknown };
  chunks: { seq: number; gz: Uint8Array }[];
}

export interface UploadStore {
  get(id: string): Promise<UploadRec | undefined>;
  put(rec: UploadRec): Promise<void>;
}

export interface UploadDeps {
  fetch: (url: string, init: RequestInit) => Promise<Response>;
  /** e.g. "/v1" (same origin) or "https://api.example.com/v1". */
  apiBase: string;
  /** location.origin of the page; relative apiBase values resolve against it. */
  pageOrigin: string;
  passcode: () => string | null;
  /** Bearer token when logged in (sent instead of the passcode). Optional: no token = passcode only. */
  token?: () => string | null;
  /** Called when the API answered 401 to a request that carried the token (auth.ts drops it). */
  onAuthRejected?: () => void;
  loadDrive: (id: string) => Promise<DriveSource | null>;
  store: UploadStore;
  sleep: (ms: number) => Promise<void>;
  now: () => number;
  onChange?: (rec: UploadRec) => void;
  /** Consecutive transient errors before this run gives up and waits for `online` / a reload / a tap. */
  maxRetries?: number;
  /** Status polls before this run stops polling (it resumes on the next page load or `online`). */
  maxPolls?: number;
  timeouts?: { json: number; put: number; complete: number };
}

export const NGROK = { 'ngrok-skip-browser-warning': '1' } as const;
export const DEFAULT_TIMEOUTS = { json: 15_000, put: 120_000, complete: 300_000 };
const MAX_MISSING_ROUNDS = 3;

// ---------------- pure helpers ----------------

/** Exponential backoff for the n-th consecutive failure (n >= 1): 1 s, 2 s, 4 s ... capped at 60 s. No jitter, so
 * tests are deterministic; one phone uploading means no thundering herd. */
export function backoffMs(n: number): number {
  return Math.min(60_000, 1000 * 2 ** Math.max(0, n - 1));
}

/** The origin of the API ("/v1" resolves against the page). */
export function apiOrigin(apiBase: string, pageOrigin: string): string {
  return new URL(apiBase, pageOrigin + '/').origin;
}

/** Resolve "drives/x" or "/v1/drives/x" against the API base. */
export function apiPath(apiBase: string, pageOrigin: string, path: string): string {
  const base = new URL(apiBase.replace(/\/?$/, '/'), pageOrigin + '/');
  const rel = path.replace(/^\/v1\//, '').replace(/^\//, '');
  return new URL(rel, base).toString();
}

/** Resolve a chunk URL returned by the API: absolute (S3) as is; a path ("/v1/_blob/...") against the API origin. */
export function resolveChunkUrl(url: string, apiBase: string, pageOrigin: string): string {
  return new URL(url, apiOrigin(apiBase, pageOrigin) + '/').toString();
}

/**
 * Should this chunk PUT carry x-sba-passcode? Only when the URL is on the API's own origin and is the local blob route
 * (`.../_blob/...`). Never for a presigned URL on another origin (S3), whatever its path looks like.
 */
export function sendsPasscode(chunkUrl: string, apiBase: string, pageOrigin: string): boolean {
  let u: URL;
  try { u = new URL(chunkUrl, apiOrigin(apiBase, pageOrigin) + '/'); } catch { return false; }
  return u.origin === apiOrigin(apiBase, pageOrigin) && /\/_blob\//.test(u.pathname);
}

/** Headers for the chunk PUT: what the API returned, plus ngrok and (local blob route only) the passcode. */
export function chunkPutHeaders(chunkUrl: string, given: Record<string, string> | undefined, passcode: string | null,
  apiBase: string, pageOrigin: string, token: string | null = null): Record<string, string> {
  const h: Record<string, string> = {};
  for (const [k, v] of Object.entries(given ?? {})) {
    const lk = k.toLowerCase();
    if (lk === 'x-sba-passcode' || lk === 'authorization') continue; // never echo a credential a server put in the headers
    h[k] = v;
  }
  if (!Object.keys(h).some((k) => k.toLowerCase() === 'content-type')) h['Content-Type'] = 'application/gzip';
  const same = sendsPasscode(chunkUrl, apiBase, pageOrigin);
  // The ngrok header goes to the API origin (the tunnel). On another origin (S3) it would only force a CORS preflight.
  if (same) Object.assign(h, NGROK);
  if (same && token) h.Authorization = `Bearer ${token}`;
  else if (same && passcode) h['x-sba-passcode'] = passcode;
  return h;
}

export function progressPct(rec: Pick<UploadRec, 'done' | 'n_chunks'>): number {
  if (!rec.n_chunks) return 0;
  return Math.round((100 * new Set(rec.done).size) / rec.n_chunks);
}

/** The state line in My drives (SPEC §6.8): on phone · uploading 40% · processing · processed · failed: reason. */
export function stateLabel(rec: UploadRec | undefined | null): string {
  if (!rec) return 'on phone';
  switch (rec.phase) {
    case 'queued':
    case 'uploading':
    case 'completing': return `uploading ${progressPct(rec)}%`;
    case 'processing': return 'processing';
    case 'processed': return rec.server_status === 'uploaded' ? 'uploaded' : 'processed';
    case 'failed': return `failed: ${rec.error ?? 'unknown'}`;
  }
}

/** A detail line under the state while it is retrying or waiting. Empty when there is nothing to say. */
export function retryLabel(rec: UploadRec | undefined | null, now: number, online = true): string {
  if (!rec || rec.phase === 'processed' || rec.phase === 'failed') return '';
  if (!online) return 'offline: continues when the phone is back online';
  if (rec.next_retry_at != null && rec.next_retry_at > now) {
    return `retry in ${Math.ceil((rec.next_retry_at - now) / 1000)} s${rec.last_error ? ` (${rec.last_error})` : ''}`;
  }
  if (rec.last_error && rec.retries > 0) return `paused after ${rec.retries} tries (${rec.last_error}); tap Upload to retry`;
  if (rec.phase === 'processing' && rec.server_status === 'uploaded') return 'uploaded; waiting for the server to process it';
  return '';
}

const n = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);

export function fmtCount(v: number | null | undefined): string { return v == null ? '—' : String(v); }

/** "7 detections · 2 new hazards · 5 hits · 1 clean" with "—" for unknown numbers (never 0). */
export function summaryLabel(s: ServerSummary | null | undefined): string {
  if (!s) return '';
  return `${fmtCount(s.detections)} detections · ${fmtCount(s.new_hazards)} new hazards · ` +
    `${fmtCount(s.hits)} hits · ${fmtCount(s.cleans)} clean`;
}

export function newRec(id: string, nChunks: number, now: number): UploadRec {
  return {
    drive_id: id, phase: 'queued', n_chunks: nChunks, done: [], attempt: 1, run_id: null, server_status: null,
    error: null, failed_in: null, last_error: null, retries: 0, next_retry_at: null, summary: null,
    user_started: true, updated_at: now,
  };
}

/** Retry after "failed": resume where it failed. If the server's run failed, the next `complete` is attempt+1
 * (the API answers 202 without re-running for an attempt it has seen). */
export function prepareRetry(rec: UploadRec): UploadRec {
  if (rec.phase !== 'failed') return { ...rec, retries: 0, next_retry_at: null, user_started: true };
  const serverRunFailed = rec.failed_in === 'processing';
  return {
    ...rec,
    phase: serverRunFailed ? 'completing' : rec.failed_in && rec.failed_in !== 'failed' ? rec.failed_in : 'queued',
    attempt: serverRunFailed ? rec.attempt + 1 : rec.attempt,
    run_id: serverRunFailed ? null : rec.run_id,
    error: null, failed_in: null, last_error: null, retries: 0, next_retry_at: null, user_started: true,
  };
}

/** Does this record still need work on a page load / `online` (it was started and is not finished)? */
export function needsResume(rec: UploadRec): boolean {
  return rec.user_started && rec.phase !== 'processed' && rec.phase !== 'failed';
}

// ---------------- the run ----------------

class Transient extends Error {}
class Fatal extends Error {}
class Lost extends Error {} // the server does not know the drive: start again from the PUT
class AuthExpired extends Error {} // a JSON 401 while a token was sent

export const LOGIN_EXPIRED = 'login expired; log in again';

interface Reply { status: number; body: Record<string, unknown> | null }

function errText(r: Reply): string {
  const e = (r.body?.error ?? null) as { code?: string; message?: string } | null;
  if (r.status === 401 || r.status === 403) {
    return e?.code === 'writes_disabled' ? 'uploads are switched off on the server (SBA_WRITE_PASSCODE empty)'
      : 'passcode rejected; check it in Upload settings';
  }
  return e?.message ? `${e.message}` : `HTTP ${r.status}`;
}

function classify(r: Reply, usedToken = false): void {
  if (r.status >= 200 && r.status < 300) return;
  // The contract's auth 401 is {"error": "..."} (maybe a plain string): any JSON 401 to a token request = token rejected.
  if (usedToken && r.status === 401 && r.body && 'error' in r.body) throw new AuthExpired(LOGIN_EXPIRED);
  if (usedToken && r.status === 403 && r.body && 'error' in r.body) throw new Fatal('the server refused this login for uploads');
  const code = (r.body?.error as { code?: string } | undefined)?.code;
  // Not the API's own {"error": {...}} envelope: a tunnel / proxy / offline page (ngrok answers for an offline laptop
  // too). Never final, never "lost": back off and try again.
  if (!code) throw new Transient(`HTTP ${r.status} (not from the API)`);
  if (r.status === 408 || r.status === 425 || r.status === 429 || r.status >= 500) throw new Transient(`HTTP ${r.status}`);
  if (r.status === 404 && code === 'not_found') throw new Lost(errText(r));
  throw new Fatal(errText(r));
}

function parseJson(text: string): Record<string, unknown> | null {
  try { const o = text ? JSON.parse(text) : null; return o && typeof o === 'object' ? o : null; } catch { return null; }
}

export async function runUpload(id: string, deps: UploadDeps): Promise<UploadRec> {
  const maxRetries = deps.maxRetries ?? 6;
  const maxPolls = deps.maxPolls ?? 120;
  const to = { ...DEFAULT_TIMEOUTS, ...(deps.timeouts ?? {}) };
  const src = await deps.loadDrive(id);
  let rec: UploadRec = (await deps.store.get(id)) ?? newRec(id, src?.drive.n_chunks ?? 0, deps.now());
  rec = { ...rec, user_started: true, retries: 0, next_retry_at: null };

  const save = async (patch: Partial<UploadRec>) => {
    rec = { ...rec, ...patch, updated_at: deps.now() };
    await deps.store.put(rec);
    deps.onChange?.(rec);
  };
  const fail = (reason: string) => save({
    phase: 'failed', error: reason, failed_in: rec.phase === 'failed' ? rec.failed_in : rec.phase, next_retry_at: null,
  });

  if (rec.phase === 'processed' || rec.phase === 'failed') return rec;
  if (!src) { await fail('drive not found on this phone'); return rec; }
  if (src.chunks.length !== src.drive.n_chunks || src.drive.n_chunks < 1) {
    await fail(`drive has ${src.chunks.length} chunks stored but drive.json says ${src.drive.n_chunks}; finalise it first`);
    return rec;
  }
  if (rec.n_chunks !== src.drive.n_chunks) await save({ n_chunks: src.drive.n_chunks, done: [] });
  const token = deps.token?.() ?? null;
  const passcode = token ? null : deps.passcode();
  if (!token && !passcode) { await fail('no upload passcode set on this phone'); return rec; }
  const cred: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : { 'x-sba-passcode': passcode! };
  const used = token != null;

  const call = async (method: string, path: string, body: unknown, timeout: number): Promise<Reply> => {
    const url = apiPath(deps.apiBase, deps.pageOrigin, path);
    const headers: Record<string, string> = { ...NGROK, ...cred };
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    const r = await timed(deps.fetch, url, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), cache: 'no-store' }, timeout);
    const parsed = parseJson(r.text);
    if (r.ok && parsed === null) {
      // a 2xx that is not JSON is the ngrok warning page or the SPA's index.html: retry later
      throw new Transient('the server answered with a web page, not JSON');
    }
    return { status: r.status, body: parsed };
  };

  let missingRounds = 0;
  let polls = 0;
  let putDone = false;
  for (;;) {
    try {
      if (rec.phase === 'queued' || rec.phase === 'uploading') {
        if (!putDone) {
          const drive = { ...src.drive };
          const r = await call('PUT', `/v1/drives/${id}`, drive, to.json);
          classify(r, used);
          putDone = true;
          if (rec.phase === 'queued') await save({ phase: 'uploading' });
        }
        const done = new Set(rec.done);
        for (const c of src.chunks) {
          if (done.has(c.seq)) continue;
          const u = await call('POST', `/v1/drives/${id}/chunks/${c.seq}/url`, { content_type: 'application/gzip', bytes: c.gz.byteLength }, to.json);
          classify(u, used);
          const url = typeof u.body?.url === 'string' ? (u.body.url as string) : null;
          if (!url) throw new Transient('chunk url missing in the reply');
          const target = resolveChunkUrl(url, deps.apiBase, deps.pageOrigin);
          const headers = chunkPutHeaders(target, u.body?.headers as Record<string, string> | undefined, passcode, deps.apiBase, deps.pageOrigin, token);
          const pr = await timed(deps.fetch, target, { method: 'PUT', headers, body: c.gz as BodyInit }, to.put);
          if (!pr.ok) {
            if (pr.status === 403 && !sendsPasscode(target, deps.apiBase, deps.pageOrigin)) throw new Transient('presigned URL refused (expired?)');
            const same = sendsPasscode(target, deps.apiBase, deps.pageOrigin);
            classify({ status: pr.status, body: same ? parseJson(pr.text) : null }, used && same);
          }
          done.add(c.seq);
          await save({ done: [...done].sort((a, b) => a - b), retries: 0, last_error: null, next_retry_at: null });
        }
        await save({ phase: 'completing' });
      }
      if (rec.phase === 'completing') {
        const r = await call('POST', `/v1/drives/${id}/complete`, { n_chunks: src.drive.n_chunks, ended_at: src.drive.ended_at, attempt: rec.attempt }, to.complete);
        const code = (r.body?.error as { code?: string } | undefined)?.code;
        if (r.status === 409 && code === 'missing_chunks') {
          const missing = ((r.body?.error as { missing?: unknown }).missing ?? []) as number[];
          if (++missingRounds > MAX_MISSING_ROUNDS) { await fail(`server still misses chunks ${missing.join(', ')}`); return rec; }
          const miss = new Set(missing);
          await save({ phase: 'uploading', done: rec.done.filter((s) => !miss.has(s)) });
          continue;
        }
        if (r.status === 409 && code === 'run_in_progress') {
          // one pipeline run at a time on the server: wait, then ask again (this is not an error)
          await save({ last_error: 'another drive is processing', next_retry_at: deps.now() + 5000 });
          await deps.sleep(5000);
          continue;
        }
        classify(r, used);
        await save({ phase: 'processing', run_id: (r.body?.run_id as string) ?? `${id}-a${rec.attempt}`, retries: 0, last_error: null, next_retry_at: null });
      }
      if (rec.phase === 'processing') {
        const r = await call('GET', `/v1/drives/${id}`, undefined, to.json);
        if (!used && (r.status === 401 || r.status === 403) && r.body && 'error' in r.body) {
          // The new contract puts GET /v1/drives/{id} behind login. A passcode-only phone has uploaded fine and only
          // cannot watch the result: stop polling, do not call the upload failed.
          await save({ phase: 'processed', server_status: 'uploaded', last_error: 'uploaded; log in to see the processing result', retries: 0, next_retry_at: null });
          return rec;
        }
        if (used && r.status === 403 && (r.body?.error as { code?: string } | undefined)?.code === 'admin_only') {
          // The "user" login may upload but not read drives (CONTRACTS §14: admin only): the drive is in, done.
          await save({ phase: 'processed', server_status: 'uploaded', last_error: null, retries: 0, next_retry_at: null });
          return rec;
        }
        classify(r, used);
        const st = serverStatus(r.body);
        const sm = (r.body?.summary ?? null) as Record<string, unknown> | null;
        const summary: ServerSummary | null = sm ? {
          duration_s: n(sm.duration_s), detections: n(sm.detections), hits: n(sm.hits), cleans: n(sm.cleans), new_hazards: n(sm.new_hazards),
        } : null;
        if (st === 'done' || st === 'processed') { await save({ phase: 'processed', server_status: st, summary, retries: 0, last_error: null, next_retry_at: null }); return rec; }
        if (st === 'failed') {
          await save({ server_status: st, summary });
          const why = r.body?.error ?? (r.body?.drive as Record<string, unknown> | undefined)?.error;
          await fail(`processing failed${why ? ` (${String(why)})` : ''}`);
          return rec;
        }
        await save({ server_status: st || null, retries: 0, last_error: null });
        if (++polls >= maxPolls) return rec; // keep "processing"; the next page load / online polls again
        // `uploaded` = deferred workflow (nothing runs until the laptop does): poll slowly
        const wait = st === 'uploaded' ? 30_000 : Math.min(10_000, 1000 + 500 * polls);
        await save({ next_retry_at: deps.now() + wait });
        await deps.sleep(wait);
        await save({ next_retry_at: null });
        continue;
      }
      return rec;
    } catch (e) {
      if (e instanceof AuthExpired) { deps.onAuthRejected?.(); await fail(LOGIN_EXPIRED); return rec; }
      if (e instanceof Fatal) { await fail((e as Error).message); return rec; }
      if (e instanceof Lost) {
        // The server forgot the drive (store reset?): send everything again from the PUT.
        if (++missingRounds > MAX_MISSING_ROUNDS) { await fail(`server does not know this drive (${(e as Error).message})`); return rec; }
        putDone = false;
        await save({ phase: 'uploading', done: [], run_id: null });
        continue;
      }
      const msg = e instanceof Transient ? e.message : networkText(e);
      const k = rec.retries + 1;
      if (k > maxRetries) {
        await save({ retries: k - 1, last_error: msg, next_retry_at: null });
        return rec; // paused: `online`, a reload or a tap resumes
      }
      const wait = backoffMs(k);
      await save({ retries: k, last_error: msg, next_retry_at: deps.now() + wait });
      await deps.sleep(wait);
    }
  }
}

/** Drive status from GET /v1/drives/{id}: the new shape {drive: {status}} or the old top-level {status}. */
export function serverStatus(body: Record<string, unknown> | null): string {
  const d = body?.drive;
  const st = d && typeof d === 'object' ? (d as Record<string, unknown>).status : body?.status;
  return st == null ? '' : String(st);
}

function networkText(e: unknown): string {
  const name = (e as { name?: string })?.name;
  if (name === 'AbortError' || name === 'TimeoutError') return 'timed out';
  return 'network error';
}

/** fetch + read the body as text, both under one timeout (a stalled body must not hang the upload). */
async function timed(f: UploadDeps['fetch'], url: string, init: RequestInit, ms: number): Promise<{ ok: boolean; status: number; text: string }> {
  const ac = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const t = ac ? setTimeout(() => ac.abort(), ms) : null;
  try {
    const r = await f(url, ac ? { ...init, signal: ac.signal } : init);
    const text = await r.text();
    return { ok: r.ok, status: r.status, text };
  } finally {
    if (t) clearTimeout(t);
  }
}

// ---------------- browser wiring (IndexedDB, localStorage, the `online` event) ----------------

const PASS_KEY = 'sba.upload.passcode.v1';
const AUTO_KEY = 'sba.upload.auto.v1';

function ls(): Storage | null { try { return typeof localStorage !== 'undefined' ? localStorage : null; } catch { return null; } }
export function getPasscode(): string | null { try { return ls()?.getItem(PASS_KEY) || null; } catch { return null; } }
export function setPasscode(v: string): void { try { if (v) ls()?.setItem(PASS_KEY, v); else ls()?.removeItem(PASS_KEY); } catch { /* private mode */ } }
/** "Upload automatically when online": default OFF (Friday's drives go by Export + AirDrop). */
export function getAuto(): boolean { try { return ls()?.getItem(AUTO_KEY) === '1'; } catch { return false; } }
export function setAuto(on: boolean): void { try { ls()?.setItem(AUTO_KEY, on ? '1' : '0'); } catch { /* private mode */ } if (on) void resumeUploads(); }

const UDB_NAME = 'sba-upload';
let udbp: Promise<IDBDatabase> | null = null;
function openUdb(): Promise<IDBDatabase> {
  if (udbp) return udbp;
  udbp = new Promise<IDBDatabase>((resolve, reject) => {
    if (typeof indexedDB === 'undefined') { reject(new Error('IndexedDB is not available')); return; }
    const req = indexedDB.open(UDB_NAME, 1);
    req.onupgradeneeded = () => { if (!req.result.objectStoreNames.contains('uploads')) req.result.createObjectStore('uploads', { keyPath: 'drive_id' }); };
    req.onsuccess = () => { const db = req.result; db.onversionchange = () => { db.close(); udbp = null; }; resolve(db); };
    req.onerror = () => { udbp = null; reject(req.error); };
  });
  return udbp;
}
async function udb<T>(mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T> | void): Promise<T | undefined> {
  const db = await openUdb();
  return new Promise<T | undefined>((resolve, reject) => {
    const t = db.transaction(['uploads'], mode);
    const r = fn(t.objectStore('uploads'));
    t.oncomplete = () => resolve(r ? r.result : undefined);
    t.onerror = () => reject(t.error);
    t.onabort = () => reject(t.error ?? new Error('transaction aborted'));
  });
}
export const uploadStore = {
  get: (id: string) => udb<UploadRec>('readonly', (s) => s.get(id) as IDBRequest<UploadRec>),
  put: async (rec: UploadRec) => { await udb('readwrite', (s) => { s.put(rec); }); },
  list: async () => ((await udb<UploadRec[]>('readonly', (s) => s.getAll() as IDBRequest<UploadRec[]>)) ?? []),
  del: async (id: string) => { await udb('readwrite', (s) => { s.delete(id); }); },
};

const subs = new Set<(rec: UploadRec | null, id: string) => void>();
/** Listen to every upload record change (the My drives rows and the Record summary re-render on it). */
export function subscribeUploads(f: (rec: UploadRec | null, id: string) => void): () => void {
  subs.add(f);
  return () => { subs.delete(f); };
}
const latest = new Map<string, UploadRec>();
function emit(rec: UploadRec | null, id: string) {
  if (rec) latest.set(id, rec); else latest.delete(id);
  let queued = 0;
  for (const r of latest.values()) if (r.phase === 'queued' || r.phase === 'uploading' || r.phase === 'completing') queued += r.n_chunks - new Set(r.done).size;
  setStatus({ queuedChunks: queued });
  subs.forEach((f) => f(rec, id));
}

/** Sleep that ends early when the phone comes back online (so a backoff never outlasts the outage). */
function wakeableSleep(ms: number): Promise<void> {
  return new Promise((res) => {
    const done = () => { clearTimeout(t); window.removeEventListener('online', done); res(); };
    const t = setTimeout(done, ms);
    window.addEventListener('online', done);
  });
}

function browserDeps(): UploadDeps {
  const env = (import.meta as unknown as { env?: Record<string, string | undefined> }).env;
  return {
    fetch: (u, i) => fetch(u, i),
    apiBase: env?.VITE_API_BASE ?? '/v1',
    pageOrigin: location.origin,
    passcode: getPasscode,
    token: () => getToken(),
    onAuthRejected: () => handleAuthStatus(401),
    loadDrive: async (id) => {
      const rec = await getDrive(id);
      if (!rec || rec.local_state !== 'done') return null;
      return { drive: rec.drive as unknown as DriveSource['drive'], chunks: await getChunks(id) };
    },
    store: uploadStore,
    sleep: wakeableSleep,
    now: () => Date.now(),
    onChange: (rec) => emit(rec, rec.drive_id),
  };
}

const running = new Map<string, Promise<UploadRec>>();
let chain: Promise<unknown> = Promise.resolve(); // one drive at a time (the server runs one pipeline at a time anyway)

/** Upload (or continue, or retry after "failed") one drive. Safe to call repeatedly: one run per drive at a time. */
export function startUpload(id: string): Promise<UploadRec> {
  const cur = running.get(id);
  if (cur) return cur;
  const p = chain.then(async () => {
    const rec = await uploadStore.get(id);
    if (rec) {
      const next = prepareRetry(rec);
      await uploadStore.put(next);
      emit(next, id);
    }
    return runUpload(id, browserDeps());
  }).finally(() => {
    running.delete(id);
    const r = latest.get(id);
    if (r) emit(r, id); // re-render once more, so buttons see the run has ended (e.g. "Retry upload" enabled)
  });
  chain = p.catch(() => {});
  running.set(id, p);
  return p;
}

export function isUploading(id: string): boolean { return running.has(id); }

/** Page load and `online`: continue every upload the user started; with the auto toggle on, start the rest. */
export async function resumeUploads(): Promise<void> {
  try {
    const recs = await uploadStore.list();
    for (const r of recs) { latest.set(r.drive_id, r); }
    for (const r of recs) if (needsResume(r)) void startUpload(r.drive_id);
    if (getAuto() && canUpload()) {
      const have = new Set(recs.map((r) => r.drive_id));
      for (const d of await listDrives()) if (d.local_state === 'done' && !have.has(d.drive_id)) void startUpload(d.drive_id);
    }
  } catch { /* no IndexedDB: nothing to resume */ }
}

/** Can this phone upload without asking for anything (logged in, or a passcode saved)? drives.tsx should gate on this. */
export function canUpload(): boolean { return getToken() != null || getPasscode() != null; }

export function isOnline(): boolean { return typeof navigator === 'undefined' || navigator.onLine !== false; }

/** The latest known upload record of a drive (undefined = never queued: "on phone"). */
export async function getUploadState(id: string): Promise<UploadRec | undefined> {
  const m = latest.get(id);
  if (m) return m;
  try { return await uploadStore.get(id); } catch { return undefined; }
}

/** Live upload state for one drive (re-renders on every change). */
export function useUploadState(id: string | null | undefined): UploadRec | undefined {
  const [rec, setRec] = useState<UploadRec | undefined>(() => (id ? latest.get(id) : undefined));
  useEffect(() => {
    if (!id) { setRec(undefined); return; }
    let live = true;
    void getUploadState(id).then((r) => { if (live) setRec(r); });
    const un = subscribeUploads((r, rid) => { if (rid === id) setRec(r ?? undefined); });
    return () => { live = false; un(); };
  }, [id]);
  return rec;
}

/**
 * Called by recorder.stop() after a drive is finalised. Logged in: store a queued record (so the `online` event and a
 * page load resume it) and start the upload now if online. Not logged in: nothing (Export / manual Upload as before).
 * Returns what it did, for tests and the Record summary.
 */
export async function autoUploadOnStop(id: string, d: {
  loggedIn?: () => boolean; online?: () => boolean; store?: UploadStore; start?: (id: string) => unknown; nChunks?: number;
} = {}): Promise<'skipped' | 'queued' | 'started'> {
  const loggedIn = d.loggedIn ?? (() => getToken() != null);
  if (!loggedIn()) return 'skipped';
  const store = d.store ?? uploadStore;
  const existing = await store.get(id);
  if (!existing) {
    const rec = newRec(id, d.nChunks ?? 0, Date.now());
    await store.put(rec);
    if (!d.store) emit(rec, id);
  } else if (existing.phase === 'processed') return 'skipped';
  if (!(d.online ?? isOnline)()) return 'queued';
  void (d.start ?? startUpload)(id);
  return 'started';
}

export async function forgetUpload(id: string): Promise<void> {
  try { await uploadStore.del(id); } catch { /* none */ }
  emit(null, id);
}

if (typeof window !== 'undefined' && typeof indexedDB !== 'undefined') {
  window.addEventListener('online', () => { void resumeUploads(); });
  setTimeout(() => { void resumeUploads(); }, 1500);
}
