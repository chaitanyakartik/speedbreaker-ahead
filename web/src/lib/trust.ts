// Tier 1 trust on the phone (SPEC §10.8): a pass count with time decay. Pure.
// The phone recomputes the state from the pack's (s, tl, H, ec) and its own clock; the pack's `st` is display-only.
import type { HazardState } from './ahead';

/** Mirrors sba/params/default.json "trust" (SPEC §10.8 DEFAULTs). The pack's `thresholds` override speak/chime. */
export const TRUST = {
  half_life_d: 120,
  s_max: 4,
  s_min: -2,
  speak: 1.5,
  chime: 0.5,
  retire_s: -1.5,
  retire_min_clean: 3,
};

const DAY_MS = 86_400_000;

/**
 * `s ← s·2^(−Δt/H)`, only if s > 0 (a score at or below 0 never decays, so a retired hazard never drifts back).
 * Δt is clamped to ≥ 0: a replayed old drive against a newer pack must not grow the score.
 */
export function decayScore(s: number, tLastMs: number, nowMs: number, halfLifeD: number = TRUST.half_life_d): number {
  if (!(s > 0)) return s;
  const dtD = Math.max(0, nowMs - tLastMs) / DAY_MS;
  if (!(halfLifeD > 0)) return s;
  return s * Math.pow(2, -dtD / halfLifeD);
}

export interface Thresholds { speak: number; chime: number }

/** State from a (decayed) score. Retired needs the clean count, which the pack does not carry (retired hazards are
 *  left out of the pack), so pass `nClean` only when it is known. */
export function stateOf(s: number, everConfirmed: boolean, th: Thresholds = TRUST, nClean?: number): HazardState {
  if (s >= th.speak) return 'confirmed';
  if (s >= th.chime) return everConfirmed ? 'fading' : 'unconfirmed';
  if (nClean != null && nClean >= TRUST.retire_min_clean && s <= TRUST.retire_s) return 'retired';
  return 'candidate';
}

/** The pack hazard fields this module reads (CONTRACTS §5). */
export interface TrustFields { s: number; tl: number; H?: number | null; ec?: boolean | null }

export function stateAt(h: TrustFields, nowMs: number, th: Thresholds = TRUST): { s: number; state: HazardState } {
  const s = decayScore(h.s, h.tl, nowMs, h.H ?? TRUST.half_life_d);
  return { s, state: stateOf(s, !!h.ec || s >= th.speak, th) };
}

/** One pass of the §10.8 fold (decay first, then add). Used by tests and the demo; the server owns the real fold. */
export type Outcome = 'hit' | 'clean' | 'neutral';
export interface FoldState { s: number; tLast: number | null; everConfirmed: boolean; nClean: number }
export function applyPass(st: FoldState, outcome: Outcome, tMs: number, halfLifeD: number = TRUST.half_life_d, th: Thresholds = TRUST): FoldState {
  let s = st.tLast == null ? st.s : decayScore(st.s, st.tLast, tMs, halfLifeD);
  let nClean = st.nClean;
  if (outcome === 'hit') s = Math.min(s + 1, TRUST.s_max);
  else if (outcome === 'clean') { s = Math.max(s - 1, TRUST.s_min); nClean += 1; }
  return { s, tLast: tMs, everConfirmed: st.everConfirmed || s >= th.speak, nClean };
}
