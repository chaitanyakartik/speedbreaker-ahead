// Pure helpers for /roadmap (pages/roadmap.tsx): which pack hazards it shows, and the "last seen" words.
import type { Pack, PackHazard } from './pack';
import { stateAt } from './trust';

export interface RoadBreaker { h: PackHazard; confirmed: boolean; state: string }

/** The breakers the road map shows at `now`: pack hazards with t === 'breaker' whose state (recomputed from s / tl / H /
 *  ec, CONTRACTS §5) is confirmed (solid) or unconfirmed / fading ("possible"). Candidates are left out, as on /map and
 *  in the warner. Confirmed first. */
export function roadBreakers(pack: Pack | null, now: number): RoadBreaker[] {
  if (!pack) return [];
  const out: RoadBreaker[] = [];
  for (const h of pack.hazards) {
    if (h.t !== 'breaker') continue;
    const { state } = stateAt(h, now, pack.thresholds);
    if (state !== 'confirmed' && state !== 'unconfirmed' && state !== 'fading') continue;
    out.push({ h, confirmed: state === 'confirmed', state });
  }
  return out.sort((a, b) => Number(b.confirmed) - Number(a.confirmed));
}

/** "today", "yesterday", "3 days ago", "5 weeks ago", "4 months ago". */
export function lastSeenWords(tl: number, now: number): string {
  const d = Math.floor((now - tl) / 86400_000);
  if (!Number.isFinite(d) || d < 0) return 'recently';
  if (d === 0) return 'today';
  if (d === 1) return 'yesterday';
  if (d < 14) return `${d} days ago`;
  if (d < 70) return `${Math.round(d / 7)} weeks ago`;
  return `${Math.round(d / 30)} months ago`;
}
