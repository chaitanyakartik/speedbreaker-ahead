// Export drive (SPEC §6.8, CONTRACTS §2): <drive_id>.sba.zip with drive.json + chunk-00000.json.gz ... at the root.
import { zipSync, type Zippable } from 'fflate';
import { chunkFileName, encodeJson, type DriveJson } from './recorder';
import { getChunks, getDrive } from './idb';

/** Pure: the zip bytes for a drive. Chunks are already gzipped, so they are stored (level 0). */
export function zipDrive(drive: DriveJson, chunks: { seq: number; gz: Uint8Array }[]): Uint8Array {
  const files: Zippable = { 'drive.json': [encodeJson(drive), { level: 6 }] };
  for (const c of [...chunks].sort((a, b) => a.seq - b.seq)) files[chunkFileName(c.seq)] = [c.gz, { level: 0 }];
  return zipSync(files);
}

export function zipName(driveId: string): string { return `${driveId}.sba.zip`; }

/** Build the export from IndexedDB. The drive must be finalised (Stop, or Finalise in My drives). */
export async function buildZip(driveId: string): Promise<Uint8Array> {
  const rec = await getDrive(driveId);
  if (!rec) throw new Error(`Drive ${driveId} not found on this phone`);
  if (rec.local_state !== 'done') throw new Error('This drive is not finalised yet. Tap Finalise first.');
  const chunks = await getChunks(driveId);
  if (chunks.length !== rec.drive.n_chunks) {
    throw new Error(`Drive has ${chunks.length} chunks stored but drive.json says ${rec.drive.n_chunks}`);
  }
  return zipDrive(rec.drive, chunks);
}

/** An object URL for the zip; keep it and let a fresh tap download it (iOS ignores a click long after a tap). */
export function zipObjectUrl(bytes: Uint8Array): string {
  return URL.createObjectURL(new Blob([bytes as BlobPart], { type: 'application/zip' }));
}

export function triggerDownload(url: string, name: string) {
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.rel = 'noopener';
  document.body.appendChild(a);
  a.click();
  a.remove();
}

/** Build and download in one go (works on desktop and Android; on iOS the page offers a second tap if needed). */
export async function exportDrive(driveId: string): Promise<{ url: string; name: string; bytes: number }> {
  const bytes = await buildZip(driveId);
  const url = zipObjectUrl(bytes);
  const name = zipName(driveId);
  triggerDownload(url, name);
  return { url, name, bytes: bytes.byteLength };
}
