import { describe, expect, it } from 'vitest';
import { lastSeenWords, roadBreakers } from './roadmap';
import type { Pack, PackHazard } from './pack';

const NOW = 1_800_000_000_000;
const hz = (id: string, t: string, s: number, ec = false): PackHazard =>
  ({ id, t, lat: 12.9, lon: 77.6, hd: 0, sev: 2, v: null, s, tl: NOW, H: 120, ec });
const pack = (hazards: PackHazard[]): Pack =>
  ({ schema: 'sba.pack/1', version: 'v', generated_at: '2026-12-19T00:00:00Z', thresholds: { speak: 1.5, chime: 0.5 }, hazards });

describe('roadBreakers', () => {
  it('only breakers; confirmed solid, unconfirmed / fading possible, candidates left out; confirmed first', () => {
    const out = roadBreakers(pack([
      hz('a', 'breaker', 1.0), hz('b', 'breaker', 2.0), hz('c', 'breaker', 0.2), hz('d', 'bump_unknown', 3.0),
      hz('e', 'breaker', 0.8, true),
    ]), NOW);
    expect(out.map((b) => [b.h.id, b.confirmed, b.state])).toEqual([
      ['b', true, 'confirmed'], ['a', false, 'unconfirmed'], ['e', false, 'fading'],
    ]);
    expect(roadBreakers(null, NOW)).toEqual([]);
  });
  it('state is recomputed at now (decay), not read from st', () => {
    const old = { ...hz('x', 'breaker', 1.6), tl: NOW - 240 * 86400_000, st: 'confirmed' };
    expect(roadBreakers(pack([old]), NOW)[0]?.confirmed ?? false).toBe(false);
  });
});

describe('lastSeenWords', () => {
  it('reads like a person', () => {
    expect(lastSeenWords(NOW, NOW)).toBe('today');
    expect(lastSeenWords(NOW - 86400_000, NOW)).toBe('yesterday');
    expect(lastSeenWords(NOW - 3 * 86400_000, NOW)).toBe('3 days ago');
    expect(lastSeenWords(NOW - 21 * 86400_000, NOW)).toBe('3 weeks ago');
    expect(lastSeenWords(NOW + 5000, NOW)).toBe('recently');
  });
});
