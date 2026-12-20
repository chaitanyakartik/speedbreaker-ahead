// Shared pieces of the themed stage pages (home, /record, /live, /drives/:id, /settings, /login): the status bar, the
// vehicle + mount prefs and picker, the page header. Layout classes live in pages/app.css (app-*).
import type { ComponentChildren } from 'preact';
import { useEffect, useState } from 'preact/hooks';
import { useTheme } from '../theme/theme';
import { useStatus } from '../lib/status';
import { useGps } from '../lib/gps';
import type { Mount, VehicleClass } from '../lib/recorder';
import { StageTag, type Stage } from '../components/StageTag';
import { UiIcon } from '../components/icons';

// ---------- vehicle + mount prefs (shared by /record, /live, /drive) ----------
const PREFS_KEY = 'sba.record.prefs.v1';
// GPS privacy trim is OFF by default (owner, 2026-12-18): startOnRoute = !trimGps. Old saved startOnRoute is ignored.
export interface Prefs { vehicle: VehicleClass; mount: Mount; trimGps: boolean; startOnRoute: boolean }
export function loadPrefs(): Prefs {
  try {
    const p = JSON.parse(localStorage.getItem(PREFS_KEY) ?? 'null');
    if (p && p.vehicle && p.mount) { const trimGps = p.trimGps === true; return { vehicle: p.vehicle, mount: p.mount, trimGps, startOnRoute: !trimGps }; }
  } catch { /* none */ }
  return { vehicle: 'car', mount: 'rigid', trimGps: false, startOnRoute: true };
}
export function savePrefs(p: Prefs) { try { localStorage.setItem(PREFS_KEY, JSON.stringify(p)); } catch { /* private mode */ } }

export function Seg<T extends string>({ value, options, onChange, disabled, label }:
  { value: T; options: [T, string][]; onChange: (v: T) => void; disabled?: boolean; label: string }) {
  return (
    <div class="seg app-seg" role="radiogroup" aria-label={label}>
      {options.map(([v, text]) => (
        <button type="button" role="radio" aria-checked={value === v} class={value === v ? 'on' : ''}
          disabled={disabled} onClick={() => onChange(v)}>{text}</button>
      ))}
    </div>
  );
}

export const VEHICLES: [VehicleClass, string][] = [['car', 'Car'], ['auto', 'Auto'], ['two_wheeler', 'Two-wheeler'], ['bus', 'Bus']];
export const MOUNTS: [Mount, string][] = [['rigid', 'Rigid mount'], ['seat', 'Seat'], ['hand', 'Hand'], ['unknown', 'Unknown']];

export function VehiclePicker({ prefs, setPrefs, disabled }: { prefs: Prefs; setPrefs: (p: Partial<Prefs>) => void; disabled?: boolean }) {
  return (
    <div class="app-card app-vehicle">
      <h3 class="app-h3">Vehicle</h3>
      <Seg label="Vehicle" value={prefs.vehicle} disabled={disabled} onChange={(v) => setPrefs({ vehicle: v })} options={VEHICLES} />
      <h3 class="app-h3">Phone mount</h3>
      <Seg label="Mount" value={prefs.mount} disabled={disabled} onChange={(v) => setPrefs({ mount: v })} options={MOUNTS} />
    </div>
  );
}

export function usePrefs(): [Prefs, (p: Partial<Prefs>) => void] {
  const [prefs, setPrefsState] = useState<Prefs>(loadPrefs);
  const setPrefs = (p: Partial<Prefs>) => setPrefsState((cur) => { const n = { ...cur, ...p }; savePrefs(n); return n; });
  return [prefs, setPrefs];
}

// ---------- time ----------
export function fmtClock(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
  return h ? `${h}:${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}` : `${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
}
/** Re-render every `ms` (timers, "4 s ago"). */
export function useTick(ms = 1000) {
  const [, tick] = useState(0);
  useEffect(() => { const id = setInterval(() => tick((n) => n + 1), ms); return () => clearInterval(id); }, [ms]);
}

// ---------- status bar over a full-screen map ----------
/** REC dot + elapsed, stage tag, GPS accuracy and motion rate. `startedMono` null = not recording (no timer). */
export function StatusBar({ stage, startedMono, class: cls = '' }: { stage: Stage; startedMono?: number | null; class?: string }) {
  const t = useTheme();
  const st = useStatus();
  const gps = useGps();
  useTick(1000);
  const fixAge = gps.last ? (performance.now() - gps.last.t_recv_mono_ms) / 1000 : null;
  const gpsBad = st.gpsAccM == null || (fixAge != null && fixAge > 5);
  const hz = st.imuHz;
  return (
    <header class={`app-status ${cls}`} data-theme={t}>
      {startedMono != null && (
        <span class="app-status__rec"><i aria-hidden="true" />{t === 'sign' && 'REC '}
          <b data-testid="timer">{fmtClock(performance.now() - startedMono)}</b></span>
      )}
      <StageTag stage={stage} />
      <span class={`app-status__cell${gpsBad ? ' is-bad' : ''}`} data-testid="status-gps">
        <UiIcon name="gps" size={15} />{st.gpsAccM != null && !gpsBad ? `±${Math.round(st.gpsAccM)} m` : 'GPS…'}
      </span>
      <span class={`app-status__cell${hz != null && hz < 25 ? ' is-bad' : ''}`} data-testid="chip-hz">
        <UiIcon name="sensor" size={15} />{hz != null ? `${Math.round(hz)} Hz` : '— Hz'}
      </span>
    </header>
  );
}

// ---------- page header for the scrolling pages ----------
export function PageHead({ title, back, right, sub }: { title: ComponentChildren; back?: string; right?: ComponentChildren; sub?: ComponentChildren }) {
  return (
    <header class="app-head">
      <div class="app-head__row">
        {back && <a class="app-iconbtn" href={back} aria-label="Back"><span aria-hidden="true" class="app-back" /></a>}
        <h1 class="app-h1">{title}</h1>
        {right && <div class="app-head__right">{right}</div>}
      </div>
      {sub && <div class="app-head__sub">{sub}</div>}
    </header>
  );
}

/** Upload state in plain words for a pill. */
export function statusWord(s: string | null | undefined): string {
  switch (s) {
    case 'uploading': return 'Uploading';
    case 'uploaded': return 'Uploaded';
    case 'processing': return 'Processing';
    case 'processed': return 'Processed';
    case 'failed': return 'Failed';
    default: return s ?? '—';
  }
}
