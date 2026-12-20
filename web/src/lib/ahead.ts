// The "ahead" test (SPEC §7.3). Mirror of sba/core/ahead.py (the reference); both run tests/vectors/ahead.json.
// Pure: no I/O.
import { alongCross, circDiffDeg } from './geo';

/** Parameters mirror sba/params/default.json "ahead" (SPEC §7.3 DEFAULTs). Keep in step with that file. */
export const AHEAD_PARAMS = {
  max_along_m: 350.0,
  max_cross_m: 25.0,
  max_heading_deg: 45.0,
  min_course_kmh: 5.0,
};
export type AheadParams = typeof AHEAD_PARAMS;

export const WARN_STATES = ['confirmed', 'unconfirmed', 'fading'] as const;
export type HazardState = 'confirmed' | 'unconfirmed' | 'fading' | 'candidate' | 'retired';

export interface AheadCar { lat: number; lon: number; course_deg: number }
export interface AheadHazard { lat: number; lon: number; hd: number; state?: HazardState | string }
export interface AheadResult {
  ahead: boolean;
  along_m: number;
  cross_m: number; // absolute
  reason: null | 'state' | 'along' | 'cross' | 'heading';
}

export function isAhead(car: AheadCar, hz: AheadHazard, p: Pick<AheadParams, 'max_along_m' | 'max_cross_m' | 'max_heading_deg'> = AHEAD_PARAMS): AheadResult {
  const [along, cross] = alongCross(car.lat, car.lon, car.course_deg, hz.lat, hz.lon);
  const out: AheadResult = { ahead: false, along_m: along, cross_m: Math.abs(cross), reason: null };
  const state = hz.state ?? 'confirmed';
  if (!(WARN_STATES as readonly string[]).includes(state)) out.reason = 'state';
  else if (!(along > 0 && along <= p.max_along_m)) out.reason = 'along';
  else if (Math.abs(cross) > p.max_cross_m) out.reason = 'cross';
  else if (circDiffDeg(car.course_deg, hz.hd) > p.max_heading_deg) out.reason = 'heading';
  else out.ahead = true;
  return out;
}
