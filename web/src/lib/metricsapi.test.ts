import { describe, expect, it } from 'vitest';
import { detectRow, evalArms, fmtNum, loadMetrics, type Arm, type Evaluation } from './metricsapi';
import { AuthRequiredError } from './drivesapi';

// Hand-made fixtures (not a run's numbers).
const arm = (tp: number, fp: number, fn: number, perKm?: number): Arm => ({
  name: 'x', MAIN: { tp, fp, fn, precision: null, recall: null, f1: 0.5, fp_per_km: perKm }, ALL: { tp, fp, fn, precision: null, recall: null, f1: 0.5 },
});

describe('detectRow', () => {
  it('reads found x/breakers, real alerts x/alerts and false alarms per km', () => {
    expect(detectRow(arm(4, 1, 2, 0.123))).toEqual({ name: 'x', found: '4/6', real: '4/5', perKm: '0.12', f1: '0.50' });
    expect(detectRow(arm(0, 0, 3)).perKm).toBe('–');
  });
  it('formats numbers and blanks', () => {
    expect(fmtNum(12.345, 1)).toBe('12.3');
    expect(fmtNum(null)).toBe('–');
  });
});

describe('evalArms', () => {
  const ev = { method: 'm', drives: 4, main_breakers: 10, main_km: 6.54, rule: arm(9, 2, 1), model: arm(3, 0, 7) } as Evaluation;
  it('lists rule, model, then the offline GBT row only when present', () => {
    expect(evalArms(ev).map((r) => r.id)).toEqual(['rule', 'model']);
    expect(evalArms({ ...ev, gbt: arm(7, 2, 3) }).map((r) => r.id)).toEqual(['rule', 'model', 'gbt']);
  });
});

describe('loadMetrics', () => {
  const ok = { drives: { drives: 1 }, pipeline_runs: { total: 1 }, simulated_drives: {}, map: null, evaluation: null };
  it('returns the body on 200 and calls /metrics', async () => {
    let url = '';
    const m = await loadMetrics(async (u) => { url = u; return new Response(JSON.stringify(ok), { status: 200 }); }, 'http://api/v1');
    expect(url).toBe('http://api/v1/metrics');
    expect(m.drives.drives).toBe(1);
  });
  it('401 -> AuthRequiredError; other errors carry the server message', async () => {
    await expect(loadMetrics(async () => new Response('{}', { status: 401 }), 'http://api/v1')).rejects.toBeInstanceOf(AuthRequiredError);
    await expect(loadMetrics(async () => new Response(JSON.stringify({ error: { message: 'boom' } }), { status: 500 }), 'http://api/v1')).rejects.toThrow('boom');
  });
});
