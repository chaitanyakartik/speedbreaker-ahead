import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { isAhead, type HazardState } from './ahead';

interface Case {
  name: string;
  car: { lat: number; lon: number; course_deg: number; speed_mps: number };
  hazard: { lat: number; lon: number; hd: number; state: HazardState };
  expect: { ahead: boolean; along_m?: number; cross_m?: number };
}
// Shared with pytest (sba/core/ahead.py); CONTRACTS §7.
const vectors = JSON.parse(readFileSync(new URL('../../../tests/vectors/ahead.json', import.meta.url), 'utf8')) as { cases: Case[] };

describe('ahead vectors (tests/vectors/ahead.json)', () => {
  it('has cases', () => expect(vectors.cases.length).toBeGreaterThan(10));
  for (const c of vectors.cases) {
    it(c.name, () => {
      const r = isAhead(c.car, c.hazard);
      expect(r.ahead).toBe(c.expect.ahead);
      if (c.expect.ahead) {
        expect(Math.abs(r.along_m - c.expect.along_m!)).toBeLessThanOrEqual(0.5);
        expect(Math.abs(r.cross_m - c.expect.cross_m!)).toBeLessThanOrEqual(0.5);
      }
    });
  }
});
