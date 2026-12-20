// Tiny promise wrapper over IndexedDB for the recorder (STACK-LOCAL §3.1).
// Stores:
//   drives  keyPath drive_id           one record per drive (drive.json + local state)
//   chunks  keyPath [drive_id, seq]    finished 60 s chunks, gzipped bytes (Uint8Array, never Blob)
//   blocks  keyPath [drive_id, seq, part]  append-only 5 s flushes of the chunk in progress (crash safety)
import type { DriveJson } from './recorder';

export const DB_NAME = 'sba';
export const DB_VERSION = 1;

export interface DriveRec {
  drive_id: string;
  drive: DriveJson;
  local_state: 'recording' | 'done';
  updated_at: number; // epoch ms of the last write
  bytes: number;      // sum of stored chunk sizes
  summary?: DriveSummary;
}

export interface DriveSummary {
  minutes: number;
  km: number;
  hz: number | null;
  samples: number;
  gps_fixes: number;
  gps_trimmed: number;
  labels: number;
  chunks: number;
}

export interface ChunkRec {
  drive_id: string;
  seq: number;
  gz: Uint8Array;
  n_imu: number;
  n_gps: number;
}

export interface BlockRec {
  drive_id: string;
  seq: number;
  part: number;
  t0_mono_ms: number;
  data: import('./recorder').Columns;
}

let dbp: Promise<IDBDatabase> | null = null;

export function openDb(): Promise<IDBDatabase> {
  if (dbp) return dbp;
  dbp = new Promise<IDBDatabase>((resolve, reject) => {
    if (typeof indexedDB === 'undefined') { reject(new Error('IndexedDB is not available in this browser')); return; }
    const req = indexedDB.open(DB_NAME, DB_VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains('drives')) db.createObjectStore('drives', { keyPath: 'drive_id' });
      if (!db.objectStoreNames.contains('chunks')) db.createObjectStore('chunks', { keyPath: ['drive_id', 'seq'] });
      if (!db.objectStoreNames.contains('blocks')) db.createObjectStore('blocks', { keyPath: ['drive_id', 'seq', 'part'] });
    };
    req.onsuccess = () => {
      const db = req.result;
      db.onversionchange = () => { db.close(); dbp = null; };
      resolve(db);
    };
    req.onerror = () => { dbp = null; reject(req.error); };
    req.onblocked = () => { /* another tab holds an old version; wait */ };
  });
  return dbp;
}

type StoreName = 'drives' | 'chunks' | 'blocks';

function reqP<T>(r: IDBRequest<T>): Promise<T> {
  return new Promise((res, rej) => { r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error); });
}

/** Run fn inside one transaction; resolves when the transaction commits. */
export async function tx<T>(stores: StoreName[], mode: IDBTransactionMode, fn: (t: IDBTransaction) => T | Promise<T>): Promise<T> {
  const db = await openDb();
  const t = db.transaction(stores, mode);
  const done = new Promise<void>((res, rej) => {
    t.oncomplete = () => res();
    t.onerror = () => rej(t.error);
    t.onabort = () => rej(t.error ?? new Error('transaction aborted'));
  });
  const out = await fn(t);
  await done;
  return out;
}

export function driveRange(driveId: string): IDBKeyRange {
  return IDBKeyRange.bound([driveId], [driveId, []]);
}

export async function getDrive(id: string): Promise<DriveRec | undefined> {
  return tx(['drives'], 'readonly', (t) => reqP(t.objectStore('drives').get(id)));
}
export async function putDrive(rec: DriveRec): Promise<void> {
  await tx(['drives'], 'readwrite', (t) => { t.objectStore('drives').put(rec); });
}
export async function listDrives(): Promise<DriveRec[]> {
  const all = await tx(['drives'], 'readonly', (t) => reqP(t.objectStore('drives').getAll()));
  return (all as DriveRec[]).sort((a, b) => (b.drive.started_at ?? 0) - (a.drive.started_at ?? 0));
}
export async function getChunks(driveId: string): Promise<ChunkRec[]> {
  const all = await tx(['chunks'], 'readonly', (t) => reqP(t.objectStore('chunks').getAll(driveRange(driveId))));
  return (all as ChunkRec[]).sort((a, b) => a.seq - b.seq);
}
export async function getBlocks(driveId: string): Promise<BlockRec[]> {
  const all = await tx(['blocks'], 'readonly', (t) => reqP(t.objectStore('blocks').getAll(driveRange(driveId))));
  return (all as BlockRec[]).sort((a, b) => a.seq - b.seq || a.part - b.part);
}
export async function putBlock(b: BlockRec): Promise<void> {
  await tx(['blocks'], 'readwrite', (t) => { t.objectStore('blocks').put(b); });
}
/** Store a finished chunk and delete its blocks in one transaction. */
export async function putChunkDropBlocks(c: ChunkRec): Promise<void> {
  await tx(['chunks', 'blocks'], 'readwrite', (t) => {
    t.objectStore('chunks').put(c);
    t.objectStore('blocks').delete(IDBKeyRange.bound([c.drive_id, c.seq], [c.drive_id, c.seq, []]));
  });
}
export async function putChunks(cs: ChunkRec[]): Promise<void> {
  await tx(['chunks'], 'readwrite', (t) => { for (const c of cs) t.objectStore('chunks').put(c); });
}
export async function deleteDrive(driveId: string): Promise<void> {
  await tx(['drives', 'chunks', 'blocks'], 'readwrite', (t) => {
    t.objectStore('drives').delete(driveId);
    t.objectStore('chunks').delete(driveRange(driveId));
    t.objectStore('blocks').delete(driveRange(driveId));
  });
}
