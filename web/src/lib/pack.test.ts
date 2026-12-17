import { describe, expect, it } from 'vitest';
import { cleanPack, isSimulated, packAgeMs, validPack, type Pack } from './pack';

describe('pack shape', () => {
  it('rejects HTML and other schemas', () => {
    expect(validPack('<!doctype html>')).toBe(false);
    expect(validPack({ schema: 'sba.pack/2', version: 'x', hazards: [] })).toBe(false);
  });
  it('drops single malformed hazards instead of the whole pack', () => {
    const p = { schema: 'sba.pack/1', version: 'v', generated_at: '2026-12-18T00:00:00Z', thresholds: { speak: 1.5, chime: 0.5 },
      hazards: [{ id: 'a', t: 'breaker', lat: 1, lon: 2, hd: 0, sev: 1, v: 25, s: 2, tl: 0, H: 120, ec: true },
        { id: 'b', t: 'breaker', lat: 1, lon: 2, hd: null, sev: 1, v: 25, s: 2, tl: 0, H: 120, ec: true }] } as unknown as Pack;
    expect(validPack(p)).toBe(true);
    expect(cleanPack(p).hazards.map((h) => h.id)).toEqual(['a']);
  });
  it('age and SIMULATED flag', () => {
    expect(packAgeMs({ generated_at: '2026-12-18T00:00:00Z' }, Date.parse('2026-12-18T01:00:00Z'))).toBe(3_600_000);
    expect(isSimulated({ provenance: 'SIMULATED' })).toBe(true);
    expect(isSimulated({ provenance: 'real' })).toBe(false);
  });
});
