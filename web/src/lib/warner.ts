// The warning engine (SPEC §7.2-§7.4, STACK-LOCAL §3.1). Pure and deterministic: no DOM, no clock, no audio.
// Feed it GPS fixes (live on /drive, recorded on /demo); it returns the screen state and the utterances to play.
// Only `import type` from modules with side effects, so it runs in node under vitest.
import type { Pack, PackHazard } from './pack';
import { isAhead, AHEAD_PARAMS } from './ahead';
import { bearingDeg, circDiffDeg, finiteOrNull, localDistM } from './geo';
import {
  TIMING, chooseBand, dReq, firstCallDue, kmh, reminderDue, reminderPointReached, spokenBand, vsForTimingMps,
} from './timing';
import { stateAt, TRUST, type Thresholds } from './trust';
import { advisedScreen, aheadClip, firstCallClip, hazardKind, hazardLabel, reminderClip } from './voice';
import type { HazardState } from './ahead';

export interface Fix {
  lat: number;
  lon: number;
  speed_mps: number | null;
  heading_deg: number | null;
  acc_m: number | null;
  t_ms: number;
}

export interface Utterance {
  kind: 'voice' | 'chime';
  clipId: string | null; // null for a chime
  text: string;          // what the voice says (or a description of the chime, for logs)
  hazardId: string;
  reason: 'first' | 'ahead' | 'reminder';
  spokenM: number | null; // the spoken distance, for first calls
  alongM: number;         // the real distance when it fired
  t_ms: number;
}

export type ScreenMode = 'nocourse' | 'cruise' | 'approach' | 'at' | 'passed';
export interface Screen {
  mode: ScreenMode;
  t_ms: number;
  speedKmh: number | null;
  courseDeg: number | null;
  accM: number | null;
  // the hazard being approached (approach / at / passed)
  hazardId: string | null;
  label: string;          // "SPEED BREAKER" | "BUMP"
  advisedBig: string;     // "15" | "5" | "SLOW"
  advisedUnit: string;    // "km/h" | "crawl" | "slow down"
  distanceM: number | null; // rounded to 10 m
  stateWord: '' | 'possible' | 'fading';
  grade: number | null;
  // cruise
  next: { label: string; distanceM: number } | null;
}

export interface WarnerOpts {
  tReactS?: number;   // Tier 1: 1.5 s (Day/Night). Fog (2.5 s) is Tier 1b.
  tClipS?: number;    // from the clip manifest; 3.0 s DEFAULT until clips exist
  thresholds?: Thresholds;
}

export interface Warner {
  onFix(fix: Fix): { screen: Screen; utterances: Utterance[] };
  reset(): void;
  readonly tClipS: number;
}

/** Forget a hazard's fired bands once the car is this far away and it is not ahead (so the next lap warns again). */
const RESET_DIST_M = AHEAD_PARAMS.max_along_m + 50;
/** ...or once it is clearly behind the car (so a U-turn and a second approach warn again). */
const BEHIND_RESET_M = 30;
/** "Passed · scored after upload" shows for 2 s (SPEC §5.2). */
const PASSED_SHOW_MS = 2000;
/** Course from displacement needs this much movement (sba/params/default.json gps.heading_disp_min_m). */
const COURSE_DISP_MIN_M = 5.0;
/** Cruise "Next: breaker 1.2 km" looks this far (straight line, same direction). */
const NEXT_MAX_M = 5000;

interface Mem {
  firstSeenAlong: number;
  first: boolean;
  firstVoice: boolean;     // the first call was a full-voice band call (reminder eligible)
  reminder: boolean;
}

function round10(m: number): number { return Math.max(0, Math.round(m / 10) * 10); }

export function createWarner(pack: Pick<Pack, 'hazards' | 'thresholds'>, opts: WarnerOpts = {}): Warner {
  const tReact = opts.tReactS ?? TIMING.t_react_day_s;
  const tClip = opts.tClipS ?? TIMING.t_clip_default_s;
  const th: Thresholds = opts.thresholds ?? pack.thresholds ?? TRUST;
  const hazards: PackHazard[] = (pack.hazards ?? []).filter((h) => Number.isFinite(h.lat) && Number.isFinite(h.lon));

  let course: number | null = null;
  let anchor: Fix | null = null;
  let prev: Fix | null = null;
  let mems = new Map<string, Mem>();
  let lastTarget: { id: string; along: number } | null = null;
  let passed: { id: string; until: number; h: PackHazard; state: HazardState } | null = null;

  function reset() {
    course = null; anchor = null; prev = null; mems = new Map(); lastTarget = null; passed = null;
  }

  function onFix(fix: Fix): { screen: Screen; utterances: Utterance[] } {
    const utterances: Utterance[] = [];
    // --- speed and course (SPEC §7.3: course from GPS; below 5 km/h the last good course is kept)
    let v = finiteOrNull(fix.speed_mps);
    if (v != null && v < 0) v = null;
    if (v == null && prev && fix.t_ms > prev.t_ms) {
      v = localDistM(prev.lat, prev.lon, fix.lat, fix.lon) / ((fix.t_ms - prev.t_ms) / 1000);
    }
    const heading = finiteOrNull(fix.heading_deg);
    const disp = anchor ? localDistM(anchor.lat, anchor.lon, fix.lat, fix.lon) : 0;
    if (v != null && kmh(v) >= AHEAD_PARAMS.min_course_kmh) {
      if (heading != null) course = heading;
      else if (anchor && disp >= COURSE_DISP_MIN_M) course = bearingDeg(anchor.lat, anchor.lon, fix.lat, fix.lon);
    }
    if (!anchor || disp >= COURSE_DISP_MIN_M) anchor = fix;
    prev = fix;
    const vMps = v ?? 0;
    const speedKmh = v == null ? null : kmh(v);

    const base: Screen = {
      mode: 'nocourse', t_ms: fix.t_ms, speedKmh, courseDeg: course, accM: finiteOrNull(fix.acc_m),
      hazardId: null, label: '', advisedBig: '', advisedUnit: '', distanceM: null, stateWord: '', grade: null, next: null,
    };
    if (course == null) return { screen: base, utterances };
    const car = { lat: fix.lat, lon: fix.lon, course_deg: course };

    // --- ahead test for every hazard, with trust decayed to the fix time (SPEC §10.8)
    type Hit = { h: PackHazard; along: number; state: HazardState };
    const ahead: Hit[] = [];
    let next: { h: PackHazard; dist: number } | null = null;
    for (const h of hazards) {
      const { state } = stateAt(h, fix.t_ms, th);
      const r = isAhead(car, { lat: h.lat, lon: h.lon, hd: h.hd, state });
      if (r.ahead) { ahead.push({ h, along: r.along_m, state }); continue; }
      const dist = localDistM(fix.lat, fix.lon, h.lat, h.lon);
      if (dist > RESET_DIST_M || r.along_m < -BEHIND_RESET_M) mems.delete(h.id);
      if (r.reason !== 'state' && r.along_m > 0 && dist <= NEXT_MAX_M && circDiffDeg(course, h.hd) <= AHEAD_PARAMS.max_heading_deg
        && circDiffDeg(course, bearingDeg(fix.lat, fix.lon, h.lat, h.lon)) <= AHEAD_PARAMS.max_heading_deg) {
        if (!next || dist < next.dist) next = { h, dist };
      }
    }
    ahead.sort((a, b) => a.along - b.along);

    // --- firing (SPEC §7.2, §7.4): each band once per hazard, debounced by hazard id
    for (const { h, along, state } of ahead) {
      let m = mems.get(h.id);
      if (!m) { m = { firstSeenAlong: along, first: false, firstVoice: false, reminder: false }; mems.set(h.id, m); }
      const voice = state === 'confirmed'; // unconfirmed / fading: chime only
      const vs = vsForTimingMps(h.v);
      const push = (reason: Utterance['reason'], clip: { id: string; text: string } | null, spokenM: number | null) => {
        if (!clip) return;
        utterances.push(voice
          ? { kind: 'voice', clipId: clip.id, text: clip.text, hazardId: h.id, reason, spokenM, alongM: along, t_ms: fix.t_ms }
          : { kind: 'chime', clipId: null, text: `chime (${state})`, hazardId: h.id, reason, spokenM, alongM: along, t_ms: fix.t_ms });
      };
      if (!m.first) {
        if (m.firstSeenAlong <= TIMING.late_sight_m) {
          // Late first sight (e.g. after a turn): the "ahead" clip; inside 30 m nothing new is spoken in Tier 1.
          m.first = true;
          if (along > TIMING.beeps_only_m) push('ahead', aheadClip(h.t, h.v), null);
        } else {
          const { band } = chooseBand(dReq(vMps, vs, tReact, tClip));
          if (firstCallDue(along, vMps, band)) {
            m.first = true;
            const d = spokenBand(along);
            if (d != null) { push('first', firstCallClip(h.t, h.v, d), d); m.firstVoice = voice; }
            else if (along > TIMING.beeps_only_m) push('ahead', aheadClip(h.t, h.v), null);
          }
        }
      } else if (m.firstVoice && !m.reminder && reminderPointReached(along, vMps)) {
        m.reminder = true;
        if (reminderDue(vMps, vs)) push('reminder', reminderClip(h.t, h.v), null);
      }
    }

    // --- screen
    const target = ahead[0] ?? null;
    if (lastTarget && (!target || target.h.id !== lastTarget.id) && lastTarget.along <= TIMING.beeps_only_m) {
      const gone = !ahead.some((a) => a.h.id === lastTarget!.id);
      const h = hazards.find((x) => x.id === lastTarget!.id);
      if (gone && h) passed = { id: h.id, until: fix.t_ms + PASSED_SHOW_MS, h, state: stateAt(h, fix.t_ms, th).state };
    }
    lastTarget = target ? { id: target.h.id, along: target.along } : null;

    const fill = (h: PackHazard, state: HazardState, mode: ScreenMode, along: number | null): Screen => {
      const a = advisedScreen(h.v);
      return {
        ...base, mode, hazardId: h.id, label: hazardLabel(h.t), advisedBig: a.big, advisedUnit: a.unit,
        distanceM: along == null ? null : round10(along),
        stateWord: state === 'unconfirmed' ? 'possible' : state === 'fading' ? 'fading' : '',
        grade: h.sev ?? null,
      };
    };

    if (target) {
      const m = mems.get(target.h.id)!;
      const { band } = chooseBand(dReq(vMps, vsForTimingMps(target.h.v), tReact, tClip));
      if (target.along <= TIMING.at_hazard_m) return { screen: fill(target.h, target.state, 'at', target.along), utterances };
      if (m.first || firstCallDue(target.along, vMps, band)) {
        return { screen: fill(target.h, target.state, 'approach', target.along), utterances };
      }
    }
    if (passed && fix.t_ms < passed.until) return { screen: fill(passed.h, passed.state, 'passed', null), utterances };
    passed = null;
    const n = target ? { h: target.h, dist: target.along } : next;
    return {
      screen: { ...base, mode: 'cruise', next: n ? { label: hazardKind(n.h.t), distanceM: n.dist } : null },
      utterances,
    };
  }

  return { onFix, reset, tClipS: tClip };
}

/** "1.2 km" / "340 m" for the cruise line. */
export function fmtDistance(m: number): string {
  if (m >= 1000) return `${(m / 1000).toFixed(1)} km`;
  return `${round10(m)} m`;
}
