// Timing by speed (SPEC §7.2). Pure.
//
// d_req = v·(t_react + t_clip + t_gps) + max(0, v² − v_s²)/(2·a) + margin
// first-call band = the smallest of {100, 150, 200, 300} m that is ≥ d_req (clamped to 300 above it: "the call fires
// at 300 m", SPEC §7.2; Tier 1b adds the "HIGH SPEED: late warning" strip).

/** Mirrors sba/params/default.json "timing" (SPEC §7.2 DEFAULTs). Keep in step with that file. */
export const TIMING = {
  t_react_day_s: 1.5,
  t_react_fog_s: 2.5, // Tier 1b (Fog mode); Tier 1 always uses t_react_day_s
  t_clip_default_s: 3.0,
  t_gps_s: 1.0,
  decel_mps2: 2.0,
  margin_m: 10.0,
  bands_m: [100, 150, 200, 300] as readonly number[],
  no_advice_vs_kmh: 15,
  reminder_m: 50,
  reminder_over_kmh: 5,
  late_sight_m: 100,
  beeps_only_m: 30,
  at_hazard_m: 15,
};

export const kmh = (mps: number) => mps * 3.6;
export const mps = (kmhV: number) => kmhV / 3.6;

/** Required first-call distance in metres. v and vs in m/s. */
export function dReq(v: number, vs: number, tReactS: number = TIMING.t_react_day_s, tClipS: number = TIMING.t_clip_default_s): number {
  const vv = Math.max(0, v);
  return vv * (tReactS + tClipS + TIMING.t_gps_s) + Math.max(0, vv * vv - vs * vs) / (2 * TIMING.decel_mps2) + TIMING.margin_m;
}

/** Smallest band ≥ d_req; `over` is true when d_req exceeds the largest band (the call then fires at 300 m). */
export function chooseBand(dreq: number): { band: number; over: boolean } {
  for (const b of TIMING.bands_m) if (b >= dreq) return { band: b, over: false };
  return { band: TIMING.bands_m[TIMING.bands_m.length - 1], over: true };
}

/** Largest band ≤ the actual distance, or null if the car is already inside the smallest band. Never exceeds `alongM`. */
export function spokenBand(alongM: number): number | null {
  let out: number | null = null;
  for (const b of TIMING.bands_m) if (b <= alongM) out = b;
  return out;
}

/** v_s used for timing: the advised speed, or 15 km/h when there is no number (SPEC §7.2). Returns m/s. */
export function vsForTimingMps(advisedKmh: number | null | undefined): number {
  return mps(advisedKmh != null && advisedKmh > 0 ? advisedKmh : TIMING.no_advice_vs_kmh);
}

/** SPEC §7.2: the reminder plays once at 50 m if v > v_s + 5 km/h. v, vs in m/s. */
export function reminderDue(v: number, vs: number): boolean {
  return kmh(v) > kmh(vs) + TIMING.reminder_over_kmh;
}

/**
 * Firing rule for the first call. GPS is 1 Hz, so at 40 km/h fixes land ~11 m apart; firing only once `along ≤ band`
 * would leave the car a few metres inside the band, where the spoken distance (largest band ≤ actual) could not be the
 * band itself (no band ≤ 95 m). So the call fires at the LAST fix before the crossing: `along − v·t_gps < band`
 * (t_gps = one fix, the same stale-fix allowance d_req already carries). The spoken number is then still
 * `spokenBand(along)`, which never exceeds the real distance; if a jump leaves no band ≤ along, the "ahead" clip
 * plays instead (warner.ts).
 */
export function firstCallDue(alongM: number, v: number, band: number): boolean {
  return alongM - Math.max(0, v) * TIMING.t_gps_s < band;
}

/** Same look-ahead for the 50 m reminder. */
export function reminderPointReached(alongM: number, v: number): boolean {
  return alongM - Math.max(0, v) * TIMING.t_gps_s < TIMING.reminder_m;
}
