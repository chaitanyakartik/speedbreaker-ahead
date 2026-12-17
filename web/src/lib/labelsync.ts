// Pure helpers for the /label page (SPEC §13.2, §13.3; docs/CONTRACTS.md §10-§11). No DOM.
//   t_drive_s = offset_s + t_video_s * (1 + drift_ppm * 1e-6)      t_drive_s = s since the drive's first IMU sample

export interface Sync { offset_s: number; drift_ppm: number; method: 'xcorr' | 'manual'; peak_ratio: number | null }

export type LabelClass = 'breaker' | 'pothole' | 'rumble' | 'other' | 'seen_not_crossed';

export interface LabelRow {
  t_video_s: number;
  class: LabelClass;
  rating: '' | '1' | '2' | '3';
  catalog_id: string;
  labeller: string;
  note: string;
  t_ms?: number | null; // filled by the server from sync.json
}

/** SPEC §13.2 keys. */
export const CLASS_KEYS: Record<string, LabelClass> = {
  b: 'breaker', p: 'pothole', r: 'rumble', o: 'other', s: 'seen_not_crossed',
};

export const CLASS_COLOURS: Record<LabelClass, string> = {
  breaker: '#FFB000', pothole: '#FF3B30', rumble: '#5AC8FA', other: '#8E8E93', seen_not_crossed: '#AF52DE',
};

export function videoToDrive(tVideo: number, s: Pick<Sync, 'offset_s' | 'drift_ppm'>): number {
  return s.offset_s + tVideo * (1 + (s.drift_ppm || 0) * 1e-6);
}

export function driveToVideo(tDrive: number, s: Pick<Sync, 'offset_s' | 'drift_ppm'>): number {
  return (tDrive - s.offset_s) / (1 + (s.drift_ppm || 0) * 1e-6);
}

/** The offset that makes video time `tVideo` show drive time `tDrive` (drift kept). The "align" key. */
export function alignOffset(tDrive: number, tVideo: number, driftPpm = 0): number {
  return round(tDrive - tVideo * (1 + driftPpm * 1e-6), 4);
}

export function round(x: number, nd = 3): number {
  const k = 10 ** nd;
  return Math.round(x * k) / k;
}

/** Labels sorted by video time (the order the CSV is written in). */
export function sortRows(rows: LabelRow[]): LabelRow[] {
  return [...rows].sort((a, b) => a.t_video_s - b.t_video_s);
}

/** m:ss.s */
export function fmtT(t: number | null | undefined): string {
  if (t == null || !Number.isFinite(t)) return '—';
  const neg = t < 0;
  const tenths = Math.round(Math.abs(t) * 10);
  const m = Math.floor(tenths / 600);
  const s = (tenths - m * 600) / 10;
  return `${neg ? '-' : ''}${m}:${s.toFixed(1).padStart(4, '0')}`;
}

/** Index range [i0, i1) of a uniformly sampled trace (rate hz, t0 = 0) covering [tA, tB]. */
export function traceRange(n: number, hz: number, tA: number, tB: number): [number, number] {
  const i0 = Math.min(n, Math.max(0, Math.floor(tA * hz)));
  const i1 = Math.min(n, Math.ceil(tB * hz) + 1);
  return [i0, Math.max(i0, i1)];
}

const TEXT_INPUTS = new Set(['', 'text', 'search', 'password', 'email', 'number', 'tel', 'url']);

/** True while the owner is typing text (a text input or textarea): the page's single-letter keys then stay off.
 *  A focused range, select, button or file input is NOT typing, so the label keys keep working after a scrub. */
export function isTypingTarget(el: EventTarget | null): boolean {
  const t = el as { tagName?: string; type?: string; isContentEditable?: boolean } | null;
  if (!t || !t.tagName) return false;
  const tag = t.tagName.toUpperCase();
  if (tag === 'TEXTAREA' || t.isContentEditable) return true;
  return tag === 'INPUT' && TEXT_INPUTS.has(String(t.type ?? '').toLowerCase());
}
