import { describe, expect, it } from 'vitest';
import { createWarner, type Fix, type Utterance } from './warner';
import type { Pack, PackHazard } from './pack';
import { destination } from './geo';
import { mps } from './timing';

const LAT0 = 12.9716, LON0 = 77.5946;
const T0 = 1_797_600_000_000;

function hz(over: Partial<PackHazard> & { distN: number }): PackHazard {
  const [lat, lon] = destination(LAT0, LON0, 0, over.distN);
  return { id: 'hz_test', t: 'breaker', lat, lon, hd: 0, sev: 2, v: 15, s: 3, tl: T0, H: 120, ec: true, n: 3, ...over };
}
function pack(hazards: PackHazard[]): Pack {
  return { schema: 'sba.pack/1', version: 'test', generated_at: '2026-12-18T00:00:00Z', thresholds: { speak: 1.5, chime: 0.5 }, hazards };
}
/** Straight north at a constant speed, 1 Hz, from 0 m to `toM`. speedFn(distance) → km/h. */
function drive(toM: number, speedFn: (d: number) => number, heading: number | null = 0): Fix[] {
  const out: Fix[] = [];
  let d = 0, t = T0;
  while (d <= toM) {
    const [lat, lon] = destination(LAT0, LON0, 0, d);
    const v = mps(speedFn(d));
    out.push({ lat, lon, speed_mps: v, heading_deg: heading, acc_m: 5, t_ms: t });
    d += v; t += 1000;
  }
  return out;
}
function run(p: Pack, fixes: Fix[]) {
  const w = createWarner(p);
  const utts: Utterance[] = [];
  const screens = fixes.map((f) => { const r = w.onFix(f); utts.push(...r.utterances); return r.screen; });
  return { utts, screens };
}

describe('warner: straight approach at 40 km/h, confirmed grade-2 breaker (advised 15)', () => {
  const H = hz({ distN: 403 });
  const { utts, screens } = run(pack([H]), drive(520, () => 40));

  it('exactly one first call, at the 100 m band, never above the real distance', () => {
    const first = utts.filter((u) => u.reason === 'first');
    expect(first).toHaveLength(1);
    expect(first[0].kind).toBe('voice');
    expect(first[0].clipId).toBe('a_100_15');
    expect(first[0].spokenM).toBe(100);
    expect(first[0].alongM).toBeGreaterThanOrEqual(100);
    expect(first[0].alongM).toBeLessThan(100 + mps(40) + 0.01);
  });
  it('one reminder near 50 m because still too fast', () => {
    const rem = utts.filter((u) => u.reason === 'reminder');
    expect(rem).toHaveLength(1);
    expect(rem[0].clipId).toBe('b_15');
    expect(rem[0].alongM).toBeGreaterThanOrEqual(50);
    expect(rem[0].alongM).toBeLessThan(50 + mps(40) + 0.01);
  });
  it('nothing else, and no late "ahead" clip', () => {
    expect(utts).toHaveLength(2);
  });
  it('screen goes cruise → approach → at → passed', () => {
    const modes = screens.map((s) => s.mode);
    expect(modes).toContain('cruise');
    expect(modes).toContain('approach');
    expect(modes).toContain('passed');
    const a = screens.find((s) => s.mode === 'approach')!;
    expect(a.advisedBig).toBe('15');
    expect(a.label).toBe('SPEED BREAKER');
    expect(a.distanceM! % 10).toBe(0);
  });
});

describe('warner: other cases', () => {
  it('slowing to the advised speed before 50 m: no reminder', () => {
    const { utts } = run(pack([hz({ distN: 403 })]), drive(520, (d) => (d < 330 ? 40 : 15)));
    expect(utts.filter((u) => u.reason === 'first')).toHaveLength(1);
    expect(utts.filter((u) => u.reason === 'reminder')).toHaveLength(0);
  });
  it('opposite direction stays silent', () => {
    const { utts } = run(pack([hz({ distN: 403, hd: 180 })]), drive(520, () => 40));
    expect(utts).toHaveLength(0);
  });
  it('unconfirmed → one chime, no voice, no reminder', () => {
    const { utts, screens } = run(pack([hz({ distN: 403, s: 1, ec: false })]), drive(520, () => 40));
    expect(utts).toHaveLength(1);
    expect(utts[0].kind).toBe('chime');
    expect(screens.find((s) => s.mode === 'approach')!.stateWord).toBe('possible');
  });
  it('fading → chime only', () => {
    const { utts } = run(pack([hz({ distN: 403, s: 1, ec: true })]), drive(520, () => 40));
    expect(utts.map((u) => u.kind)).toEqual(['chime']);
  });
  it('candidate → silent', () => {
    const { utts } = run(pack([hz({ distN: 403, s: 0.2, ec: false })]), drive(520, () => 40));
    expect(utts).toHaveLength(0);
  });
  it('trust decays with the fix clock: s=2 a full half-life later is fading (chime)', () => {
    const { utts } = run(pack([hz({ distN: 403, s: 2, ec: true, tl: T0 - 120 * 86_400_000 })]), drive(520, () => 40));
    expect(utts.map((u) => u.kind)).toEqual(['chime']);
  });
  it('grade 3 (advised 10) at 40 km/h fires at the 150 m band', () => {
    const { utts } = run(pack([hz({ distN: 403, sev: 3, v: 10 })]), drive(520, () => 40));
    const f = utts.find((u) => u.reason === 'first')!;
    expect(f.clipId).toBe('a_150_10');
    expect(f.alongM).toBeGreaterThanOrEqual(150);
  });
  it('no advised number → "slow down" first call, no reminder', () => {
    const { utts } = run(pack([hz({ distN: 403, v: null })]), drive(520, () => 40));
    expect(utts.map((u) => u.clipId)).toEqual(['e_100']);
  });
  it('bump_unknown → group G', () => {
    const { utts } = run(pack([hz({ distN: 403, t: 'bump_unknown', sev: null, v: null })]), drive(520, () => 40));
    expect(utts.map((u) => u.clipId)).toEqual(['g_100']);
  });
  it('late first sight inside 100 m (course found late) → the "ahead" clip', () => {
    // No GPS heading and the car starts 80 m from the breaker: course comes from displacement after a few metres.
    const fixes = drive(200, () => 40, null).map((f) => f);
    const { utts } = run(pack([hz({ distN: 90 })]), fixes);
    expect(utts.map((u) => u.clipId)).toEqual(['f_15']);
  });
  it('first sight inside 30 m → nothing spoken in Tier 1', () => {
    const { utts } = run(pack([hz({ distN: 20 })]), drive(100, () => 40, null));
    expect(utts).toHaveLength(0);
  });
  it('course is kept below 5 km/h (stopped at a signal, heading null)', () => {
    const fixes = drive(150, () => 40);
    const last = fixes[fixes.length - 1];
    for (let i = 1; i <= 5; i++) fixes.push({ ...last, speed_mps: 0, heading_deg: null, t_ms: last.t_ms + i * 1000 });
    const w = createWarner(pack([hz({ distN: 403 })]));
    let s = null as ReturnType<typeof w.onFix> | null;
    for (const f of fixes) s = w.onFix(f);
    expect(s!.screen.courseDeg).toBe(0);
    expect(s!.screen.mode).toBe('cruise');
    expect(s!.screen.next?.label).toBe('breaker');
  });
  it('is deterministic', () => {
    const p = pack([hz({ distN: 403 })]);
    const a = run(p, drive(520, () => 40)).utts;
    const b = run(p, drive(520, () => 40)).utts;
    expect(a).toEqual(b);
  });
  it('a second lap after leaving the area warns again', () => {
    const p = pack([hz({ distN: 403 })]);
    const w = createWarner(p);
    const lap = drive(900, () => 40);
    let n = 0;
    for (const f of lap) n += w.onFix(f).utterances.filter((u) => u.reason === 'first').length;
    const t1 = lap[lap.length - 1].t_ms + 60_000;
    for (const f of lap) n += w.onFix({ ...f, t_ms: f.t_ms - lap[0].t_ms + t1 }).utterances.filter((u) => u.reason === 'first').length;
    expect(n).toBe(2);
  });
});

describe('warner: debounce reset', () => {
  it('a U-turn and a second approach within 400 m warns again', () => {
    const p = pack([hz({ distN: 300 })]);
    const w = createWarner(p);
    const fixes = drive(380, () => 40);           // north past the breaker, 80 m beyond it
    const last = fixes[fixes.length - 1];
    // back south 200 m, then north again over the same breaker
    const south: Fix[] = [];
    for (let i = 1; i <= 18; i++) {
      const [lat, lon] = destination(last.lat, last.lon, 180, i * 11.1);
      south.push({ lat, lon, speed_mps: mps(40), heading_deg: 180, acc_m: 5, t_ms: last.t_ms + i * 1000 });
    }
    const s0 = south[south.length - 1];
    const north: Fix[] = [];
    for (let i = 1; i <= 25; i++) {
      const [lat, lon] = destination(s0.lat, s0.lon, 0, i * 11.1);
      north.push({ lat, lon, speed_mps: mps(40), heading_deg: 0, acc_m: 5, t_ms: s0.t_ms + i * 1000 });
    }
    const firsts = [...fixes, ...south, ...north].flatMap((f) => w.onFix(f).utterances).filter((u) => u.reason !== 'reminder');
    expect(firsts.length).toBe(2);
  });
});
