// /label?drive=<id>: the minimal BLIND label page (SPEC §6.7, §13.2). Laptop only (`make label DRIVE=…`).
// It never fetches detections: the trace is a signal (|a|) and the speed, nothing the detector decided.
// The dashcam video is opened from a local file (object URL) and never leaves the laptop.
// Clock (CONTRACTS §10): t_drive_s = offset_s + t_video_s * (1 + drift_ppm * 1e-6).
import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import { apiFetch, getJSON } from '../lib/api';
import {
  alignOffset, CLASS_COLOURS, CLASS_KEYS, driveToVideo, fmtT, isTypingTarget, round, sortRows, traceRange,
  videoToDrive, type LabelClass, type LabelRow, type Sync,
} from '../lib/labelsync';

interface DriveItem {
  drive_id: string; status: string | null; started_at: number | null; source: string | null;
  provenance: string | null; simulated: boolean; frozen: boolean; processed: boolean; has_sync: boolean;
  sync_method: string | null; n_labels: number; labels_in: string;
}
interface Trace {
  drive_id: string; source: string; signal: string; rate_hz: number; duration_s: number; provenance: string | null;
  simulated: boolean; a: (number | null)[]; speed_kmh: (number | null)[]; path: [number, number, number][];
  markers: { type: string; phase: string | null; t_s: number }[];
}
interface LabelsResp { drive_id: string; frozen: boolean; path: string; rows: (LabelRow & { pass_dir?: string })[];
  sync: Sync | null; warning?: string; written?: string }

const WINDOW_S = 12; // the zoomed trace shows ±12 s around the playhead

// Page-local styles (kept here so the shared style.css stays untouched).
const CSS = `
.lbl { padding: 12px 16px; max-width: 1400px; margin: 0 auto; }
.lbl-main { display: grid; grid-template-columns: minmax(0, 3fr) minmax(280px, 2fr); gap: 12px; margin: 8px 0; }
.lbl-video video { width: 100%; max-height: 52vh; background: #000; border-radius: 8px; display: block; }
.lbl-novideo { border: 1px dashed #444; border-radius: 8px; padding: 40px 16px; text-align: center; }
.lbl-video .row { margin: 6px 0; }
.lbl-seek { flex: 1; }
.lbl-side .card { margin: 0 0 10px; padding: 12px; }
.lbl-side .row { margin: 6px 0; }
.lbl-in { font: inherit; background: #1b1b1b; color: var(--fg); border: 1px solid #444; border-radius: 6px; padding: 4px 6px; width: 8em; }
.lbl-in.wide { width: 16em; }
.lbl-canvas { width: 100%; height: 260px; display: block; border-radius: 8px; cursor: crosshair; }
.lbl-table { width: 100%; border-collapse: collapse; margin-top: 10px; font-size: 14px; }
.lbl-table th, .lbl-table td { text-align: left; padding: 4px 6px; border-bottom: 1px solid #222; }
.lbl-table tr.sel { background: rgba(255,176,0,0.10); }
.lbl-table button { padding: 4px 10px; border-radius: 6px; }
.lbl-table select { font: inherit; background: #1b1b1b; color: var(--fg); border: 1px solid #444; border-radius: 6px; }
.lbl-keys { line-height: 1.6; }
.lbl .banner.ok, .lbl .banner:not(.warn):not(.bad) { background: rgba(52,199,89,0.12); border: 1px solid var(--green); color: var(--green); }
@media (max-width: 900px) { .lbl-main { grid-template-columns: 1fr; } }
`;
const LS = { pass: 'sba.passcode', who: 'sba.labeller' };

function lsGet(k: string, d = ''): string { try { return localStorage.getItem(k) ?? d; } catch { return d; } }
function lsSet(k: string, v: string) { try { localStorage.setItem(k, v); } catch { /* private window */ } }

async function errText(r: Response): Promise<string> {
  try { const j = await r.json(); return j?.error?.message ? `${j.error.code}: ${j.error.message}` : `HTTP ${r.status}`; }
  catch { return `HTTP ${r.status}`; }
}

async function put(path: string, body: unknown, passcode: string): Promise<unknown> {
  const r = await apiFetch(path, {
    method: 'PUT', body: JSON.stringify(body),
    headers: { 'content-type': 'application/json', 'x-sba-passcode': passcode },
  }, 20000);
  if (!r.ok) throw new Error(await errText(r));
  return r.json();
}

function DrivePicker() {
  const [drives, setDrives] = useState<DriveItem[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    getJSON<{ drives: DriveItem[] }>('/v1/label/drives', {}, 10000).then((d) => setDrives(d.drives), (e) => setErr(String(e)));
  }, []);
  return (
    <div class="page">
      <style>{CSS}</style>
      <div class="row" style="justify-content:space-between"><h2>Label a drive (blind)</h2><a href="/">Home</a></div>
      <p class="dim small">Detections are never shown here (SPEC §13.2). Pick a drive, then open its dashcam video from disk.</p>
      {err && <p class="err">Could not list drives: {err}. Is the API running (<span class="mono">make api</span>)?</p>}
      {drives && drives.length === 0 && <p>No imported drives. <span class="mono">make import-drive ZIP=…</span> first.</p>}
      {drives && drives.length > 0 && (
        <table class="lbl-table">
          <thead><tr><th>drive</th><th>started</th><th>source</th><th>frozen</th><th>sync</th><th>labels</th></tr></thead>
          <tbody>
            {drives.map((d) => (
              <tr key={d.drive_id}>
                <td><a class="mono" href={`/label?drive=${d.drive_id}`}>{d.drive_id}</a>
                  {d.simulated && <> <span class="label-sim">SIMULATED</span></>}</td>
                <td>{d.started_at ? new Date(d.started_at).toLocaleString() : '—'}</td>
                <td>{d.source ?? '—'}</td>
                <td>{d.frozen ? 'data/drives' : <span class="dim">not yet</span>}</td>
                <td>{d.has_sync ? d.sync_method : <span class="dim">none</span>}</td>
                <td>{d.n_labels}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

function drawTrace(cv: HTMLCanvasElement, tr: Trace, center: number, playhead: number | null, cursor: number | null,
  labels: { t: number; cls: LabelClass; sel: boolean }[]) {
  const dpr = window.devicePixelRatio || 1;
  const W = cv.clientWidth, H = cv.clientHeight;
  if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }
  const g = cv.getContext('2d');
  if (!g) return;
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.fillStyle = '#0b0b0b'; g.fillRect(0, 0, W, H);
  const zoomH = Math.round(H * 0.72), ovY = zoomH + 8, ovH = H - ovY;
  const tA = center - WINDOW_S, tB = center + WINDOW_S;
  const xz = (t: number) => ((t - tA) / (tB - tA)) * W;
  const [i0, i1] = traceRange(tr.a.length, tr.rate_hz, tA, tB);
  let amax = 2;
  for (let i = i0; i < i1; i++) { const v = tr.a[i]; if (v != null && v > amax) amax = v; }
  // seconds grid
  g.strokeStyle = '#222'; g.fillStyle = '#666'; g.font = '11px ui-monospace, Menlo, monospace'; g.lineWidth = 1;
  for (let s = Math.ceil(tA); s <= tB; s++) {
    const x = xz(s); g.beginPath(); g.moveTo(x, 0); g.lineTo(x, zoomH); g.stroke();
    if (s % 2 === 0) g.fillText(fmtT(s), x + 2, zoomH - 4);
  }
  // signal: one bar per 40 ms bin
  g.fillStyle = '#9ad';
  const bw = Math.max(1, W / ((tB - tA) * tr.rate_hz));
  for (let i = i0; i < i1; i++) {
    const v = tr.a[i]; if (v == null) continue;
    const h = (v / amax) * (zoomH - 20);
    g.fillRect(xz(i / tr.rate_hz) - bw / 2, zoomH - 16 - h, bw, h);
  }
  // speed (0-60 km/h, right scale)
  g.strokeStyle = '#34C759'; g.lineWidth = 1.5; g.beginPath();
  let pen = false;
  for (let i = i0; i < i1; i++) {
    const v = tr.speed_kmh[i];
    if (v == null) { pen = false; continue; }
    const x = xz(i / tr.rate_hz), y = zoomH - 16 - Math.min(v, 60) / 60 * (zoomH - 20);
    if (pen) g.lineTo(x, y); else g.moveTo(x, y);
    pen = true;
  }
  g.stroke();
  // sync tap markers
  for (const m of tr.markers) {
    if (m.t_s < tA || m.t_s > tB) continue;
    g.strokeStyle = '#555'; g.setLineDash([2, 3]); g.beginPath(); g.moveTo(xz(m.t_s), 0); g.lineTo(xz(m.t_s), zoomH); g.stroke(); g.setLineDash([]);
    g.fillStyle = '#888'; g.fillText(`sync ${m.phase ?? ''}`, xz(m.t_s) + 3, 12);
  }
  // labels
  for (const l of labels) {
    if (l.t < tA || l.t > tB) continue;
    g.strokeStyle = CLASS_COLOURS[l.cls]; g.lineWidth = l.sel ? 3 : 2;
    g.beginPath(); g.moveTo(xz(l.t), 14); g.lineTo(xz(l.t), zoomH - 16); g.stroke();
    g.fillStyle = CLASS_COLOURS[l.cls]; g.fillText(l.cls, xz(l.t) + 3, 26);
  }
  if (cursor != null && cursor >= tA && cursor <= tB) {
    g.strokeStyle = '#fff'; g.setLineDash([5, 4]); g.lineWidth = 1;
    g.beginPath(); g.moveTo(xz(cursor), 0); g.lineTo(xz(cursor), zoomH); g.stroke(); g.setLineDash([]);
  }
  if (playhead != null) {
    g.strokeStyle = '#FF3B30'; g.lineWidth = 2;
    g.beginPath(); g.moveTo(xz(playhead), 0); g.lineTo(xz(playhead), zoomH); g.stroke();
  }
  // overview: the whole drive
  g.fillStyle = '#151515'; g.fillRect(0, ovY, W, ovH);
  const D = Math.max(tr.duration_s, 1);
  const xo = (t: number) => (t / D) * W;
  let omax = 2;
  for (const v of tr.a) if (v != null && v > omax) omax = v;
  g.fillStyle = '#567';
  for (let px = 0; px < W; px++) {
    let m = 0;
    const j0 = Math.floor((px * tr.a.length) / W), j1 = Math.max(j0 + 1, Math.floor(((px + 1) * tr.a.length) / W));
    for (let j = j0; j < Math.min(tr.a.length, j1); j++) { const v = tr.a[j]; if (v != null && v > m) m = v; }
    const h = (m / omax) * (ovH - 2);
    g.fillRect(px, ovY + ovH - h, 1, h);
  }
  for (const l of labels) { g.fillStyle = CLASS_COLOURS[l.cls]; g.fillRect(xo(l.t) - 1, ovY, 2, ovH); }
  g.strokeStyle = '#FFB000'; g.lineWidth = 1; g.strokeRect(xo(tA), ovY + 0.5, Math.max(2, xo(tB) - xo(tA)), ovH - 1);
  if (playhead != null) { g.fillStyle = '#FF3B30'; g.fillRect(xo(playhead) - 1, ovY, 2, ovH); }
}

function LabelDrive({ driveId }: { driveId: string }) {
  const [trace, setTrace] = useState<Trace | null>(null);
  const [rows, setRows] = useState<LabelRow[]>([]);
  const [sync, setSyncState] = useState<Sync | null>(null);
  const syncRef = useRef<Sync | null>(null);
  const [syncUnsaved, setSyncUnsaved] = useState(false);
  const setSync = (x: Sync | null) => { syncRef.current = x; setSyncState(x); };
  const [frozen, setFrozen] = useState(false);
  const [savePath, setSavePath] = useState('');
  const [passDir, setPassDir] = useState<'fwd' | 'rev' | ''>('');
  const [catalogId, setCatalogId] = useState('');
  const [labeller, setLabeller] = useState(() => lsGet(LS.who, 'owner'));
  const [passcode, setPasscode] = useState(() => lsGet(LS.pass));
  const [videoUrl, setVideoUrl] = useState<string | null>(null);
  const [videoName, setVideoName] = useState('');
  const [tVideo, setTVideo] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [cursor, setCursorState] = useState<number | null>(null); // a drive time picked on the trace (for "align")
  const cursorRef = useRef<number | null>(null);
  const setCursor = (x: number | null) => { cursorRef.current = x; setCursorState(x); };
  const [freeCenter, setFreeCenter] = useState(0); // trace centre when there is no sync
  const [lastIdx, setLastIdx] = useState<number | null>(null); // the last label added (1/2/3 and backspace act on it)
  // Key presses can arrive faster than renders: label edits go through refs that update synchronously.
  const rowsRef = useRef<LabelRow[]>([]);
  const lastRef = useRef<number | null>(null);
  const commitRows = (next: LabelRow[], last: number | null, dirtyNow = true) => {
    rowsRef.current = next; lastRef.current = last;
    setRows(next); setLastIdx(last);
    if (dirtyNow) setDirty(true);
  };
  const [dirty, setDirty] = useState(false);
  const [msg, setMsg] = useState<{ kind: 'ok' | 'warn' | 'bad'; text: string } | null>(null);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const video = useRef<HTMLVideoElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const syncTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    Promise.all([
      getJSON<Trace>(`/v1/label/${driveId}/trace`, {}, 30000),
      getJSON<LabelsResp>(`/v1/label/${driveId}/labels`, {}, 10000),
    ]).then(([t, l]) => {
      setTrace(t);
      commitRows(l.rows.map((r) => ({ t_video_s: Number(r.t_video_s), class: r.class, rating: (r.rating || '') as LabelRow['rating'],
        catalog_id: r.catalog_id || '', labeller: r.labeller || '', note: r.note || '', t_ms: r.t_ms })), null, false);
      const pd = l.rows.find((r) => r.pass_dir)?.pass_dir;
      if (pd === 'fwd' || pd === 'rev') setPassDir(pd);
      setSync(l.sync); setFrozen(l.frozen); setSavePath(l.path);
      const start = t.markers.find((m) => m.phase === 'start');
      setFreeCenter(start ? start.t_s : WINDOW_S);
    }, (e) => setLoadErr(String(e)));
  }, [driveId]);

  useEffect(() => () => { if (videoUrl) URL.revokeObjectURL(videoUrl); }, [videoUrl]);
  useEffect(() => {
    const on = (e: BeforeUnloadEvent) => { if (dirty) { e.preventDefault(); e.returnValue = ''; } };
    window.addEventListener('beforeunload', on);
    return () => window.removeEventListener('beforeunload', on);
  }, [dirty]);

  // the playhead follows the video every frame
  useEffect(() => {
    let raf = 0;
    const tick = () => { const v = video.current; if (v) setTVideo(v.currentTime); raf = requestAnimationFrame(tick); };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, []);

  const playhead = sync ? videoToDrive(tVideo, sync) : null;
  const center = playhead ?? cursor ?? freeCenter;
  const labelMarks = useMemo(() => (sync ? rows.map((r, i) => ({ t: videoToDrive(r.t_video_s, sync), cls: r.class, sel: i === lastIdx })) : []),
    [rows, sync, lastIdx]);

  useEffect(() => {
    const cv = canvas.current;
    if (cv && trace) drawTrace(cv, trace, center, playhead, cursor, labelMarks);
  });

  const seekVideo = (t: number) => { const v = video.current; if (v && Number.isFinite(t)) v.currentTime = Math.max(0, Math.min(t, v.duration || t)); };

  const saveSync = (s: Sync) => {
    setSync(s); setSyncUnsaved(true);
    if (syncTimer.current) clearTimeout(syncTimer.current);
    syncTimer.current = setTimeout(() => {
      put(`/v1/label/${driveId}/sync`, { offset_s: s.offset_s, drift_ppm: s.drift_ppm }, passcode)
        .then((r) => {
          const rr = r as { sync: Sync; labels_retimed: number };
          if (syncRef.current && Math.abs(syncRef.current.offset_s - rr.sync.offset_s) < 1e-6) { setSync(rr.sync); setSyncUnsaved(false); } setMsg({ kind: 'ok', text: `manual sync saved: offset ${rr.sync.offset_s.toFixed(3)} s (${rr.labels_retimed} saved labels re-timed)` });
        })
        .catch((e) => { setSyncUnsaved(true); setMsg({ kind: 'bad', text: `sync not saved: ${e instanceof Error ? e.message : e}` }); });
    }, 600);
  };

  const nudge = (d: number) => {
    const cur = syncRef.current;
    if (!cur) { setMsg({ kind: 'warn', text: 'no sync yet: run make sync, or pause on the taps, click the tap spike on the trace and press t' }); return; }
    saveSync({ ...cur, offset_s: round(cur.offset_s + d, 4), method: 'manual', peak_ratio: null });
  };
  const align = () => {
    const picked = cursorRef.current;
    if (picked == null || !video.current) { setMsg({ kind: 'warn', text: 'align: load the video, pause on the taps, click the tap spike on the trace, then press t' }); return; }
    const drift = syncRef.current?.drift_ppm ?? 0;
    saveSync({ offset_s: alignOffset(picked, video.current.currentTime, drift), drift_ppm: drift, method: 'manual', peak_ratio: null });
    setCursor(null);
  };

  const addLabel = (cls: LabelClass) => {
    if (!video.current) { setMsg({ kind: 'warn', text: 'open the dashcam video first: labels are placed at the video time' }); return; }
    const t = video.current?.currentTime ?? tVideo;
    const row: LabelRow = { t_video_s: round(t, 3), class: cls, rating: '', catalog_id: catalogId.trim(), labeller, note: '' };
    const next = sortRows([...rowsRef.current, row]);
    commitRows(next, next.indexOf(row));
  };
  const updateRow = (i: number, patch: Partial<LabelRow>) => commitRows(rowsRef.current.map((r, j) => (j === i ? { ...r, ...patch } : r)), lastRef.current);
  const deleteRow = (i: number) => {
    const last = lastRef.current;
    commitRows(rowsRef.current.filter((_, j) => j !== i), last == null || last === i ? null : last > i ? last - 1 : last);
  };

  const save = async () => {
    setMsg(null);
    if (!passDir) { setMsg({ kind: 'warn', text: 'pick the pass direction (fwd/rev) first' }); return; }
    try {
      const r = await put(`/v1/label/${driveId}/labels`, { pass_dir: passDir, rows: rowsRef.current.map(({ t_ms: _t, ...x }) => x) }, passcode) as LabelsResp;
      commitRows(r.rows.map((x) => ({ t_video_s: Number(x.t_video_s), class: x.class, rating: (x.rating || '') as LabelRow['rating'], catalog_id: x.catalog_id || '', labeller: x.labeller || '', note: x.note || '', t_ms: x.t_ms })), null, false);
      setDirty(false); setSavePath(r.path);
      setMsg(r.warning ? { kind: 'warn', text: `saved to ${r.written}, but: ${r.warning}` } : { kind: 'ok', text: `saved ${r.rows.length} labels to ${r.written}` });
    } catch (e) { setMsg({ kind: 'bad', text: `not saved: ${e instanceof Error ? e.message : e}` }); }
  };

  // keys (SPEC §13.2): b p r o s, 1 2 3, ← →, space, backspace, [ ], t (align)
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || isTypingTarget(e.target)) return;
      const v = video.current;
      const k = e.key;
      if (k in CLASS_KEYS) { e.preventDefault(); addLabel(CLASS_KEYS[k]); return; }
      if (k === '1' || k === '2' || k === '3') {
        e.preventDefault();
        const li = lastRef.current;
        if (li != null && rowsRef.current[li]) updateRow(li, { rating: k });
        return;
      }
      if (k === ' ') {
        e.preventDefault();
        (document.activeElement as HTMLElement | null)?.blur?.(); // a focused button would also "click" on space
        if (v) { if (v.paused) void v.play(); else v.pause(); }
        return;
      }
      if (k === 'ArrowLeft' || k === 'ArrowRight') {
        e.preventDefault();
        if (v) { v.pause(); seekVideo(v.currentTime + (k === 'ArrowLeft' ? -0.1 : 0.1)); }
        return;
      }
      if (k === 'Backspace' || k === 'Delete') { e.preventDefault(); if (lastRef.current != null) deleteRow(lastRef.current); return; }
      if (k === '[' || k === ']') { e.preventDefault(); nudge(k === '[' ? -0.1 : 0.1); return; }
      if (k === 't') { e.preventDefault(); align(); }
    };
    window.addEventListener('keydown', on);
    return () => window.removeEventListener('keydown', on);
  });

  const onCanvasClick = (e: MouseEvent) => {
    const cv = canvas.current;
    if (!cv || !trace) return;
    const rect = cv.getBoundingClientRect();
    const x = e.clientX - rect.left, y = e.clientY - rect.top;
    const zoomH = Math.round(rect.height * 0.72);
    let t: number;
    if (y > zoomH) t = (x / rect.width) * Math.max(trace.duration_s, 1); // overview
    else t = center - WINDOW_S + (x / rect.width) * 2 * WINDOW_S;
    if (sync && videoUrl && y > zoomH) { seekVideo(driveToVideo(t, sync)); return; }
    if (y > zoomH) { setFreeCenter(t); return; }
    setCursor(round(t, 3));
  };

  const onFile = (e: Event) => {
    const f = (e.target as HTMLInputElement).files?.[0];
    if (!f) return;
    if (videoUrl) URL.revokeObjectURL(videoUrl);
    setVideoUrl(URL.createObjectURL(f)); setVideoName(f.name);
    (e.target as HTMLInputElement).blur();
  };

  if (loadErr) return <div class="page"><p class="err">Could not load drive {driveId}: {loadErr}</p><a href="/label">All drives</a></div>;
  if (!trace) return <div class="page"><p>Loading drive {driveId}…</p></div>;
  const speedNow = playhead != null ? trace.speed_kmh[Math.round(playhead * trace.rate_hz)] : null;
  const sorted = rows.map((r, i) => ({ r, i })).sort((a, b) => a.r.t_video_s - b.r.t_video_s);

  return (
    <div class="lbl">
      <style>{CSS}</style>
      <div class="row" style="justify-content:space-between">
        <div>
          <strong>Label (blind)</strong> <span class="mono">{driveId}</span>{' '}
          {trace.simulated && <span class="label-sim">SIMULATED</span>}{' '}
          <span class="dim small">{trace.source === 'imu50' ? 'processed' : 'raw (not processed)'} · {Math.round(trace.duration_s)} s · labels → {savePath}{frozen ? '' : ' (not frozen yet)'}</span>
        </div>
        <a href="/label">All drives</a>
      </div>
      <div class="lbl-main">
        <div class="lbl-video">
          {videoUrl
            ? <video ref={video} src={videoUrl} preload="auto" playsInline onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)}
                onClick={() => { const v = video.current; if (v) { if (v.paused) void v.play(); else v.pause(); } }} />
            : <div class="lbl-novideo">
                <p>Open the dashcam video for this lap.</p>
                <p class="dim small">It is read from disk in the browser and never uploaded.</p>
              </div>}
          <div class="row small">
            <label class="btnlink">{videoUrl ? 'Change video' : 'Open video…'}<input type="file" accept="video/*,.mov,.mp4" style="display:none" onChange={onFile} /></label>
            <span class="mono dim">{videoName}</span>
          </div>
          <div class="row">
            <button type="button" disabled={!videoUrl} onClick={() => { const v = video.current; if (v) { if (v.paused) void v.play(); else v.pause(); } }}>{playing ? 'Pause' : 'Play'}</button>
            <input type="range" class="lbl-seek" min={0} max={video.current?.duration || 0} step={0.1} value={tVideo} disabled={!videoUrl}
              onInput={(e) => seekVideo(Number((e.target as HTMLInputElement).value))}
              onChange={(e) => (e.target as HTMLInputElement).blur()} />
          </div>
          <div class="mono">video {fmtT(tVideo)} · drive {playhead != null ? fmtT(playhead) : '— (no sync)'} · {speedNow != null ? `${speedNow} km/h` : '— km/h'}</div>
        </div>
        <div class="lbl-side">
          <div class="card">
            <div><strong>Sync</strong>{syncUnsaved && <> <span class="chip bad">not saved</span></>}{' '}
              {sync ? <span class="mono">{sync.method} · offset {sync.offset_s.toFixed(3)} s · drift {sync.drift_ppm} ppm{sync.peak_ratio != null ? ` · peak ×${sync.peak_ratio}` : ''}</span>
                : <span class="chip warn">none</span>}</div>
            <p class="dim small">{sync ? '[ / ] nudge ±0.1 s (saved as manual).' : 'Run make sync DRIVE=… VIDEO=…, or: pause the video on the knuckle taps, click the tap spike on the trace, press t.'}
              {cursor != null && <> Picked drive {fmtT(cursor)}: press t to align it with the video now.</>}</p>
          </div>
          <div class="card">
            <div class="row">
              <span>Pass</span>
              <div class="seg">{(['fwd', 'rev'] as const).map((d) => <button type="button" class={passDir === d ? 'on' : ''} onClick={() => { setPassDir(d); setDirty(true); }}>{d}</button>)}</div>
            </div>
            <label class="row small">catalog_id for new labels <input class="lbl-in" value={catalogId} onInput={(e) => setCatalogId((e.target as HTMLInputElement).value)} placeholder="e.g. B07" /></label>
            <label class="row small">labeller <input class="lbl-in" value={labeller} onInput={(e) => { const v = (e.target as HTMLInputElement).value; setLabeller(v); lsSet(LS.who, v); }} /></label>
            <label class="row small">passcode <input class="lbl-in" type="password" value={passcode} onInput={(e) => { const v = (e.target as HTMLInputElement).value; setPasscode(v); lsSet(LS.pass, v); }} placeholder="SBA_WRITE_PASSCODE" /></label>
            <div class="row">
              <button type="button" class="primary" onClick={() => void save()}>Save labels{dirty ? ' *' : ''}</button>
              <span class="dim small">{rows.length} labels</span>
            </div>
            {msg && <div class={`banner ${msg.kind === 'ok' ? '' : msg.kind}`}>{msg.text}</div>}
          </div>
          <div class="dim small mono lbl-keys">
            b breaker · p pothole · r rumble · o other · s seen-not-crossed<br />
            1/2/3 rating on the last label · ⌫ delete it · ←/→ 0.1 s · space play/pause<br />
            [ / ] sync ±0.1 s · click trace: pick a time · t align · click overview: seek
          </div>
        </div>
      </div>
      <canvas ref={canvas} class="lbl-canvas" onClick={onCanvasClick} />
      <div class="dim small">{trace.signal} (blue) · speed 0-60 km/h (green) · red = playhead · labels in class colours · detections are never shown</div>
      <table class="lbl-table">
        <thead><tr><th>video</th><th>drive</th><th>class</th><th>rating</th><th>catalog_id</th><th>note</th><th /></tr></thead>
        <tbody>
          {sorted.map(({ r, i }) => (
            <tr key={`${r.t_video_s}-${i}`} class={i === lastIdx ? 'sel' : ''}>
              <td><button type="button" class="lbl-t" disabled={!videoUrl} onClick={() => { seekVideo(r.t_video_s); lastRef.current = i; setLastIdx(i); }}>{fmtT(r.t_video_s)}</button></td>
              <td class="mono">{sync ? fmtT(videoToDrive(r.t_video_s, sync)) : '—'}</td>
              <td><select value={r.class} onChange={(e) => { const el = e.target as HTMLSelectElement; updateRow(i, { class: el.value as LabelClass }); el.blur(); }}>
                {Object.values(CLASS_KEYS).map((c) => <option value={c}>{c}</option>)}</select></td>
              <td><select value={r.rating} onChange={(e) => { const el = e.target as HTMLSelectElement; updateRow(i, { rating: el.value as LabelRow['rating'] }); el.blur(); }}>
                {['', '1', '2', '3'].map((x) => <option value={x}>{x || '—'}</option>)}</select></td>
              <td><input class="lbl-in" value={r.catalog_id} onInput={(e) => updateRow(i, { catalog_id: (e.target as HTMLInputElement).value })} /></td>
              <td><input class="lbl-in wide" value={r.note} onInput={(e) => updateRow(i, { note: (e.target as HTMLInputElement).value })} /></td>
              <td><button type="button" class="danger" onClick={() => deleteRow(i)}>Delete</button></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Label() {
  const driveId = new URLSearchParams(location.search).get('drive');
  return driveId ? <LabelDrive driveId={driveId} /> : <DrivePicker />;
}
