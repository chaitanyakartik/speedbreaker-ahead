// Clip IDs and texts (CONTRACTS §6, SPEC §7.6). Pure. Tier 1 = the 53 English clips: groups A (24), B (6), D (7),
// E (4), F breaker lines (7) and G (5). Until the Polly clips exist, audio.ts speaks the same text with the browser's
// speech synthesis, labelled "placeholder voice".

export const BANDS = [100, 150, 200, 300] as const;
export const SPOKEN_SPEEDS = [10, 15, 20, 25, 30, 40] as const;

export const SYSTEM_TEXT: Record<string, string> = {
  d_warnings_on: 'Warnings on. Offline pack ready.',
  d_no_data: 'No hazard data on this road. Drive carefully.',
  d_gps_weak: 'GPS weak. Warnings paused.',
  d_gps_back: 'GPS back. Warnings on.',
  d_pack_old: 'Hazard map is over a week old.',
  d_rec_started: 'Recording started.',
  d_rec_saved: 'Recording saved.',
};

/** Every Tier 1 English clip: id → text. */
export function allClips(): Record<string, string> {
  const out: Record<string, string> = {};
  for (const d of BANDS) for (const s of SPOKEN_SPEEDS) out[`a_${d}_${s}`] = `Speed breaker in ${d} metres. Slow to ${s}.`;
  for (const s of SPOKEN_SPEEDS) out[`b_${s}`] = `Slow to ${s}.`;
  Object.assign(out, SYSTEM_TEXT);
  for (const d of BANDS) out[`e_${d}`] = `Speed breaker in ${d} metres. Slow down.`;
  for (const s of SPOKEN_SPEEDS) out[`f_${s}`] = `Speed breaker ahead. Slow to ${s}.`;
  out.f_slow = 'Speed breaker ahead. Slow down.';
  for (const d of BANDS) out[`g_${d}`] = `Bump in ${d} metres. Slow down.`;
  out.g_ahead = 'Bump ahead. Slow down.';
  return out;
}
const CLIPS = allClips();

export function clipText(id: string): string | null {
  return CLIPS[id] ?? null;
}

/** Is this clip a first call (its duration sets t_clip, SPEC §7.2)? Groups A, E and the G distance clips. */
export function isFirstCallClip(id: string): boolean {
  return /^a_\d+_\d+$/.test(id) || /^e_\d+$/.test(id) || /^g_\d+$/.test(id);
}

/**
 * Spoken speed (SPEC §7.6): the largest of {10, 15, 20, 25, 30, 40} ≤ the advised speed. Null means the "Slow down"
 * variant: no advised speed, above 40, or below 10 (an advised 5 says "slow down"; the screen shows "5 · crawl").
 */
export function spokenSpeed(advisedKmh: number | null | undefined): number | null {
  if (advisedKmh == null || !Number.isFinite(advisedKmh) || advisedKmh > 40) return null;
  let out: number | null = null;
  for (const s of SPOKEN_SPEEDS) if (s <= advisedKmh) out = s;
  return out;
}

export type HazardKind = 'breaker' | 'bump';
/** Pack `t`: "breaker" → breaker clips; "bump_unknown" / "bump" → group G (SPEC §11.7 step 6). */
export function hazardKind(t: string | null | undefined): HazardKind {
  return t === 'breaker' ? 'breaker' : 'bump';
}
export function hazardLabel(t: string | null | undefined): string {
  return hazardKind(t) === 'breaker' ? 'SPEED BREAKER' : 'BUMP';
}

export interface Clip { id: string; text: string }
const clip = (id: string): Clip => ({ id, text: CLIPS[id] });

/** First call at a spoken band d (one of 100/150/200/300). */
export function firstCallClip(t: string | null | undefined, advisedKmh: number | null | undefined, d: number): Clip {
  if (hazardKind(t) === 'bump') return clip(`g_${d}`);
  const s = spokenSpeed(advisedKmh);
  return s == null ? clip(`e_${d}`) : clip(`a_${d}_${s}`);
}

/** Late first sight (a hazard first ahead inside 100 m): group F, or G "Bump ahead". */
export function aheadClip(t: string | null | undefined, advisedKmh: number | null | undefined): Clip {
  if (hazardKind(t) === 'bump') return clip('g_ahead');
  const s = spokenSpeed(advisedKmh);
  return s == null ? clip('f_slow') : clip(`f_${s}`);
}

/** Reminder "Slow to {s}." Null when there is no spoken speed (group B has no "slow down" clip, so no reminder). */
export function reminderClip(t: string | null | undefined, advisedKmh: number | null | undefined): Clip | null {
  if (hazardKind(t) === 'bump') return null;
  const s = spokenSpeed(advisedKmh);
  return s == null ? null : clip(`b_${s}`);
}

/** What the plain screen shows as the big number (SPEC §7.1, §7.6). */
export function advisedScreen(advisedKmh: number | null | undefined): { big: string; unit: string } {
  if (advisedKmh == null || !Number.isFinite(advisedKmh)) return { big: 'SLOW', unit: 'slow down' };
  if (advisedKmh < 10) return { big: String(Math.round(advisedKmh)), unit: 'crawl' };
  return { big: String(Math.round(advisedKmh)), unit: 'km/h' };
}
