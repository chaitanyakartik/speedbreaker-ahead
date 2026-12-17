import { describe, expect, it } from 'vitest';
import { TIMING, chooseBand, dReq, firstCallDue, mps, reminderDue, spokenBand, vsForTimingMps } from './timing';

const NIGHT = TIMING.t_react_day_s; // 1.5 s (Tier 1 Day/Night)
const FOG = TIMING.t_react_fog_s;   // 2.5 s (Tier 1b; the formula is tested here)

// SPEC §7.2 worked values for v_s = 20 km/h: [speed, night d_req, night band, fog d_req, fog band|null(over 300)]
const TABLE_VS20: [number, number, number, number, number | null][] = [
  [20, 41, 100, 46, 100],
  [30, 65, 100, 74, 100],
  [40, 94, 100, 105, 150],
  [50, 127, 150, 141, 150],
  [60, 163, 200, 180, 200],
  [70, 204, 300, 223, 300],
  [80, 248, 300, 270, 300],
  [90, 296, 300, 321, null],
];

describe('SPEC §7.2 table, v_s = 20 km/h, t_clip 3.0 s', () => {
  for (const [v, nd, nb, fd, fb] of TABLE_VS20) {
    it(`${v} km/h`, () => {
      const n = dReq(mps(v), mps(20), NIGHT, 3.0);
      const f = dReq(mps(v), mps(20), FOG, 3.0);
      // the SPEC prints whole metres: ±0.5 m
      expect(Math.abs(n - nd)).toBeLessThanOrEqual(0.5);
      expect(Math.abs(f - fd)).toBeLessThanOrEqual(0.5);
      expect(chooseBand(n)).toEqual({ band: nb, over: false });
      if (fb == null) expect(chooseBand(f)).toEqual({ band: 300, over: true });
      else expect(chooseBand(f)).toEqual({ band: fb, over: false });
    });
  }
});

// SPEC §7.2 "At 40 km/h for the Tier 1 table speeds"
const TABLE_40: [number, number, number, number, number][] = [
  [25, 89.9, 100, 101.0, 150],
  [15, 97.6, 100, 108.8, 150],
  [10, 100.05, 150, 111.2, 150],
];
describe('SPEC §7.2 table at 40 km/h for advised 25/15/10', () => {
  for (const [vs, nd, nb, fd, fb] of TABLE_40) {
    it(`v_s ${vs}`, () => {
      const n = dReq(mps(40), mps(vs), NIGHT, 3.0);
      const f = dReq(mps(40), mps(vs), FOG, 3.0);
      expect(Math.abs(n - nd)).toBeLessThanOrEqual(0.5);
      expect(Math.abs(f - fd)).toBeLessThanOrEqual(0.5);
      expect(chooseBand(n).band).toBe(nb);
      expect(chooseBand(f).band).toBe(fb);
    });
  }
  it('the 100.05 m edge goes to 150 m', () => {
    const n = dReq(mps(40), mps(10), NIGHT, 3.0);
    expect(n).toBeGreaterThan(100);
    expect(n).toBeCloseTo(100.05, 1);
    expect(chooseBand(n).band).toBe(150);
  });
  it('a longer t_clip from the manifest moves grade 2 to 150 m (SPEC: above about 3.2 s)', () => {
    expect(chooseBand(dReq(mps(40), mps(15), NIGHT, 3.3)).band).toBe(150);
  });
});

describe('spoken distance', () => {
  it('is the largest band at or below the real distance', () => {
    expect(spokenBand(99.9)).toBeNull();
    expect(spokenBand(100)).toBe(100);
    expect(spokenBand(149)).toBe(100);
    expect(spokenBand(150)).toBe(150);
    expect(spokenBand(299)).toBe(200);
    expect(spokenBand(350)).toBe(300);
  });
  it('never exceeds the real distance', () => {
    for (let d = 0; d <= 400; d += 0.25) {
      const s = spokenBand(d);
      if (s != null) expect(s).toBeLessThanOrEqual(d);
    }
  });
  it('a first call fired by the look-ahead rule speaks the band itself on a 1 Hz track', () => {
    // 40 km/h, v_s 15: band 100. Fixes 11.1 m apart starting at an unaligned 347 m.
    const v = mps(40);
    const band = chooseBand(dReq(v, mps(15))).band;
    let fired: number | null = null;
    for (let along = 347; along > 0 && fired == null; along -= v) if (firstCallDue(along, v, band)) fired = along;
    expect(fired).not.toBeNull();
    expect(fired!).toBeGreaterThanOrEqual(band);
    expect(spokenBand(fired!)).toBe(band);
  });
});

describe('reminder and v_s', () => {
  it('no advised speed uses 15 km/h for timing only', () => {
    expect(vsForTimingMps(null)).toBeCloseTo(mps(15));
    expect(vsForTimingMps(25)).toBeCloseTo(mps(25));
  });
  it('reminder only above v_s + 5 km/h', () => {
    expect(reminderDue(mps(40), mps(15))).toBe(true);
    expect(reminderDue(mps(20), mps(15))).toBe(false);
    expect(reminderDue(mps(20.5), mps(15))).toBe(true);
  });
});
