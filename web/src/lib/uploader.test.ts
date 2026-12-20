import { describe, expect, it } from 'vitest';
import {
  LOGIN_EXPIRED, autoUploadOnStop, backoffMs, chunkPutHeaders, serverStatus, newRec, prepareRetry, progressPct, runUpload, sendsPasscode, stateLabel, summaryLabel,
  type DriveSource, type UploadDeps, type UploadRec,
} from './uploader';

const ID = '01JF00000000000000000000AA';
const PAGE = 'https://sba-demo.ngrok-free.app';
const PASS = 'test-pass';
const S3 = 'https://sba-raw.s3.ap-south-1.amazonaws.com';

type Req = { method: string; url: string; headers: Record<string, string>; body: unknown };

/** A fake of the local API (sba/api/routes.py behaviour: passcode, 409 bodies, run ids <id>-a<attempt>). */
class FakeServer {
  reqs: Req[] = [];
  drive: Record<string, unknown> | null = null;
  blobs = new Map<number, Uint8Array>();
  runs = new Map<string, string>(); // run_id -> final drive status
  status: string | null = null;
  mode: 'local' | 's3' = 'local';
  runOutcome: 'done' | 'failed' = 'done';
  /** Hook to inject faults: return a Response (or throw) to override the normal answer. */
  fault: ((r: Req, n: number) => Response | void) | null = null;
  private n = 0;
  pollsBeforeDone = 0;
  /** Bearer token the server accepts (contract: token OR passcode on writes). */
  token: string | null = null;
  /** 'new' = CONTRACTS GET /v1/drives/{id} shape {drive: {status: processed}}, behind login. */
  getShape: 'old' | 'new' = 'old';

  fetch = async (url: string, init: RequestInit): Promise<Response> => {
    const headers: Record<string, string> = {};
    new Headers(init.headers).forEach((v, k) => { headers[k] = v; });
    let body: unknown = init.body;
    if (typeof body === 'string') body = JSON.parse(body);
    const r: Req = { method: init.method ?? 'GET', url, headers, body };
    this.reqs.push(r);
    const f = this.fault?.(r, this.n++);
    if (f) return f;
    return this.answer(r);
  };

  private json(status: number, o: unknown) { return new Response(JSON.stringify(o), { status, headers: { 'content-type': 'application/json' } }); }
  private err(status: number, code: string, extra: Record<string, unknown> = {}) { return this.json(status, { error: { code, message: code, ...extra } }); }

  answer(r: Req): Response {
    const u = new URL(r.url);
    if (u.origin === S3) { // presigned PUT: no passcode involved
      const seq = Number(/chunk-(\d{5})/.exec(u.pathname)![1]);
      this.blobs.set(seq, r.body as Uint8Array);
      return new Response('', { status: 200 });
    }
    if (u.origin !== PAGE) return new Response('nope', { status: 500 });
    const path = u.pathname;
    const bearer = r.headers['authorization'];
    const tokenOk = this.token != null && bearer === `Bearer ${this.token}`;
    if (bearer && !tokenOk) return this.json(401, { error: 'invalid or expired token' });
    if (r.method === 'GET' && path === `/v1/drives/${ID}` && this.getShape === 'new') {
      if (!tokenOk) return this.json(401, { error: 'login required' });
      if (!this.drive) return this.err(404, 'not_found');
      let st = this.status;
      if (st === 'processing' && this.pollsBeforeDone-- <= 0) st = this.status = this.runOutcome;
      return this.json(200, { drive: { drive_id: ID, status: st === 'done' ? 'processed' : st }, track: [], labels: [], live_events: [], detections: [] });
    }
    if (r.method === 'GET' && path === `/v1/drives/${ID}`) {
      if (!this.drive) return this.err(404, 'not_found');
      let st = this.status;
      if (st === 'processing' && this.pollsBeforeDone-- <= 0) st = this.status = this.runOutcome;
      return this.json(200, { drive_id: ID, status: st, run_id: null, error: st === 'failed' ? 'boom' : null,
        summary: st === 'done' ? { duration_s: 70, detections: 3, hits: 2, cleans: 1, new_hazards: 1 } : {} });
    }
    if (r.headers['x-sba-passcode'] !== PASS && !tokenOk) return this.err(401, 'bad_passcode');
    if (r.method === 'PUT' && path === `/v1/drives/${ID}`) {
      const first = !this.drive;
      this.drive = r.body as Record<string, unknown>;
      if (first) this.status = 'uploading';
      return this.json(first ? 201 : 200, { drive_id: ID, chunk_prefix: `raw/${ID}/` });
    }
    let m = /^\/v1\/drives\/[^/]+\/chunks\/(\d+)\/url$/.exec(path);
    if (r.method === 'POST' && m) {
      if (!this.drive) return this.err(404, 'not_found');
      const key = `raw/${ID}/chunk-${m[1].padStart(5, '0')}.json.gz`;
      const url = this.mode === 's3' ? `${S3}/${key}?X-Amz-Signature=abc` : `/v1/_blob/${key}`;
      return this.json(200, { url, headers: { 'Content-Type': 'application/gzip' }, expires_in: 900 });
    }
    m = /^\/v1\/_blob\/raw\/[^/]+\/chunk-(\d{5})\.json\.gz$/.exec(path);
    if (r.method === 'PUT' && m) {
      this.blobs.set(Number(m[1]), r.body as Uint8Array);
      return this.json(200, { ok: true });
    }
    if (r.method === 'POST' && path === `/v1/drives/${ID}/complete`) {
      const b = r.body as { n_chunks: number; attempt: number };
      const runId = `${ID}-a${b.attempt}`;
      if (this.runs.has(runId)) return this.json(202, { run_id: runId, workflow: 'inproc', console_url: null });
      const missing = [...Array(b.n_chunks).keys()].filter((s) => !this.blobs.has(s));
      if (missing.length) return this.err(409, 'missing_chunks', { missing });
      this.runs.set(runId, this.runOutcome);
      this.status = 'processing';
      return this.json(202, { run_id: runId, workflow: 'inproc', console_url: null });
    }
    return this.err(404, 'not_found');
  }

  count(pred: (r: Req) => boolean) { return this.reqs.filter(pred).length; }
}

const gz = (k: number) => new Uint8Array([0x1f, 0x8b, k, k, k]);
const DRIVE: DriveSource = {
  drive: { drive_id: ID, n_chunks: 3, ended_at: 1_797_000_000_000, schema: 'sba.drive/1', status: 'on_phone' },
  chunks: [0, 1, 2].map((seq) => ({ seq, gz: gz(seq) })),
};

function memStore() {
  const m = new Map<string, UploadRec>();
  return { m, get: async (id: string) => (m.has(id) ? structuredClone(m.get(id)!) : undefined), put: async (r: UploadRec) => { m.set(r.drive_id, structuredClone(r)); } };
}

function deps(srv: FakeServer, over: Partial<UploadDeps> = {}) {
  const sleeps: number[] = [];
  let t = 1_000_000;
  const d: UploadDeps = {
    fetch: srv.fetch, apiBase: '/v1', pageOrigin: PAGE, passcode: () => PASS,
    loadDrive: async () => structuredClone(DRIVE), store: memStore(), sleep: async (ms) => { sleeps.push(ms); t += ms; },
    now: () => t, maxRetries: 4, maxPolls: 20, ...over,
  };
  return { d, sleeps };
}

const isBlob = (r: Req) => r.method === 'PUT' && r.url.includes('chunk-');

describe('runUpload', () => {
  it('happy path: PUT drive, chunks, complete, poll to processed with the summary', async () => {
    const srv = new FakeServer();
    srv.pollsBeforeDone = 2;
    const { d } = deps(srv);
    const rec = await runUpload(ID, d);
    expect(rec.phase).toBe('processed');
    expect(rec.done).toEqual([0, 1, 2]);
    expect(rec.run_id).toBe(`${ID}-a1`);
    expect(rec.summary).toEqual({ duration_s: 70, detections: 3, hits: 2, cleans: 1, new_hazards: 1 });
    expect(stateLabel(rec)).toBe('processed');
    expect([...srv.blobs.keys()].sort()).toEqual([0, 1, 2]);
    expect(srv.blobs.get(1)).toEqual(gz(1));
    const order = srv.reqs.map((r) => `${r.method} ${new URL(r.url).pathname.replace(ID, 'ID').replace(/raw\/.*/, 'blob')}`);
    expect(order.slice(0, 8)).toEqual([
      'PUT /v1/drives/ID',
      'POST /v1/drives/ID/chunks/0/url', 'PUT /v1/_blob/blob',
      'POST /v1/drives/ID/chunks/1/url', 'PUT /v1/_blob/blob',
      'POST /v1/drives/ID/chunks/2/url', 'PUT /v1/_blob/blob',
      'POST /v1/drives/ID/complete',
    ]);
    const complete = srv.reqs.find((r) => r.url.endsWith('/complete'))!;
    expect(complete.body).toEqual({ n_chunks: 3, ended_at: DRIVE.drive.ended_at, attempt: 1 });
    // every request to the API carries the ngrok header; the local blob PUT carries the passcode
    expect(srv.reqs.every((r) => r.headers['ngrok-skip-browser-warning'] === '1')).toBe(true);
    expect(srv.reqs.filter(isBlob).every((r) => r.headers['x-sba-passcode'] === PASS)).toBe(true);
    expect(srv.reqs.filter(isBlob).every((r) => r.headers['content-type'] === 'application/gzip')).toBe(true);
    expect(await d.store.get(ID)).toEqual(rec);
  });

  it('retries a network error with exponential backoff and does not resend finished chunks', async () => {
    const srv = new FakeServer();
    let failures = 2;
    srv.fault = (r) => { if (isBlob(r) && r.url.includes('chunk-00001') && failures-- > 0) throw new TypeError('Failed to fetch'); };
    const { d, sleeps } = deps(srv);
    const seen: string[] = [];
    d.onChange = (rec) => seen.push(stateLabel(rec));
    const rec = await runUpload(ID, d);
    expect(rec.phase).toBe('processed');
    expect(sleeps.slice(0, 2)).toEqual([1000, 2000]);
    expect(srv.count((r) => isBlob(r) && r.url.includes('chunk-00000'))).toBe(1);
    expect(srv.count((r) => isBlob(r) && r.url.includes('chunk-00001'))).toBe(3);
    expect(seen).toContain('uploading 33%');
    expect(rec.retries).toBe(0);
  });

  it('treats an HTML 200 (the ngrok warning page) and a 503 as transient', async () => {
    const srv = new FakeServer();
    let html = 1, busy = 1;
    srv.fault = (r) => {
      if (r.method === 'PUT' && r.url.endsWith(`/drives/${ID}`) && html-- > 0) return new Response('<html>ngrok</html>', { status: 200, headers: { 'content-type': 'text/html' } });
      if (r.url.endsWith('/complete') && busy-- > 0) return new Response('{}', { status: 503 });
    };
    const { d, sleeps } = deps(srv);
    const rec = await runUpload(ID, d);
    expect(rec.phase).toBe('processed');
    expect(sleeps.filter((s) => s === 1000).length).toBe(2);
  });

  it('a 409 listing missing chunks re-sends exactly those', async () => {
    const srv = new FakeServer();
    let dropped = false;
    srv.fault = (r) => {
      if (r.url.endsWith('/complete') && !dropped) { dropped = true; srv.blobs.delete(1); } // the server lost chunk 1
    };
    const { d } = deps(srv);
    const rec = await runUpload(ID, d);
    expect(rec.phase).toBe('processed');
    expect(srv.count((r) => isBlob(r) && r.url.includes('chunk-00001'))).toBe(2);
    expect(srv.count((r) => isBlob(r) && r.url.includes('chunk-00000'))).toBe(1);
    expect(srv.count((r) => r.url.endsWith('/complete'))).toBe(2);
    expect(srv.runs.has(`${ID}-a1`)).toBe(true);
  });

  it('a 409 run_in_progress waits and asks again with the same attempt', async () => {
    const srv = new FakeServer();
    let busy = 2;
    srv.fault = (r) => {
      if (r.url.endsWith('/complete') && busy-- > 0) return new Response(JSON.stringify({ error: { code: 'run_in_progress', message: 'x', run_id: 'other-a1' } }), { status: 409 });
    };
    const { d, sleeps } = deps(srv);
    const rec = await runUpload(ID, d);
    expect(rec.phase).toBe('processed');
    expect(sleeps.filter((s) => s === 5000).length).toBe(2);
    const attempts = srv.reqs.filter((r) => r.url.endsWith('/complete')).map((r) => (r.body as { attempt: number }).attempt);
    expect(attempts).toEqual([1, 1, 1]);
  });

  it('resumes after a reload: only the chunks not yet sent go up', async () => {
    const store = memStore();
    // first page life: the network dies after chunk 0
    const srv = new FakeServer();
    srv.fault = (r) => { if (isBlob(r) && !r.url.includes('chunk-00000')) throw new TypeError('Failed to fetch'); };
    const a = deps(srv, { store, maxRetries: 2 });
    const r1 = await runUpload(ID, a.d);
    expect(r1.phase).toBe('uploading');
    expect(r1.done).toEqual([0]);
    expect(stateLabel(r1)).toBe('uploading 33%');
    expect(r1.last_error).toBe('network error');
    // the page reloads: a fresh run with the same IndexedDB contents and a working network
    srv.fault = null;
    srv.reqs = [];
    const b = deps(srv, { store });
    const r2 = await runUpload(ID, b.d);
    expect(r2.phase).toBe('processed');
    expect(srv.reqs.filter(isBlob).map((r) => /chunk-(\d+)/.exec(r.url)![1])).toEqual(['00001', '00002']);
  });

  it('a lost server (404 on chunk url) starts again from the drive PUT', async () => {
    const srv = new FakeServer();
    const store = memStore();
    await store.put({ ...newRec(ID, 3, 0), phase: 'uploading', done: [0, 1] }); // the phone thinks 0 and 1 are up
    const { d } = deps(srv, { store });
    const rec = await runUpload(ID, d);
    expect(rec.phase).toBe('processed');
    expect([...srv.blobs.keys()].sort()).toEqual([0, 1, 2]);
  });

  it('an HTML 404 / 401 from a tunnel (not the API envelope) is transient: done chunks are kept', async () => {
    const srv = new FakeServer();
    let k = 0;
    srv.fault = (r) => {
      if (r.url.includes('/chunks/1/url') && k++ < 2) return new Response('<html>tunnel offline</html>', { status: k === 1 ? 404 : 401, headers: { 'content-type': 'text/html' } });
    };
    const { d, sleeps } = deps(srv);
    const seen: number[][] = [];
    d.onChange = (rec) => seen.push(rec.done);
    const rec = await runUpload(ID, d);
    expect(rec.phase).toBe('processed');
    expect(sleeps.slice(0, 2)).toEqual([1000, 2000]);
    expect(seen.every((dn, i) => i === 0 || dn.length >= seen[i - 1].length)).toBe(true); // done never shrank
    expect(srv.count((r) => isBlob(r) && r.url.includes('chunk-00000'))).toBe(1);
    expect(srv.count((r) => r.method === 'PUT' && r.url.endsWith(`/drives/${ID}`))).toBe(1);
  });

  it('never sends the passcode (or the ngrok header) to a presigned URL on another origin', async () => {
    const srv = new FakeServer();
    srv.mode = 's3';
    const { d } = deps(srv);
    const rec = await runUpload(ID, d);
    expect(rec.phase).toBe('processed');
    const puts = srv.reqs.filter(isBlob);
    expect(puts).toHaveLength(3);
    for (const p of puts) {
      expect(new URL(p.url).origin).toBe(S3);
      expect(p.headers['x-sba-passcode']).toBeUndefined();
      expect(p.headers['ngrok-skip-browser-warning']).toBeUndefined();
      expect(p.headers['content-type']).toBe('application/gzip');
    }
    // the API calls still carry it
    expect(srv.reqs.filter((r) => !isBlob(r) && r.method !== 'GET').every((r) => r.headers['x-sba-passcode'] === PASS)).toBe(true);
  });

  it('a wrong passcode fails with a reason and no backoff loop', async () => {
    const srv = new FakeServer();
    const { d, sleeps } = deps(srv, { passcode: () => 'wrong' });
    const rec = await runUpload(ID, d);
    expect(rec.phase).toBe('failed');
    expect(stateLabel(rec)).toBe('failed: passcode rejected; check it in Upload settings');
    expect(sleeps).toEqual([]);
    expect(srv.reqs).toHaveLength(1);
  });

  it('no passcode on the phone: fails before any request', async () => {
    const srv = new FakeServer();
    const { d } = deps(srv, { passcode: () => null });
    const rec = await runUpload(ID, d);
    expect(stateLabel(rec)).toBe('failed: no upload passcode set on this phone');
    expect(srv.reqs).toHaveLength(0);
  });

  it('a failed server run is shown; Retry sends attempt + 1 without re-uploading chunks', async () => {
    const srv = new FakeServer();
    srv.runOutcome = 'failed';
    const store = memStore();
    const a = deps(srv, { store });
    const r1 = await runUpload(ID, a.d);
    expect(r1.phase).toBe('failed');
    expect(stateLabel(r1)).toBe('failed: processing failed (boom)');
    srv.runOutcome = 'done';
    await store.put(prepareRetry(r1));
    srv.reqs = [];
    const r2 = await runUpload(ID, deps(srv, { store }).d);
    expect(r2.phase).toBe('processed');
    expect(r2.attempt).toBe(2);
    expect(r2.run_id).toBe(`${ID}-a2`);
    expect(srv.reqs.filter(isBlob)).toHaveLength(0);
  });

  it('refuses a drive whose stored chunks do not match n_chunks', async () => {
    const srv = new FakeServer();
    const { d } = deps(srv, { loadDrive: async () => ({ drive: { ...DRIVE.drive, n_chunks: 4 }, chunks: DRIVE.chunks }) });
    const rec = await runUpload(ID, d);
    expect(rec.phase).toBe('failed');
    expect(srv.reqs).toHaveLength(0);
  });
});

describe('pure helpers', () => {
  it('sends the passcode only to the API origin blob route', () => {
    expect(sendsPasscode('/v1/_blob/raw/x/chunk-00000.json.gz', '/v1', PAGE)).toBe(true);
    expect(sendsPasscode(`${PAGE}/v1/_blob/raw/x/chunk-00000.json.gz`, '/v1', PAGE)).toBe(true);
    expect(sendsPasscode(`${S3}/raw/x/chunk-00000.json.gz?X-Amz-Signature=1`, '/v1', PAGE)).toBe(false);
    expect(sendsPasscode('//evil.example/v1/_blob/raw/x', '/v1', PAGE)).toBe(false);
    expect(sendsPasscode('https://evil.example/v1/_blob/raw/x', '/v1', PAGE)).toBe(false);
    expect(sendsPasscode(`${PAGE}/v1/drives/x`, '/v1', PAGE)).toBe(false);
    // an absolute API base on another host: its blob route gets it, the page origin does not
    expect(sendsPasscode('/v1/_blob/raw/x', 'https://api.example.com/v1', PAGE)).toBe(true);
    expect(sendsPasscode(`${PAGE}/v1/_blob/raw/x`, 'https://api.example.com/v1', PAGE)).toBe(false);
  });

  it('chunk headers never echo a passcode from the server headers on another origin', () => {
    const h = chunkPutHeaders(`${S3}/k`, { 'Content-Type': 'application/gzip', 'x-sba-passcode': 'leak' }, PASS, '/v1', PAGE);
    expect(h).toEqual({ 'Content-Type': 'application/gzip' });
    const l = chunkPutHeaders(`${PAGE}/v1/_blob/k`, undefined, PASS, '/v1', PAGE);
    expect(l).toEqual({ 'Content-Type': 'application/gzip', 'ngrok-skip-browser-warning': '1', 'x-sba-passcode': PASS });
  });

  it('backoff doubles and caps at 60 s', () => {
    expect([1, 2, 3, 4, 7, 8, 20].map(backoffMs)).toEqual([1000, 2000, 4000, 8000, 60000, 60000, 60000]);
  });

  it('state labels follow SPEC §6.8', () => {
    expect(stateLabel(undefined)).toBe('on phone');
    const r = newRec(ID, 5, 0);
    expect(stateLabel({ ...r, phase: 'uploading', done: [0, 1] })).toBe('uploading 40%');
    expect(stateLabel({ ...r, phase: 'processing' })).toBe('processing');
    expect(stateLabel({ ...r, phase: 'failed', error: 'x' })).toBe('failed: x');
    expect(progressPct({ done: [0, 0, 1], n_chunks: 4 })).toBe(50);
    expect(summaryLabel({ duration_s: 1, detections: 0, hits: null, cleans: 0, new_hazards: 0 })).toBe('0 detections · 0 new hazards · — hits · 0 clean');
  });

  it('prepareRetry resumes where it failed', () => {
    const r = newRec(ID, 3, 0);
    expect(prepareRetry({ ...r, phase: 'failed', failed_in: 'uploading', error: 'x' })).toMatchObject({ phase: 'uploading', attempt: 1, error: null });
    expect(prepareRetry({ ...r, phase: 'failed', failed_in: 'processing', run_id: 'a', attempt: 1 })).toMatchObject({ phase: 'completing', attempt: 2, run_id: null });
  });
});

describe('logged in (Bearer token instead of the passcode)', () => {
  const TOK = 'eyJ1IjoiYSJ9.sig';

  it('sends Authorization on every API call and the local blob PUT, never the passcode; no passcode needed', async () => {
    const srv = new FakeServer();
    srv.token = TOK;
    const { d } = deps(srv, { passcode: () => null, token: () => TOK });
    const rec = await runUpload(ID, d);
    expect(rec.phase).toBe('processed');
    expect(srv.reqs.every((r) => r.headers['authorization'] === `Bearer ${TOK}`)).toBe(true);
    expect(srv.reqs.some((r) => 'x-sba-passcode' in r.headers)).toBe(false);
  });

  it('a token wins over a saved passcode (only one credential is sent)', async () => {
    const srv = new FakeServer();
    srv.token = TOK;
    const { d } = deps(srv, { token: () => TOK });
    expect((await runUpload(ID, d)).phase).toBe('processed');
    expect(srv.reqs.some((r) => 'x-sba-passcode' in r.headers)).toBe(false);
  });

  it('never sends the token to a presigned URL on another origin', async () => {
    const srv = new FakeServer();
    srv.token = TOK;
    srv.mode = 's3';
    const { d } = deps(srv, { passcode: () => null, token: () => TOK });
    expect((await runUpload(ID, d)).phase).toBe('processed');
    const puts = srv.reqs.filter(isBlob);
    expect(puts).toHaveLength(3);
    for (const p of puts) expect(p.headers['authorization']).toBeUndefined();
    expect(srv.reqs.filter((r) => !isBlob(r)).every((r) => r.headers['authorization'] === `Bearer ${TOK}`)).toBe(true);
  });

  it('an expired token (JSON 401) fails as login expired, calls onAuthRejected, no backoff', async () => {
    const srv = new FakeServer();
    srv.token = 'other';
    let rejected = 0;
    const { d, sleeps } = deps(srv, { passcode: () => null, token: () => TOK, onAuthRejected: () => { rejected++; } });
    const rec = await runUpload(ID, d);
    expect(rec.phase).toBe('failed');
    expect(stateLabel(rec)).toBe(`failed: ${LOGIN_EXPIRED}`);
    expect(stateLabel(rec)).not.toMatch(/passcode/); // drives.tsx opens the passcode box on that word
    expect(rejected).toBe(1);
    expect(sleeps).toEqual([]);
    expect(srv.reqs).toHaveLength(1);
  });

  it('an HTML 401 from a tunnel is still transient with a token', async () => {
    const srv = new FakeServer();
    srv.token = TOK;
    let k = 0;
    srv.fault = (r) => { if (r.url.includes('/chunks/0/url') && k++ < 1) return new Response('<html>x</html>', { status: 401, headers: { 'content-type': 'text/html' } }); };
    let rejected = 0;
    const { d, sleeps } = deps(srv, { passcode: () => null, token: () => TOK, onAuthRejected: () => { rejected++; } });
    expect((await runUpload(ID, d)).phase).toBe('processed');
    expect(sleeps[0]).toBe(1000);
    expect(rejected).toBe(0);
  });

  it('reads the new GET shape {drive: {status: processed}}', async () => {
    const srv = new FakeServer();
    srv.token = TOK;
    srv.getShape = 'new';
    srv.pollsBeforeDone = 1;
    const { d } = deps(srv, { passcode: () => null, token: () => TOK });
    const rec = await runUpload(ID, d);
    expect(rec.phase).toBe('processed');
    expect(rec.server_status).toBe('processed');
    expect(rec.summary).toBeNull();
  });

  it('passcode-only phone vs the login-gated GET: uploaded, not failed', async () => {
    const srv = new FakeServer();
    srv.getShape = 'new';
    const { d } = deps(srv);
    const rec = await runUpload(ID, d);
    expect(rec.phase).toBe('processed');
    expect(stateLabel(rec)).toBe('uploaded');
    expect(srv.runs.has(`${ID}-a1`)).toBe(true);
  });

  it('the "user" login (403 admin_only on the GET poll): uploaded, not failed', async () => {
    const srv = new FakeServer();
    srv.token = TOK;
    srv.fault = (r) => {
      if (r.method === 'GET' && r.url.includes(`/drives/${ID}`)) {
        return new Response(JSON.stringify({ error: { code: 'admin_only', message: 'admin only' } }), { status: 403, headers: { 'content-type': 'application/json' } });
      }
    };
    let rejected = 0;
    const { d } = deps(srv, { passcode: () => null, token: () => TOK, onAuthRejected: () => { rejected++; } });
    const rec = await runUpload(ID, d);
    expect(rec.phase).toBe('processed');
    expect(stateLabel(rec)).toBe('uploaded');
    expect(rec.last_error).toBeNull();
    expect(rejected).toBe(0);
    expect(srv.runs.has(`${ID}-a1`)).toBe(true);
  });

  it('chunkPutHeaders: token on the local blob route only, never echoed from the server', () => {
    expect(chunkPutHeaders(`${PAGE}/v1/_blob/k`, undefined, null, '/v1', PAGE, TOK))
      .toEqual({ 'Content-Type': 'application/gzip', 'ngrok-skip-browser-warning': '1', Authorization: `Bearer ${TOK}` });
    expect(chunkPutHeaders(`${S3}/k`, { Authorization: 'leak' }, null, '/v1', PAGE, TOK)).toEqual({ 'Content-Type': 'application/gzip' });
  });

  it('serverStatus reads both shapes', () => {
    expect(serverStatus({ status: 'done' })).toBe('done');
    expect(serverStatus({ drive: { status: 'processing' } })).toBe('processing');
    expect(serverStatus(null)).toBe('');
  });
});

describe('autoUploadOnStop', () => {
  it('not logged in: does nothing', async () => {
    const store = memStore();
    const started: string[] = [];
    expect(await autoUploadOnStop(ID, { loggedIn: () => false, online: () => true, store, start: (i) => started.push(i) })).toBe('skipped');
    expect(store.m.size).toBe(0);
    expect(started).toEqual([]);
  });
  it('logged in + online: queues a user-started record and starts the upload', async () => {
    const store = memStore();
    const started: string[] = [];
    expect(await autoUploadOnStop(ID, { loggedIn: () => true, online: () => true, store, start: (i) => started.push(i), nChunks: 3 })).toBe('started');
    expect(started).toEqual([ID]);
    expect(store.m.get(ID)).toMatchObject({ phase: 'queued', user_started: true, n_chunks: 3 });
  });
  it('logged in + offline: queued only (the online event resumes it via needsResume)', async () => {
    const store = memStore();
    const started: string[] = [];
    expect(await autoUploadOnStop(ID, { loggedIn: () => true, online: () => false, store, start: (i) => started.push(i) })).toBe('queued');
    expect(started).toEqual([]);
    const { needsResume } = await import('./uploader');
    expect(needsResume(store.m.get(ID)!)).toBe(true);
  });
  it('an already processed drive is not started again', async () => {
    const store = memStore();
    await store.put({ ...newRec(ID, 3, 0), phase: 'processed' });
    const started: string[] = [];
    expect(await autoUploadOnStop(ID, { loggedIn: () => true, online: () => true, store, start: (i) => started.push(i) })).toBe('skipped');
    expect(started).toEqual([]);
  });
});
