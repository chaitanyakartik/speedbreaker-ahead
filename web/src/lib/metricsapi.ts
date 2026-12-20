// GET /v1/metrics (docs/CONTRACTS.md §16) and the pure helpers the /metrics page draws with. Every number on the page
// comes from this reply: the store's drives and runs, the published pack, and the ML model's evaluation block.
import { authHeader, authUrl, handleAuthStatus } from './auth';
import { AuthRequiredError } from './drivesapi';

export interface DriveTotals { drives: number; drives_processed: number; drives_failed: number; km: number; km_missing: number; hours: number }
export interface Counts { tp: number; fp: number; fn: number; fp_pothole_tap?: number; precision: number | null; recall: number | null; f1: number; fp_per_km?: number }
export interface Arm { name: string; MAIN: Counts; ALL: Counts }
export interface Evaluation {
  method: string; drives: number; main_breakers: number; main_km: number;
  rule: Arm; model: Arm; gbt?: Arm; model_version?: string; trained_on?: string[]; created?: string;
}
export interface Metrics {
  drives: DriveTotals;
  simulated_drives: DriveTotals;
  pipeline_runs: { succeeded: number; failed: number; running: number; other: number; total: number };
  map: { breakers: number; breakers_by_state: Record<string, number>; hazards: number; pack_version: string | null; provenance: string | null; generated_at: string | null; as_of_ms?: number | null } | null;
  evaluation: Evaluation | null;
}

export class MetricsError extends Error { constructor(public status: number, msg: string) { super(msg); this.name = 'MetricsError'; } }

type Fetch = (url: string, init: RequestInit) => Promise<Response>;

export async function loadMetrics(f: Fetch = (u, i) => fetch(u, i), base?: string): Promise<Metrics> {
  const r = await f(authUrl('metrics', base), { headers: { ...authHeader(), 'ngrok-skip-browser-warning': '1' } });
  if (r.status === 401) { handleAuthStatus(401); throw new AuthRequiredError(); }
  let body: unknown = null;
  try { body = await r.json(); } catch { body = null; }
  if (!r.ok) {
    const e = (body as { error?: { message?: string } } | null)?.error;
    throw new MetricsError(r.status, e?.message ?? `HTTP ${r.status}`);
  }
  const m = body as Partial<Metrics> | null;
  if (!m || !m.drives || !m.pipeline_runs) throw new MetricsError(r.status, 'the server answered without metrics');
  return m as Metrics;
}

/** One row of the "How well it detects" table, in words a judge reads at a glance (MAIN band). */
export interface DetectRow { name: string; found: string; real: string; perKm: string; f1: string }
export function detectRow(a: Arm): DetectRow {
  const c = a.MAIN;
  return {
    name: a.name,
    found: `${c.tp}/${c.tp + c.fn}`,
    real: `${c.tp}/${c.tp + c.fp}`,
    perKm: c.fp_per_km == null ? '–' : c.fp_per_km.toFixed(2),
    f1: c.f1.toFixed(2),
  };
}

/** The rows of the table, in order: the rule (the gate), the shipped LR model, and the offline GBT row when present. */
export function evalArms(ev: Evaluation): { a: Arm; label: string; id: string }[] {
  const rows = [{ a: ev.rule, label: 'Breaker rule (on the map)', id: 'rule' }, { a: ev.model, label: 'ML model (logistic regression)', id: 'model' }];
  if (ev.gbt) rows.push({ a: ev.gbt, label: 'Gradient-boosted trees (offline only)', id: 'gbt' });
  return rows;
}

export function fmtNum(x: number | null | undefined, digits = 0): string {
  if (x == null || !Number.isFinite(x)) return '–';
  return x.toLocaleString('en-IN', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}
