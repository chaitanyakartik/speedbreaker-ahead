// /drives: My drives (SPEC §6.8). Every drive in IndexedDB, with Export drive (.sba.zip), Upload and Delete.
// A drive left in "recording" state by a crash or a closed tab shows as "interrupted": Finalise, then Export.
// Upload (lib/uploader.ts) is the second path; Export + AirDrop stays the documented one, so Export comes first.
import { useEffect, useState } from 'preact/hooks';
import { deleteDrive, listDrives, type DriveRec } from '../lib/idb';
import {
  canUpload, forgetUpload, getAuto, getPasscode, isUploading, retryLabel, setAuto, setPasscode, startUpload, stateLabel,
  subscribeUploads, summaryLabel, uploadStore, type UploadRec,
} from '../lib/uploader';
import { finalizeDrive, isLive, useRecorder } from '../lib/recorder';
import { buildZip, triggerDownload, zipName, zipObjectUrl } from '../lib/exportzip';
import { controlsLocked, useStatus } from '../lib/status';

export function fmtBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}
export function fmtDur(ms: number): string {
  if (!(ms >= 0)) return '—';
  const s = Math.floor(ms / 1000);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
  return h ? `${h}:${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}` : `${m}:${String(r).padStart(2, '0')}`;
}

/**
 * Export drive: first tap builds the zip and tries to download it. Because iOS can ignore a download started after
 * an await, the panel then offers a plain "Save file" link and, where the browser can share files, "Share / AirDrop".
 */
export function ExportPanel({ driveId, disabled }: { driveId: string; disabled?: boolean }) {
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState<{ url: string; file: File | null; size: number } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const name = zipName(driveId);
  useEffect(() => () => { if (ready) URL.revokeObjectURL(ready.url); }, [ready]);
  const build = async () => {
    setBusy(true); setErr(null);
    try {
      const bytes = await buildZip(driveId);
      const url = zipObjectUrl(bytes);
      let file: File | null = null;
      try { file = new File([bytes as BlobPart], name, { type: 'application/zip' }); } catch { /* old Safari */ }
      setReady({ url, file, size: bytes.byteLength });
      try { triggerDownload(url, name); } catch { /* the Save file link below still works */ }
    } catch (e) {
      setErr(String((e as Error)?.message ?? e));
    } finally {
      setBusy(false);
    }
  };
  const nav = navigator as unknown as { canShare?: (d: { files: File[] }) => boolean; share?: (d: { files: File[]; title?: string }) => Promise<void> };
  const canShare = !!(ready?.file && nav.canShare && nav.share && nav.canShare({ files: [ready.file] }));
  return (
    <div class="export">
      <button type="button" class="primary bigbtn" disabled={busy || disabled} onClick={build} data-testid="export">
        {busy ? 'Building zip…' : ready ? 'Export drive again' : 'Export drive'}
      </button>
      {ready && (
        <div class="row" style="margin-top:8px">
          <a class="btnlink" href={ready.url} download={name} data-testid="save-link">Save file ({fmtBytes(ready.size)})</a>
          {canShare && (
            <button type="button" onClick={() => { nav.share!({ files: [ready.file!], title: name }).catch(() => {}); }}>
              Share / AirDrop
            </button>
          )}
        </div>
      )}
      {ready && <p class="dim small">File: <span class="mono">{name}</span>. On the laptop: <span class="mono">make import-drive ZIP=…</span></p>}
      {err && <p class="err">{err}</p>}
    </div>
  );
}

/** The upload record of one drive, live (re-renders on every change and once a second while it is in flight). */
export function useUpload(driveId: string): UploadRec | null {
  const [rec, setRec] = useState<UploadRec | null>(null);
  const [, tick] = useState(0);
  useEffect(() => {
    let alive = true;
    uploadStore.get(driveId).then((r) => { if (alive) setRec(r ?? null); }, () => {});
    const un = subscribeUploads((r, id) => { if (id === driveId) setRec(r); });
    return () => { alive = false; un(); };
  }, [driveId]);
  const active = !!rec && rec.phase !== 'processed' && rec.phase !== 'failed';
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(t);
  }, [active]);
  return rec;
}

export function uploadChipClass(rec: UploadRec | null): string {
  if (!rec) return 'ok';
  if (rec.phase === 'processed') return 'ok';
  if (rec.phase === 'failed') return 'bad';
  return 'warn';
}

/** Passcode (typed once, kept in this browser's localStorage, never in the app bundle) and the auto-upload toggle. */
export function UploadSettings({ compact, editing }: { compact?: boolean; editing?: boolean }) {
  const [have, setHave] = useState(!!getPasscode());
  const [val, setVal] = useState('');
  const [auto, setAutoS] = useState(getAuto());
  const [edit, setEdit] = useState(!have || !!editing);
  const locked = controlsLocked(useStatus()); // SPEC §3.1: no controls above 10 km/h
  const save = () => { setPasscode(val.trim()); setHave(!!val.trim()); setVal(''); setEdit(false); };
  return (
    <div class={compact ? '' : 'card'} data-testid="upload-settings">
      {!compact && <h3 style="margin:0 0 8px">Upload settings</h3>}
      {edit ? (
        <div class="row">
          <input type="password" autocomplete="off" placeholder="Upload passcode" value={val} data-testid="upload-passcode" disabled={locked}
            onInput={(e) => setVal((e.target as HTMLInputElement).value)}
            style="flex:1 1 160px;min-height:44px;font:inherit;padding:8px 10px;border-radius:10px;border:1px solid #444;background:#111;color:var(--fg)" />
          <button type="button" class="primary" disabled={locked || !val.trim()} onClick={save} data-testid="upload-passcode-save">Save</button>
          {have && <button type="button" disabled={locked} onClick={() => setEdit(false)}>Cancel</button>}
        </div>
      ) : (
        <div class="row small">
          <span class="dim">Passcode saved on this phone.</span>
          <button type="button" disabled={locked} onClick={() => setEdit(true)}>Change</button>
        </div>
      )}
      {!compact && (
        <label class="toggle" style="margin-top:8px">
          <input type="checkbox" checked={auto} data-testid="upload-auto" disabled={locked}
            onChange={(e) => { const on = (e.target as HTMLInputElement).checked; setAuto(on); setAutoS(on); }} />
          <span>Upload automatically when online <span class="dim small">(off: tap Upload per drive; Export drive works either way)</span></span>
        </label>
      )}
      {!compact && <p class="dim small" style="margin:4px 0 0">The passcode is the laptop's SBA_WRITE_PASSCODE. It stays in this browser only.</p>}
    </div>
  );
}

/**
 * Upload one finished drive. `showState` prints the SPEC §6.8 state line (the Record summary); in My drives the row's
 * chip already shows it, so the panel shows only the button, the retry note and the result.
 */
export function UploadPanel({ driveId, disabled, showState }: { driveId: string; disabled?: boolean; showState?: boolean }) {
  const rec = useUpload(driveId);
  const st = useStatus();
  const [err, setErr] = useState<string | null>(null);
  const [needPass, setNeedPass] = useState(false);
  const running = isUploading(driveId);
  const go = () => {
    setErr(null);
    if (!canUpload()) { setNeedPass(true); return; }
    setNeedPass(false);
    startUpload(driveId).catch((e) => setErr(String((e as Error)?.message ?? e)));
  };
  const label = !rec ? 'Upload'
    : rec.phase === 'failed' ? 'Retry upload'
    : running ? (rec.phase === 'processing' ? 'Processing…' : 'Uploading…')
    : 'Resume upload';
  const note = retryLabel(rec, Date.now(), st.online);
  return (
    <div class="upload" style="margin-top:8px">
      {showState && <p style="margin:4px 0" data-testid="upload-state">Upload: <span class={`chip ${uploadChipClass(rec)}`}>{stateLabel(rec)}</span></p>}
      {rec?.phase === 'processed' && rec.summary && <p class="small" style="margin:4px 0" data-testid="upload-summary">{summaryLabel(rec.summary)}</p>}
      {rec?.phase !== 'processed' && (
        <button type="button" class="bigbtn" disabled={disabled || running} onClick={go} data-testid="upload">{label}</button>
      )}
      {note && <p class="dim small" style="margin:4px 0">{note}</p>}
      {(needPass || (rec?.phase === 'failed' && /passcode/.test(rec.error ?? ''))) && <UploadSettings compact editing />}
      {err && <p class="err">{err}</p>}
    </div>
  );
}

function DriveRow({ rec, onChange }: { rec: DriveRec; onChange: () => void }) {
  const s = useStatus();
  const locked = controlsLocked(s);
  const live = isLive(rec.drive_id);
  const interrupted = rec.local_state === 'recording' && !live;
  const d = rec.drive;
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const end = d.ended_at ?? rec.updated_at;
  const up = useUpload(rec.drive_id);
  const state = live ? 'recording now' : interrupted ? 'interrupted' : stateLabel(up);
  const finalise = async () => {
    setBusy(true); setErr(null);
    try { await finalizeDrive(rec.drive_id); onChange(); } catch (e) { setErr(String((e as Error)?.message ?? e)); }
    setBusy(false);
  };
  const del = async () => {
    setBusy(true);
    try { await deleteDrive(rec.drive_id); await forgetUpload(rec.drive_id); onChange(); } catch (e) { setErr(String((e as Error)?.message ?? e)); }
    setBusy(false);
  };
  return (
    <div class="card" data-testid="drive-row">
      <div class="row" style="justify-content:space-between">
        <strong>{new Date(d.started_at).toLocaleString()}</strong>
        <span class={`chip ${interrupted ? 'warn' : live ? 'bad' : uploadChipClass(up)}`} data-testid="drive-state">{state}</span>
      </div>
      <div class="row dim small" style="margin-top:6px">
        <span>{fmtDur(end - d.started_at)}</span>·
        <span>source {d.source}</span>·
        <span>{d.vehicle.class}</span>·
        <span>{d.imu_rate_hz_measured != null ? `${d.imu_rate_hz_measured.toFixed(1)} Hz` : '— Hz'}</span>·
        <span>{rec.summary ? `${rec.summary.km.toFixed(2)} km` : ''}</span>
        <span>{d.n_chunks} chunks · {fmtBytes(rec.bytes)}</span>
      </div>
      <div class="mono dim small" style="margin-top:4px;word-break:break-all">{d.drive_id}</div>
      {interrupted && (
        <p class="small">This drive stopped without Stop (tab closed or crashed). Finalise it to export what was saved.</p>
      )}
      <div class="row" style="margin-top:10px">
        {interrupted && <button type="button" class="primary" disabled={busy || locked} onClick={finalise}>Finalise</button>}
        {rec.local_state === 'done' && <ExportPanel driveId={rec.drive_id} disabled={locked} />}
        {rec.local_state === 'done' && <UploadPanel driveId={rec.drive_id} disabled={locked} />}
        {!live && !confirm && <button type="button" disabled={busy || locked} onClick={() => setConfirm(true)}>Delete</button>}
        {confirm && (
          <span class="row">
            <span class="err">Delete this drive from the phone? Export it first.</span>
            <button type="button" class="danger" disabled={busy || locked} onClick={del}>Yes, delete</button>
            <button type="button" disabled={busy} onClick={() => setConfirm(false)}>Keep</button>
          </span>
        )}
      </div>
      {err && <p class="err">{err}</p>}
    </div>
  );
}

export function Drives() {
  useRecorder();
  const [drives, setDrives] = useState<DriveRec[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = () => { listDrives().then(setDrives, (e) => setErr(String(e?.message ?? e))); };
  useEffect(load, []);
  return (
    <div class="page">
      <div class="row" style="justify-content:space-between">
        <h2>My drives</h2>
        <a href="/">Home</a>
      </div>
      <p class="dim small">Drives stay on this phone (this exact web address) until exported. Export each drive before
        clearing Safari data or switching to another address.</p>
      <UploadSettings />
      {err && <p class="err">Could not open storage: {err}</p>}
      {drives === null && !err && <p>Loading…</p>}
      {drives?.length === 0 && <p>No drives yet. <a href="/record">Record one</a>.</p>}
      {drives?.map((r) => <DriveRow key={r.drive_id} rec={r} onChange={load} />)}
    </div>
  );
}
