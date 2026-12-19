import { describe, expect, it } from 'vitest';
import { breakerText, breakerWord, drivenPct, fmtMin, otherBreakersFC, selectedBreakersFC, planRoute, poorFC, qualityWord, routeLine, routesFC, whyLine, type ScoredRoute } from './routeapi';
import { AuthRequiredError } from './drivesapi';

// SIMULATED fixtures: hand-made routes, not from any run.
function route(id: string, o: Partial<ScoredRoute> = {}): ScoredRoute {
  return {
    id, label: `Route ${id}`, via: null, geometry: 'SIMULATED', distance_km: 12.3, duration_min: 28, quality_mean: 7.8, poor_km: 0,
    poor_stretches: [], score: 31, recommended: false, polyline: [[77.6, 12.9], [77.61, 12.91]],
    breakers: { count: 3, positions: [], scored: true }, mapped_frac: 1, base_score: 28, ranked_by: 'time+quality+breakers', ...o,
  };
}
const brk = (id: string) => ({ id, lat: 12.9, lon: 77.6, at_km: 1, state: 'confirmed', off_m: 2 });

describe('route card text', () => {
  it('reads like the brief', () => {
    expect(routeLine(route('A'))).toBe('Route A · 12.3 km · 28 min · 3 speed breakers · road quality 7.8/10');
    expect(breakerWord(1)).toBe('1 speed breaker');
    expect(breakerWord(0)).toBe('0 speed breakers');
  });
  it('formats minutes and quality words', () => {
    expect(fmtMin(0.2)).toBe('1 min');
    expect(fmtMin(75)).toBe('1 h 15 min');
    expect(fmtMin(120)).toBe('2 h');
    expect([8, 6.5, 4.5, 2].map(qualityWord)).toEqual(['Smooth', 'Fair', 'Patchy', 'Poor']);
  });
});

describe('whyLine', () => {
  it('explains a slower recommended route by what it avoids', () => {
    const rs = [route('A', { duration_min: 20, breakers: { count: 9, positions: [], scored: true }, quality_mean: 5 }),
      route('B', { duration_min: 24, breakers: { count: 1, positions: [], scored: true }, quality_mean: 7, recommended: true })];
    expect(whyLine(rs)).toBe('Route B: 8 fewer speed breakers, smoother road than Route A, for 4 min more.');
  });
  it('says so when the best is also the fastest', () => {
    const rs = [route('A', { duration_min: 20, breakers: { count: 0, positions: [], scored: true }, recommended: true }), route('B', { duration_min: 25 })];
    expect(whyLine(rs)).toBe('Route A is the fastest and has the fewest speed breakers.');
    expect(whyLine([route('A', { recommended: true })])).toBeNull();
  });
});

describe('map data', () => {
  const rs = [route('A', { breakers: { count: 2, positions: [brk('x'), brk('y')], scored: true }, poor_stretches: [[[77.6, 12.9], [77.601, 12.9]], [[77.7, 12.9]]] }),
    route('B', { breakers: { count: 2, positions: [brk('y'), brk('z')], scored: true } }), route('C', { polyline: [[77.6, 12.9]] })];
  it('draws the selected route last and skips a one-point line', () => {
    const fc = routesFC(rs, 'A');
    expect(fc.features.map((f) => f.properties.id)).toEqual(['B', 'A']);
    expect(fc.features[1].properties.sel).toBe(1);
  });
  it('poor stretches of the selected route only, and other routes\' breakers once', () => {
    expect(poorFC(rs, 'A').features).toHaveLength(1);
    expect(poorFC(rs, 'B').features).toHaveLength(0);
    expect(otherBreakersFC(rs, 'A').features.map((f) => f.properties.id)).toEqual(['z']);
    expect(otherBreakersFC(rs, null).features.map((f) => f.properties.id)).toEqual(['x', 'y', 'z']);
    expect(selectedBreakersFC(rs, 'B').features.map((f) => f.properties.id)).toEqual(['y', 'z']);
    expect(selectedBreakersFC(rs, null).features).toHaveLength(0);
  });
});

describe('planRoute', () => {
  it('POSTs from/to and returns the plan', async () => {
    let seen: { url: string; init: RequestInit } | null = null;
    const plan = { routes: [route('A')], quality_source: 'SIMULATED' };
    const f = async (url: string, init: RequestInit) => { seen = { url, init }; return new Response(JSON.stringify(plan), { status: 200 }); };
    const out = await planRoute({ lat: 1, lon: 2 }, { lat: 3, lon: 4 }, f, '/v1');
    expect(out.quality_source).toBe('SIMULATED');
    expect(seen!.url).toBe('/v1/route');
    expect(seen!.init.method).toBe('POST');
    expect(JSON.parse(String(seen!.init.body))).toEqual({ from: { lat: 1, lon: 2 }, to: { lat: 3, lon: 4 } });
  });
  it('401 -> AuthRequiredError; an error body -> its message', async () => {
    await expect(planRoute({ lat: 1, lon: 2 }, { lat: 3, lon: 4 }, async () => new Response('{}', { status: 401 }), '/v1')).rejects.toBeInstanceOf(AuthRequiredError);
    await expect(planRoute({ lat: 1, lon: 2 }, { lat: 3, lon: 4 },
      async () => new Response(JSON.stringify({ error: { code: 'too_close', message: 'too close' } }), { status: 400 }), '/v1')).rejects.toThrow('too close');
  });
});

describe('drive coverage (mapped_frac)', () => {
  const und = (id: string, o: Partial<ScoredRoute> = {}) => route(id, { mapped_frac: 0, breakers: { count: 0, positions: [], scored: false }, ...o });
  it('says how much of a road is driven, or that it is not', () => {
    expect(breakerText(route('A', { mapped_frac: 0.68 }))).toBe('Speed breakers: 3 (68% of this road driven)');
    expect(breakerText(route('A', { mapped_frac: 1 }))).toBe('Speed breakers: 3');
    expect(breakerText(und('B'))).toBe('Not driven yet: no breaker data');
    expect(breakerText(route('A', { mapped_frac: 0.999 }))).toBe('Speed breakers: 3 (99% of this road driven)');
    expect(drivenPct(route('A', { mapped_frac: 0.002 }))).toBe(1);
    expect(routeLine(und('B'))).toBe('Route B · 12.3 km · 28 min · not driven yet · road quality 7.8/10');
  });
  it('never says an undriven road has the fewest speed breakers', () => {
    const fastestUndriven = [und('A', { duration_min: 20, recommended: true }), route('B', { duration_min: 25 })];
    const w1 = whyLine(fastestUndriven)!;
    expect(w1).toBe('Route A is the fastest; it is not driven yet, so it has no speed-breaker data (picked on time and simulated road quality).');
    expect(w1).not.toMatch(/fewest|fewer/);
    const slowerUndriven = [route('A', { duration_min: 20, breakers: { count: 9, positions: [], scored: true }, quality_mean: 5 }),
      und('B', { duration_min: 22, quality_mean: 7, recommended: true })];
    const w2 = whyLine(slowerUndriven)!;
    expect(w2).toBe('Route B: smoother road than Route A, for 2 min more. It is not driven yet, so it has no speed-breaker data.');
    expect(w2).not.toMatch(/fewer/);
  });
  it('a driven pick against a faster undriven road says why', () => {
    const rs = [und('A', { duration_min: 20 }), route('B', { duration_min: 24, recommended: true, breakers: { count: 2, positions: [], scored: true } })];
    expect(whyLine(rs)).toBe('Route B: a driven road with 2 speed breakers mapped; Route A is faster but not driven yet, so it has no speed-breaker data (Route B takes 4 min more).');
  });
  it('"fewest" is scoped to the driven roads when some are not', () => {
    const rs = [route('A', { duration_min: 20, breakers: { count: 1, positions: [], scored: true }, recommended: true }),
      route('B', { duration_min: 25, breakers: { count: 4, positions: [], scored: true } }), und('C', { duration_min: 26 })];
    expect(whyLine(rs)).toBe('Route A is the fastest and has the fewest speed breakers of the driven roads.');
  });
});

describe('planRoute errors', () => {
  it('429 rate_limited keeps its code', async () => {
    const f = async () => new Response(JSON.stringify({ error: { code: 'rate_limited', message: 'try again in 30 s' } }), { status: 429 });
    await expect(planRoute({ lat: 1, lon: 2 }, { lat: 3, lon: 4 }, f, '/v1')).rejects.toMatchObject({ status: 429, code: 'rate_limited' });
  });
});
