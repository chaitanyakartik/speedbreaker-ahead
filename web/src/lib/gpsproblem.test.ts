import { describe, expect, it } from 'vitest';
import { gpsProblem, type GpsState } from './gps';

const fix = (t: number, acc: number) => ({ t_epoch_ms: t, t_recv_mono_ms: t, lat: 12.97, lon: 77.65, acc_m: acc, speed_mps: null, heading_deg: null });
const st = (o: Partial<GpsState>): GpsState => ({ watching: true, error: null, last: null, fixes: 0, speedSource: null, startedAt: 0, ...o });

describe('gpsProblem: what a recording screen warns about', () => {
  it('the 2026-12-19 survey: one ±2000 m fix (approximate site permission) is "blurred"', () => {
    expect(gpsProblem(st({ last: fix(1000, 2000) }), 2000)?.kind).toBe('coarse');
    expect(gpsProblem(st({ last: fix(1000, 2000) }), 2000)?.text).toContain('±2000 m');
  });
  it('a good fix is fine; the same fix 15 s later has stalled', () => {
    expect(gpsProblem(st({ last: fix(1000, 6) }), 3000)).toBeNull();
    expect(gpsProblem(st({ last: fix(1000, 6) }), 16_000)?.kind).toBe('stale');
  });
  it('no fix: quiet for the first 20 s (cold start), then a warning', () => {
    expect(gpsProblem(st({}), 10_000)).toBeNull();
    expect(gpsProblem(st({}), 21_000)?.kind).toBe('none');
  });
  it('denied wins; not watching = nothing to say', () => {
    expect(gpsProblem(st({ error: { code: 1, message: 'x' } }), 0)?.kind).toBe('denied');
    expect(gpsProblem(st({ watching: false }), 99_000)).toBeNull();
  });
});
