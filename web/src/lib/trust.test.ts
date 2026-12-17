import { describe, expect, it } from 'vitest';
import { applyPass, decayScore, stateAt, stateOf, TRUST, type FoldState, type Outcome } from './trust';

const DAY = 86_400_000;

describe('decay (SPEC §10.8)', () => {
  it('halves a positive score every half-life', () => {
    expect(decayScore(4, 0, 120 * DAY, 120)).toBeCloseTo(2, 10);
    expect(decayScore(4, 0, 240 * DAY, 120)).toBeCloseTo(1, 10);
  });
  it('never decays a score at or below 0', () => {
    expect(decayScore(0, 0, 999 * DAY)).toBe(0);
    expect(decayScore(-1, 0, 999 * DAY)).toBe(-1);
  });
  it('clamps negative elapsed time (old replay vs newer pack)', () => {
    expect(decayScore(2, 10 * DAY, 0)).toBe(2);
  });
  it('s = 4 reaches the speak edge after log2(4/1.5) half-lives (~1.4)', () => {
    const t = Math.log2(4 / 1.5) * 120 * DAY;
    expect(decayScore(4, 0, t - DAY)).toBeGreaterThan(1.5);
    expect(decayScore(4, 0, t + DAY)).toBeLessThan(1.5);
  });
});

describe('states', () => {
  it('thresholds', () => {
    expect(stateOf(1.5, false)).toBe('confirmed');
    expect(stateOf(1.49, false)).toBe('unconfirmed');
    expect(stateOf(1.49, true)).toBe('fading');
    expect(stateOf(0.5, false)).toBe('unconfirmed');
    expect(stateOf(0.49, true)).toBe('candidate');
    expect(stateOf(-2, true, TRUST, 3)).toBe('retired');
    expect(stateOf(-2, true)).toBe('candidate');
  });
  it('stateAt decays with the phone clock', () => {
    const h = { s: 2, tl: 0, H: 120, ec: true };
    expect(stateAt(h, 0).state).toBe('confirmed');
    expect(stateAt(h, 120 * DAY).state).toBe('fading'); // s = 1
    expect(stateAt({ ...h, ec: false, s: 1 }, 0).state).toBe('unconfirmed');
  });
});

describe('SPEC §10.8 worked sequence (same day, decay negligible)', () => {
  const seq: [Outcome, number, string][] = [
    ['hit', 1, 'unconfirmed'], ['hit', 2, 'confirmed'], ['hit', 3, 'confirmed'], ['hit', 4, 'confirmed'],
    ['hit', 4, 'confirmed'], ['clean', 3, 'confirmed'], ['clean', 2, 'confirmed'], ['clean', 1, 'fading'],
    ['clean', 0, 'candidate'], ['clean', -1, 'candidate'], ['clean', -2, 'retired'],
  ];
  it('matches every row', () => {
    let st: FoldState = { s: 0, tLast: null, everConfirmed: false, nClean: 0 };
    let t = 1_797_600_000_000;
    for (const [o, s, state] of seq) {
      st = applyPass(st, o, t);
      t += 60_000; // a minute apart: decay is negligible
      expect(st.s).toBeCloseTo(s, 3);
      expect(stateOf(st.s, st.everConfirmed, TRUST, st.nClean)).toBe(state);
    }
  });
});
