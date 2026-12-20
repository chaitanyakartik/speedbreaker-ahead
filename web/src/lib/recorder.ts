// The phone recorder (STACK-LOCAL §3.1, SPEC §5.1, §8.1-§8.2, §14.1-§14.2, CONTRACTS §1).
// Top half: pure functions (no DOM, no IndexedDB) so vitest can run them in node.
// Bottom half: the Recorder singleton that lives for the whole page, not inside a component,
// so a route change cannot stop a recording.
import { gunzipSync, gzipSync, strFromU8, strToU8 } from 'fflate';
import { ulid } from './ulid';
import { useEffect, useState } from 'preact/hooks';
import { getStatus, setStatus } from './status';
import * as db from './idb';
import type { DriveRec, DriveSummary } from './idb';
import { motionState, onMotionSample } from './sensors';
import { gpsProblem, gpsState, onGpsFix } from './gps';
import { getDeviceName } from './device';
import { autoUploadOnStop } from './uploader';

export const APP_VERSION = '0.1.0';
export const CHUNK_MS = 60_000;
export const FLUSH_MS = 5_000;
export const CLOCK_PAIR_MS = 10_000;
export const PRIVACY_TRIM_M = 300;

// ---------- shapes ----------
export interface ImuCols {
  t_mono_ms: number[]; ax: number[]; ay: number[]; az: number[];
  lax: (number | null)[]; lay: (number | null)[]; laz: (number | null)[];
  gx: (number | null)[]; gy: (number | null)[]; gz: (number | null)[];
  interval_ms: (number | null)[];
}
export interface GpsCols {
  t_epoch_ms: number[]; t_recv_mono_ms: number[];
  lat: (number | null)[]; lon: (number | null)[]; acc_m: (number | null)[];
  speed_mps: (number | null)[]; heading_deg: (number | null)[];
}
export interface Columns { imu: ImuCols; gps: GpsCols }

export interface ChunkJson {
  schema: 'sba.chunk/1';
  drive_id: string;
  seq: number;
  t0_mono_ms: number;
  t1_mono_ms: number;
  imu: ImuCols;
  gps: GpsCols;
  /** Set on every chunk once the SPEC §3.5 trim has been applied, so a second Finalise never trims again. */
  privacy_trimmed?: boolean;
}

export interface ImuSample {
  t: number; ax: number; ay: number; az: number;
  lax: number | null; lay: number | null; laz: number | null;
  gx: number | null; gy: number | null; gz: number | null;
  interval: number | null;
}
export interface GpsFix {
  t_epoch_ms: number; t_recv_mono_ms: number; lat: number; lon: number; acc_m: number | null;
  speed_mps: number | null; heading_deg: number | null;
}

// breaker / pothole = one tap at the spot; road_good / road_bad start a stretch that lasts until the next road_* label
// (road_end closes it; Stop adds road_end if a stretch is open). rating = the old 1/2/3 pad.
export type LabelType = 'breaker' | 'rating' | 'pothole' | 'road_good' | 'road_bad' | 'road_end';
export type VehicleClass = 'car' | 'auto' | 'two_wheeler' | 'bus';
export type Mount = 'rigid' | 'seat' | 'hand' | 'unknown';
/** Which phase the drive was recorded in: survey = /record (labels), map = /live, warn = /drive (CONTRACTS §1). */
export type Stage = 'survey' | 'map' | 'warn';
export interface PassengerLabel { t_mono_ms: number; type: LabelType; value?: number; lat?: number; lon?: number }

export interface DriveJson {
  schema: 'sba.drive/1';
  drive_id: string;
  device_id: string;
  /** Optional (old drives lack it; the server then infers survey if it has labels, else map). */
  stage?: Stage;
  /** The phone's name from Settings (device.ts), null when unset. Optional for old drives. */
  device_name?: string | null;
  source: 'pwa';
  provenance: 'real';
  platform: string;
  app_version: string;
  accel_sign: 1;
  vehicle: { class: VehicleClass; wheelbase_m: number | null; label: string | null };
  mount: Mount;
  started_at: number;
  ended_at: number | null;
  imu_rate_hz_measured: number | null;
  imu_interval_ms_median: number | null;
  clock_pairs: [number, number][];
  n_chunks: number;
  markers: { t_mono_ms: number; type: string; [k: string]: unknown }[];
  privacy_trim_m: number;
  start_on_route: boolean;
  passenger_labels: PassengerLabel[];
  client_log: { t_mono_ms: number; t_epoch_ms: number; type: string; [k: string]: unknown }[];
  status: 'on_phone';
}

// ---------- pure helpers ----------
export function emptyColumns(): Columns {
  return {
    imu: { t_mono_ms: [], ax: [], ay: [], az: [], lax: [], lay: [], laz: [], gx: [], gy: [], gz: [], interval_ms: [] },
    gps: { t_epoch_ms: [], t_recv_mono_ms: [], lat: [], lon: [], acc_m: [], speed_mps: [], heading_deg: [] },
  };
}

const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);

export function pushImu(c: Columns, s: ImuSample) {
  const i = c.imu;
  i.t_mono_ms.push(s.t); i.ax.push(s.ax); i.ay.push(s.ay); i.az.push(s.az);
  i.lax.push(num(s.lax)); i.lay.push(num(s.lay)); i.laz.push(num(s.laz));
  i.gx.push(num(s.gx)); i.gy.push(num(s.gy)); i.gz.push(num(s.gz));
  i.interval_ms.push(num(s.interval));
}

export function pushGps(c: Columns, f: GpsFix) {
  const g = c.gps;
  g.t_epoch_ms.push(f.t_epoch_ms); g.t_recv_mono_ms.push(f.t_recv_mono_ms);
  g.lat.push(f.lat); g.lon.push(f.lon); g.acc_m.push(num(f.acc_m));
  const sp = num(f.speed_mps);
  g.speed_mps.push(sp != null && sp < 0 ? null : sp);
  const hd = num(f.heading_deg);
  g.heading_deg.push(hd != null && hd < 0 ? null : hd);
}

/** Append b onto a (in place). Used to rebuild a chunk from its 5 s blocks. */
export function appendColumns(a: Columns, b: Columns) {
  for (const k of Object.keys(a.imu) as (keyof ImuCols)[]) (a.imu[k] as unknown[]).push(...(b.imu[k] as unknown[]));
  for (const k of Object.keys(a.gps) as (keyof GpsCols)[]) (a.gps[k] as unknown[]).push(...(b.gps[k] as unknown[]));
}

export function buildChunk(driveId: string, seq: number, t0: number, t1: number, cols: Columns): ChunkJson {
  return { schema: 'sba.chunk/1', drive_id: driveId, seq, t0_mono_ms: t0, t1_mono_ms: t1, imu: cols.imu, gps: cols.gps };
}

/** Every column of imu has the same length, and every column of gps has the same length. */
export function chunkArraysEqual(c: { imu: ImuCols; gps: GpsCols }): boolean {
  const li = Object.values(c.imu).map((a) => (a as unknown[]).length);
  const lg = Object.values(c.gps).map((a) => (a as unknown[]).length);
  return li.every((n) => n === li[0]) && lg.every((n) => n === lg[0]);
}

export function chunkFileName(seq: number): string {
  return `chunk-${String(seq).padStart(5, '0')}.json.gz`;
}

export function encodeJson(o: unknown): Uint8Array { return strToU8(JSON.stringify(o)); }
export function decodeJson<T>(u: Uint8Array): T { return JSON.parse(strFromU8(u)) as T; }

/** gzip via CompressionStream('gzip'); fflate gzipSync when CompressionStream is missing or fails. */
export async function gzipBytes(data: Uint8Array): Promise<Uint8Array> {
  if (typeof CompressionStream !== 'undefined' && typeof Response !== 'undefined') {
    try {
      const stream = new Blob([data as BlobPart]).stream().pipeThrough(new CompressionStream('gzip'));
      return new Uint8Array(await new Response(stream).arrayBuffer());
    } catch { /* fall through */ }
  }
  return gzipSync(data, { level: 6 });
}
export function gunzipBytes(data: Uint8Array): Uint8Array { return gunzipSync(data); }

export async function gzipChunk(c: ChunkJson): Promise<Uint8Array> { return gzipBytes(encodeJson(c)); }
export function gunzipChunk(u: Uint8Array): ChunkJson { return decodeJson<ChunkJson>(gunzipBytes(u)); }

export function haversineM(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const R = 6371008.8;
  const r = Math.PI / 180;
  const dLat = (lat2 - lat1) * r;
  const dLon = (lon2 - lon1) * r;
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(a)));
}

/**
 * SPEC §3.5 applied to label positions too: a label's own lat/lon within trimM of the first or last fix is removed
 * (the chunks' fixes are nulled by privacyTrim; a stored label position would otherwise leak the home end).
 * Mutates in place; returns how many labels lost their position.
 */
export function trimLabelPositions(labels: { lat?: number; lon?: number }[], first: [number, number] | null,
  last: [number, number] | null, trimM: number): number {
  if (trimM <= 0 || !first || !last) return 0;
  let n = 0;
  for (const l of labels) {
    if (l.lat == null || l.lon == null) continue;
    if (haversineM(l.lat, l.lon, first[0], first[1]) <= trimM || haversineM(l.lat, l.lon, last[0], last[1]) <= trimM) {
      delete l.lat; delete l.lon; n++;
    }
  }
  return n;
}

/** First and last positioned fix over the chunks, in order. */
export function firstLastFix(chunks: { gps: GpsCols }[]): { first: [number, number] | null; last: [number, number] | null } {
  let first: [number, number] | null = null, last: [number, number] | null = null;
  for (const c of chunks) for (let i = 0; i < c.gps.lat.length; i++) {
    const la = c.gps.lat[i], lo = c.gps.lon[i];
    if (la == null || lo == null) continue;
    if (!first) first = [la, lo];
    last = [la, lo];
  }
  return { first, last };
}

/**
 * SPEC §3.5 privacy trim: null lat/lon of every fix within trimM of the drive's first and last fix.
 * Mutates the chunks in place (arrays keep their length). Returns counts. trimM <= 0 does nothing.
 */
export function privacyTrim(chunks: { gps: GpsCols }[], trimM: number): { trimmed: number; total: number } {
  let total = 0;
  let first: [number, number] | null = null;
  let last: [number, number] | null = null;
  for (const c of chunks) {
    for (let i = 0; i < c.gps.lat.length; i++) {
      const la = c.gps.lat[i], lo = c.gps.lon[i];
      if (la == null || lo == null) continue;
      total++;
      if (!first) first = [la, lo];
      last = [la, lo];
    }
  }
  if (trimM <= 0 || !first || !last) return { trimmed: 0, total };
  let trimmed = 0;
  for (const c of chunks) {
    for (let i = 0; i < c.gps.lat.length; i++) {
      const la = c.gps.lat[i], lo = c.gps.lon[i];
      if (la == null || lo == null) continue;
      if (haversineM(la, lo, first[0], first[1]) <= trimM || haversineM(la, lo, last[0], last[1]) <= trimM) {
        c.gps.lat[i] = null; c.gps.lon[i] = null; trimmed++;
      }
    }
  }
  return { trimmed, total };
}

export function median(xs: number[]): number | null {
  const a = xs.filter((x) => Number.isFinite(x)).sort((p, q) => p - q);
  if (!a.length) return null;
  const m = a.length >> 1;
  return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2;
}

/** Median Δt of consecutive timestamps (ignoring gaps > maxGapMs) and the rate 1000/median. */
export function rateFromTimes(ts: number[], maxGapMs = 1000): { hz: number | null; intervalMs: number | null } {
  const d: number[] = [];
  for (let i = 1; i < ts.length; i++) {
    const dt = ts[i] - ts[i - 1];
    if (dt > 0 && dt <= maxGapMs) d.push(dt);
  }
  const m = median(d);
  return { hz: m ? 1000 / m : null, intervalMs: m };
}

/** Histogram of Δt in 0.1 ms bins up to 1000 ms: an exact-enough median over a long drive in fixed memory. */
export class DeltaHist {
  bins = new Uint32Array(10001);
  n = 0;
  add(dt: number) {
    if (!(dt > 0) || dt > 1000) return;
    this.bins[Math.round(dt * 10)]++;
    this.n++;
  }
  median(): number | null {
    if (!this.n) return null;
    const half = this.n / 2;
    let acc = 0;
    for (let i = 0; i < this.bins.length; i++) {
      acc += this.bins[i];
      if (acc >= half) return i / 10;
    }
    return null;
  }
}

export function platformFromUA(ua: string): string {
  const ios = /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && /Mobile/.test(ua));
  const android = /Android/.test(ua);
  const os = ios ? 'ios' : android ? 'android' : /Mac OS X/.test(ua) ? 'macos' : /Windows/.test(ua) ? 'windows' : /Linux/.test(ua) ? 'linux' : 'other';
  let br = 'other';
  if (/CriOS|Chrome\//.test(ua) && !/Edg/.test(ua)) br = 'chrome';
  if (/FxiOS|Firefox\//.test(ua)) br = 'firefox';
  if (/Edg/.test(ua)) br = 'edge';
  if (/SamsungBrowser/.test(ua)) br = 'samsung';
  if (br === 'other' && /Safari\//.test(ua)) br = 'safari';
  if (ios && br === 'other') br = 'webkit';
  return `${os}-${br}`;
}

export function randomHex(nBytes: number): string {
  const b = new Uint8Array(nBytes);
  globalThis.crypto.getRandomValues(b);
  return Array.from(b, (x) => x.toString(16).padStart(2, '0')).join('');
}

export function deviceId(): string {
  const KEY = 'sba.device_id';
  try {
    const v = localStorage.getItem(KEY);
    if (v && /^d_[0-9a-f]+$/.test(v)) return v;
    const n = `d_${randomHex(8)}`;
    localStorage.setItem(KEY, n);
    return n;
  } catch {
    return `d_${randomHex(8)}`; // private mode: random per drive, still no name or number
  }
}

/** Distance along accepted fixes (accuracy <= 30 m, SPEC §8.3), before any trim. */
export class DistanceMeter {
  m = 0;
  private last: [number, number] | null = null;
  add(lat: number, lon: number, acc: number | null) {
    if (acc != null && acc > 30) return;
    if (this.last) {
      const d = haversineM(this.last[0], this.last[1], lat, lon);
      if (d < 2000) this.m += d; // a jump this big between fixes is a glitch, not driving
    }
    this.last = [lat, lon];
  }
}

// =====================================================================================================
// The Recorder singleton (browser only). Lives for the whole page, so navigating away from /record keeps it running.
// =====================================================================================================

export interface StartOpts { vehicle: VehicleClass; mount: Mount; startOnRoute: boolean; stage?: Stage }

/** One passenger label; value and lat/lon only when given (finite), so old-style labels stay byte-identical. */
export function makeLabel(t: number, type: LabelType, value?: number, pos?: { lat: number; lon: number } | null): PassengerLabel {
  const l: PassengerLabel = { t_mono_ms: t, type };
  if (value != null) l.value = value;
  if (pos && Number.isFinite(pos.lat) && Number.isFinite(pos.lon)) { l.lat = pos.lat; l.lon = pos.lon; }
  return l;
}

/** The new drive.json at Start (pure; the Recorder passes the ids). Field order is the drive.json order. */
export function buildDriveJson(opts: StartOpts, now: number, mono: number,
  ids: { deviceId: string; deviceName: string | null; platform: string }): DriveJson {
  return {
    schema: 'sba.drive/1',
    drive_id: ulid(now),
    device_id: ids.deviceId,
    stage: opts.stage ?? 'survey',
    device_name: ids.deviceName,
    source: 'pwa',
    provenance: 'real',
    platform: ids.platform,
    app_version: APP_VERSION,
    accel_sign: 1,
    vehicle: { class: opts.vehicle, wheelbase_m: null, label: null },
    mount: opts.mount,
    started_at: now,
    ended_at: null,
    imu_rate_hz_measured: null,
    imu_interval_ms_median: null,
    clock_pairs: [[now, mono]],
    n_chunks: 0,
    markers: [],
    privacy_trim_m: opts.startOnRoute ? 0 : PRIVACY_TRIM_M,
    start_on_route: opts.startOnRoute,
    passenger_labels: [],
    client_log: [],
    status: 'on_phone',
  };
}

export interface GapInfo { gap_ms: number; at_epoch_ms: number }

class Recorder {
  active = false;
  stopping = false;
  drive: DriveJson | null = null;
  startedMono = 0;
  samples = 0;
  gpsFixes = 0;
  savedChunks = 0;
  bytes = 0;
  lastGap: GapInfo | null = null;
  lastError: string | null = null;
  dist = new DistanceMeter();

  private seq = 0;
  private t0 = 0;
  private part = 0;
  private chunkCols = emptyColumns();
  private pending = emptyColumns();
  private q: Promise<void> = Promise.resolve();
  private timers: ReturnType<typeof setInterval>[] = [];
  private unsubs: (() => void)[] = [];
  private hiddenAt: { epoch: number; mono: number } | null = null;
  private lastWake: string | null = null;
  private lastClock: string | null = null;
  private lastGpsProblem = 'ok';
  private subs = new Set<() => void>();

  subscribe(f: () => void) { this.subs.add(f); return () => { this.subs.delete(f); }; }
  private emit() { this.subs.forEach((f) => f()); }

  /** Synchronous: the drive exists and samples are captured from this moment. */
  start(opts: StartOpts): DriveJson {
    if (this.active && this.drive) return this.drive;
    const now = Date.now();
    const mono = performance.now();
    this.drive = buildDriveJson(opts, now, mono, {
      deviceId: deviceId(), deviceName: getDeviceName(),
      platform: platformFromUA(typeof navigator !== 'undefined' ? navigator.userAgent : ''),
    });
    this.active = true;
    this.stopping = false;
    this.startedMono = mono;
    this.seq = 0; this.t0 = mono; this.part = 0;
    this.chunkCols = emptyColumns(); this.pending = emptyColumns();
    this.samples = 0; this.gpsFixes = 0; this.savedChunks = 0; this.bytes = 0;
    this.lastGap = null; this.lastError = null; this.dist = new DistanceMeter();
    this.lastWake = null; this.lastClock = null; this.lastGpsProblem = 'ok';
    this.unsubs.push(onMotionSample((s) => this.onImu(s)));
    this.unsubs.push(onGpsFix((f) => this.onGps(f)));
    this.timers.push(setInterval(() => this.flush(), FLUSH_MS));
    this.timers.push(setInterval(() => this.clockPair(), CLOCK_PAIR_MS));
    document.addEventListener('visibilitychange', this.onVis);
    window.addEventListener('pagehide', this.onPageHide);
    window.addEventListener('beforeunload', this.onBeforeUnload);
    document.addEventListener('click', this.onDocClick, true);
    document.documentElement.classList.add('sba-recording'); // CSS: no pull-to-refresh while recording
    setStatus({ recording: true, queuedChunks: 0 });
    this.enqueue(() => this.saveMeta());
    this.emit();
    return this.drive;
  }

  log(type: string, extra: Record<string, unknown> = {}) {
    if (!this.drive) return;
    this.drive.client_log.push({ t_mono_ms: performance.now(), t_epoch_ms: Date.now(), type, ...extra });
  }

  addMarker(type: string, extra: Record<string, unknown> = {}): number {
    const t = performance.now();
    this.drive?.markers.push({ t_mono_ms: t, type, ...extra });
    this.enqueue(() => this.saveMeta());
    this.emit();
    return t;
  }
  updateLastMarker(extra: Record<string, unknown>) {
    const m = this.drive?.markers[this.drive.markers.length - 1];
    if (m) Object.assign(m, extra);
    this.enqueue(() => this.saveMeta());
  }

  addLabel(type: LabelType, value?: number, pos?: { lat: number; lon: number } | null) {
    if (!this.drive) return;
    const l = makeLabel(performance.now(), type, value, pos);
    this.drive.passenger_labels.push(l);
    this.enqueue(() => this.saveMeta());
    this.emit();
  }
  undoLabel(): PassengerLabel | undefined {
    const l = this.drive?.passenger_labels.pop();
    if (l) { this.log('label_undo', { label_t_mono_ms: l.t_mono_ms, label_type: l.type }); this.enqueue(() => this.saveMeta()); }
    this.emit();
    return l;
  }

  private onImu(s: ImuSample) {
    if (!this.active) return;
    if (s.t >= this.t0 + CHUNK_MS) this.roll(s.t);
    pushImu(this.chunkCols, s);
    pushImu(this.pending, s);
    this.samples++;
  }

  private onGps(f: GpsFix) {
    if (!this.active) return;
    if (f.t_recv_mono_ms >= this.t0 + CHUNK_MS) this.roll(f.t_recv_mono_ms);
    pushGps(this.chunkCols, f);
    pushGps(this.pending, f);
    this.gpsFixes++;
    this.dist.add(f.lat, f.lon, f.acc_m);
  }

  /** Close the current chunk at its 60 s boundary; the next one starts there (or at t after a long gap). */
  private roll(t: number) {
    const t1 = this.t0 + CHUNK_MS;
    const closing = buildChunk(this.drive!.drive_id, this.seq, this.t0, t1, this.chunkCols);
    this.chunkCols = emptyColumns();
    this.pending = emptyColumns();
    this.part = 0;
    this.seq++;
    this.t0 = t < t1 + CHUNK_MS ? t1 : t;
    this.enqueue(() => this.saveChunk(closing));
  }

  private async saveChunk(c: ChunkJson) {
    const gz = await gzipChunk(c);
    await db.putChunkDropBlocks({ drive_id: c.drive_id, seq: c.seq, gz, n_imu: c.imu.t_mono_ms.length, n_gps: c.gps.lat.length });
    this.savedChunks++;
    this.bytes += gz.byteLength;
    if (this.drive) this.drive.n_chunks = Math.max(this.drive.n_chunks, c.seq + 1);
    setStatus({ queuedChunks: this.savedChunks });
    await this.saveMeta();
    this.emit();
  }

  private async saveMeta(state: DriveRec['local_state'] = 'recording', summary?: DriveSummary) {
    if (!this.drive) return;
    await db.putDrive({
      drive_id: this.drive.drive_id,
      drive: JSON.parse(JSON.stringify(this.drive)),
      local_state: state,
      updated_at: Date.now(),
      bytes: this.bytes,
      ...(summary ? { summary } : {}),
    });
  }

  private enqueue(op: () => Promise<void>) {
    this.q = this.q.then(op).catch((e) => {
      this.lastError = String(e?.message ?? e);
      console.error('recorder write failed', e);
      this.log('write_error', { error: this.lastError });
      this.emit();
    });
  }

  /** Every 5 s: append the samples since the last flush as one block, and save the metadata. */
  flush() {
    if (!this.active || !this.drive) return;
    const now = performance.now();
    // No samples for a whole chunk (motion stopped): still close chunks on time so GPS keeps flowing into them.
    if (now >= this.t0 + CHUNK_MS + 1000 && !document.hidden) this.roll(now);
    const ws = getStatus().wakeLock;
    if (ws !== this.lastWake) { this.log('wake_lock', { state: ws }); this.lastWake = ws; }
    const gp = gpsProblem(gpsState, now)?.kind ?? 'ok';
    if (gp !== this.lastGpsProblem) { this.log('gps_problem', { kind: gp, acc_m: gpsState.last?.acc_m ?? null, error: gpsState.error?.code ?? null }); this.lastGpsProblem = gp; }
    if (motionState.clock && motionState.clock !== this.lastClock) { this.log('imu_clock', { source: motionState.clock }); this.lastClock = motionState.clock; }
    if (this.pending.imu.t_mono_ms.length || this.pending.gps.t_epoch_ms.length) {
      const b: db.BlockRec = { drive_id: this.drive.drive_id, seq: this.seq, part: this.part++, t0_mono_ms: this.t0, data: this.pending };
      this.pending = emptyColumns();
      this.enqueue(() => db.putBlock(b));
    }
    this.enqueue(() => this.saveMeta());
    this.emit();
  }

  private clockPair() {
    if (this.drive) this.drive.clock_pairs.push([Date.now(), performance.now()]);
  }

  private onVis = () => {
    if (!this.active) return;
    if (document.visibilityState === 'hidden') {
      this.hiddenAt = { epoch: Date.now(), mono: performance.now() };
      this.clockPair(); // closes the clock segment before a possible suspension (sba/core/detect/clocks.py)
      this.flush();
    } else if (this.hiddenAt) {
      // Measured with Date.now(): the monotonic clock may not tick while the page is suspended.
      const gap = Date.now() - this.hiddenAt.epoch;
      this.log('page_hidden', { gap_ms: gap, hidden_at_mono_ms: this.hiddenAt.mono, hidden_at_epoch_ms: this.hiddenAt.epoch });
      this.clockPair();
      this.hiddenAt = null;
      if (gap >= 1000) this.lastGap = { gap_ms: gap, at_epoch_ms: Date.now() };
      this.enqueue(() => this.saveMeta());
      this.emit();
    }
  };
  private onPageHide = () => { if (this.active) this.flush(); };
  private onBeforeUnload = (e: BeforeUnloadEvent) => {
    if (!this.active && !this.stopping) return;
    if (this.active) this.flush();
    e.preventDefault();
    e.returnValue = ''; // "Leave site?" where the browser supports it
  };
  /**
   * While recording, every same-origin link navigates in-page (pushState, like app.tsx navigate()), so a tap on a
   * plain <a href> anywhere in the app can never reload the page and orphan the drive.
   */
  private onDocClick = (e: MouseEvent) => {
    if ((!this.active && !this.stopping) || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const a = (e.target as Element | null)?.closest?.('a');
    if (!a || a.hasAttribute('download') || (a.target && a.target !== '_self')) return;
    let url: URL;
    try { url = new URL(a.href, location.href); } catch { return; }
    if (url.origin !== location.origin || !url.pathname.startsWith('/')) return;
    e.preventDefault();
    history.pushState(null, '', url.pathname + url.search + url.hash);
    window.dispatchEvent(new PopStateEvent('popstate'));
  };

  /** Stop: close the last chunk, then finalise (trim, rate, n_chunks) and save drive.json. */
  async stop(): Promise<DriveRec | undefined> {
    if (!this.active || !this.drive) return undefined;
    this.stopping = true;
    this.emit();
    const now = performance.now();
    this.clockPair();
    const drive = this.drive;
    drive.ended_at = Date.now();
    this.timers.forEach(clearInterval); this.timers = [];
    this.unsubs.forEach((f) => f()); this.unsubs = [];
    document.removeEventListener('visibilitychange', this.onVis);
    window.removeEventListener('pagehide', this.onPageHide);
    // The leave-page and link guards stay on until the drive is saved (third overnight review): a reload during
    // "Saving…" used to kill the save half-way.
    document.documentElement.classList.remove('sba-recording');
    const last = buildChunk(drive.drive_id, this.seq, this.t0, Math.max(now, this.t0), this.chunkCols);
    const hasData = last.imu.t_mono_ms.length > 0 || last.gps.t_epoch_ms.length > 0;
    if (hasData || this.seq === 0) this.enqueue(() => this.saveChunk(last));
    this.active = false;
    await this.q;
    let rec: DriveRec | undefined;
    try {
      rec = await finalizeDrive(drive.drive_id, drive);
    } catch (e) {
      this.lastError = `finalise failed: ${String((e as Error)?.message ?? e)}`;
      console.error(e);
    }
    window.removeEventListener('beforeunload', this.onBeforeUnload);
    document.removeEventListener('click', this.onDocClick, true);
    setStatus({ recording: false });
    this.stopping = false;
    this.emit();
    // Logged in: upload this drive in the background (offline: queued, sent on the `online` event). Never on a failed
    // finalise: that drive stays "interrupted" for the Finalise button.
    if (rec) void autoUploadOnStop(rec.drive_id, { nChunks: rec.drive.n_chunks }).catch((e) => console.error('auto upload', e));
    return rec;
  }
}

export const recorder = new Recorder();

export function useRecorder(): Recorder {
  const [, tick] = useState(0);
  useEffect(() => {
    const f = () => tick((n) => n + 1);
    const un = recorder.subscribe(f);
    const id = setInterval(f, 1000);
    return () => { un(); clearInterval(id); };
  }, []);
  return recorder;
}

/** Is this drive the one being recorded right now in this page? */
export function isLive(driveId: string): boolean {
  return recorder.active && recorder.drive?.drive_id === driveId;
}

/**
 * Finalise a stored drive (normal Stop, or recovery of an interrupted one): turn leftover 5 s blocks into chunks,
 * make seq contiguous, apply the privacy trim, measure the rate, and save drive.json with status on_phone.
 * Errors in the trim never lose the drive: the untrimmed chunks stay stored and the error goes to client_log.
 */
export async function finalizeDrive(driveId: string, live?: DriveJson): Promise<DriveRec> {
  const rec = await db.getDrive(driveId);
  const drive: DriveJson = live ?? rec?.drive ?? (() => { throw new Error(`drive ${driveId} not found`); })();
  const log = (type: string, extra: Record<string, unknown> = {}) =>
    drive.client_log.push({ t_mono_ms: typeof performance !== 'undefined' ? performance.now() : 0, t_epoch_ms: Date.now(), type, ...extra });

  // 1. Leftover blocks (crash before a chunk closed) become chunks.
  const stored = await db.getChunks(driveId);
  const have = new Set(stored.map((c) => c.seq));
  const blocks = await db.getBlocks(driveId);
  const bySeq = new Map<number, db.BlockRec[]>();
  for (const b of blocks) if (!have.has(b.seq)) (bySeq.get(b.seq) ?? bySeq.set(b.seq, []).get(b.seq)!).push(b);
  for (const [seq, bs] of bySeq) {
    const cols = emptyColumns();
    for (const b of bs) appendColumns(cols, b.data);
    const ts = cols.imu.t_mono_ms;
    const t1 = ts.length ? ts[ts.length - 1] : bs[0].t0_mono_ms;
    const c = buildChunk(driveId, seq, bs[0].t0_mono_ms, Math.max(t1, bs[0].t0_mono_ms), cols);
    const gz = await gzipChunk(c);
    await db.putChunkDropBlocks({ drive_id: driveId, seq, gz, n_imu: ts.length, n_gps: c.gps.lat.length });
    log('recovered_blocks', { seq, parts: bs.length, n_imu: ts.length });
  }
  // An interrupted drive ends at its last write.
  if (!live) drive.ended_at = drive.ended_at ?? rec?.updated_at ?? Date.now();

  // 2. Pass over all chunks: stats, gps copy for the trim, seq contiguity.
  const all = await db.getChunks(driveId);
  const hist = new DeltaHist();
  const dist = new DistanceMeter();
  let samples = 0, fixes = 0, lastT = -Infinity;
  const gpsCopies: { gps: GpsCols }[] = [];
  const nullsBefore: number[] = [];
  for (const c of all) {
    const j = gunzipChunk(c.gz);
    for (const t of j.imu.t_mono_ms) { hist.add(t - lastT); lastT = t; }
    samples += j.imu.t_mono_ms.length;
    for (let i = 0; i < j.gps.lat.length; i++) {
      const la = j.gps.lat[i], lo = j.gps.lon[i];
      if (la != null && lo != null) { fixes++; dist.add(la, lo, j.gps.acc_m[i]); }
    }
    gpsCopies.push({ gps: { ...j.gps, lat: [...j.gps.lat], lon: [...j.gps.lon] } });
    nullsBefore.push(j.gps.lat.filter((v) => v == null).length);
  }

  // 3. Privacy trim (SPEC §3.5) and seq renumbering, applied ONCE and written in ONE transaction.
  // Third overnight review: the old code deleted the chunks in one transaction and rewrote them in a second, so a
  // failure in between (storage full, tab killed) lost the whole drive; and a second Finalise trimmed another 300 m.
  // Now: every rewritten chunk is gzipped first, then delete + put happen in a single readwrite transaction (all or
  // nothing), every chunk carries `privacy_trimmed` once trimmed, and any failure is rethrown, so the drive stays
  // "interrupted" with its original chunks and Finalise can simply be tried again.
  let trim = { trimmed: 0, total: fixes };
  const parsed = all.map((c) => gunzipChunk(c.gz));
  const alreadyTrimmed = parsed.some((j) => j.privacy_trimmed === true);
  const doTrim = drive.privacy_trim_m > 0 && !alreadyTrimmed;
  const renumber = all.some((c, i) => c.seq !== i);
  if (doTrim) {
    const ends = firstLastFix(gpsCopies);
    trim = privacyTrim(gpsCopies, drive.privacy_trim_m);
    const nl = trimLabelPositions(drive.passenger_labels, ends.first, ends.last, drive.privacy_trim_m);
    if (nl) log('label_position_trim', { n: nl });
    // live events, crash markers and any other log entry carrying a position get the same trim
    const positioned = drive.client_log.filter((e) => typeof e.lat === 'number' && typeof e.lon === 'number') as { lat?: number; lon?: number }[];
    const ne = trimLabelPositions(positioned, ends.first, ends.last, drive.privacy_trim_m);
    if (ne) log('log_position_trim', { n: ne });
  }
  if (doTrim || renumber) {
    const recs: db.ChunkRec[] = [];
    for (let i = 0; i < all.length; i++) {
      const j = parsed[i];
      if (doTrim) {
        j.gps.lat = gpsCopies[i].gps.lat;
        j.gps.lon = gpsCopies[i].gps.lon;
        j.privacy_trimmed = true;
      }
      j.seq = i;
      const gz = await gzipChunk(j);
      recs.push({ drive_id: driveId, seq: i, gz, n_imu: j.imu.t_mono_ms.length, n_gps: j.gps.lat.length });
    }
    try {
      await db.tx(['chunks'], 'readwrite', (t) => {
        const st = t.objectStore('chunks');
        st.delete(db.driveRange(driveId));
        for (const r of recs) st.put(r);
      });
    } catch (e) {
      log('finalise_write_failed', { error: String((e as Error)?.message ?? e) });
      throw e;
    }
    if (renumber) log('renumbered_chunks', { n: all.length });
    if (doTrim) log('privacy_trim', { trim_m: drive.privacy_trim_m, trimmed: trim.trimmed, total: trim.total });
  } else if (alreadyTrimmed) {
    log('privacy_trim_skipped', { reason: 'already applied' });
    // The chunks were trimmed by an earlier Finalise whose drive.json save may not have landed: the fix ends are gone,
    // so drop every label position (the server falls back to the nearest fix within 3 s).
    let nl = 0;
    if (drive.privacy_trim_m > 0) for (const l of drive.passenger_labels) if (l.lat != null || l.lon != null) { delete l.lat; delete l.lon; nl++; }
    if (nl) log('label_position_trim', { n: nl, reason: 'chunks already trimmed' });
  }

  // 4. drive.json
  const med = hist.median();
  drive.imu_interval_ms_median = med;
  drive.imu_rate_hz_measured = med ? Math.round((1000 / med) * 100) / 100 : null;
  drive.n_chunks = all.length;
  drive.ended_at = drive.ended_at ?? Date.now();
  drive.status = 'on_phone';
  const final = await db.getChunks(driveId);
  const bytes = final.reduce((s, c) => s + c.gz.byteLength, 0);
  const summary: DriveSummary = {
    minutes: (drive.ended_at - drive.started_at) / 60000,
    km: dist.m / 1000,
    hz: drive.imu_rate_hz_measured,
    samples,
    gps_fixes: fixes,
    gps_trimmed: trim.trimmed,
    labels: drive.passenger_labels.length,
    chunks: all.length,
  };
  const out: DriveRec = {
    drive_id: driveId, drive: JSON.parse(JSON.stringify(drive)), local_state: 'done', updated_at: Date.now(), bytes, summary,
  };
  await db.putDrive(out);
  return out;
}
