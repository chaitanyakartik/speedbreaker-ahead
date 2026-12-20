// /metrics (both logins; docs/CONTRACTS.md §16): what the project has recorded and mapped, and how well the detector
// finds breakers (breaker rule vs the ML model, leave-one-drive-out). Every number comes from GET /v1/metrics.
import { useEffect, useState } from 'preact/hooks';
import { PageHead } from './ui';
import { AuthRequiredError } from '../lib/drivesapi';
import { detectRow, fmtNum, loadMetrics, type Metrics } from '../lib/metricsapi';
import './metrics.css';

function Tile({ k, v, unit, note, id }: { k: string; v: string; unit?: string; note?: string; id: string }) {
  return (
    <div class="mx-tile" data-testid={`metric-${id}`}>
      <span class="mx-tile__k">{k}</span>
      <span class="mx-tile__v"><b>{v}</b>{unit && <small>{unit}</small>}</span>
      {note && <span class="mx-tile__note">{note}</span>}
    </div>
  );
}

export function MetricsCard() {
  return (
    <a class="app-stage mx-stage" data-stage="metrics" href="/metrics" data-testid="stage-metrics">
      <span class="app-stage__ic mx-glyph" aria-hidden="true"><i /><i /><i /></span>
      <span class="app-stage__txt"><b>Metrics</b><span>Kilometres recorded, breakers mapped, how well it detects</span></span>
      <span class="app-stage__go" aria-hidden="true" />
    </a>
  );
}

export function MetricsPage() {
  const [m, setM] = useState<Metrics | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    loadMetrics().then((x) => { if (live) setM(x); })
      .catch((e) => { if (live) setErr(e instanceof AuthRequiredError ? 'Log in again to see the metrics.' : `Could not load the metrics: ${e?.message ?? e}`); });
    return () => { live = false; };
  }, []);

  const d = m?.drives;
  const runs = m?.pipeline_runs;
  const ev = m?.evaluation;
  const sim = m?.simulated_drives;
  return (
    <main class="app mx" data-testid="metrics">
      <PageHead back="/" title="Metrics" sub={<span>From the recorded drives and the published map</span>} />
      {err && <div class="app-errbox"><p class="app-err">{err}</p></div>}
      {!m && !err && <p class="app-note" data-testid="metrics-loading">Loading…</p>}
      {m && d && runs && (
        <>
          <section class="mx-tiles" aria-label="Totals">
            <Tile id="km" k="Kilometres recorded" v={fmtNum(d.km, 1)} unit="km"
              note={`${fmtNum(d.hours, 1)} h of driving${d.km_missing ? ` · ${d.km_missing} drive(s) had no GPS distance` : ''}`} />
            <Tile id="drives" k="Drives processed" v={fmtNum(d.drives_processed)} note={`${fmtNum(d.drives)} uploaded`} />
            <Tile id="breakers" k="Breakers mapped" v={m.map ? fmtNum(m.map.breakers) : '–'}
              note={m.map ? `${fmtNum(m.map.breakers_by_state.confirmed ?? 0)} confirmed${m.map.provenance === 'SIMULATED' ? ' · SIMULATED pack' : ''}` : 'No map published yet'} />
            <Tile id="runs" k="Pipeline runs succeeded" v={`${fmtNum(runs.succeeded)}/${fmtNum(runs.total)}`}
              note={runs.failed ? `${runs.failed} failed` : 'none failed'} />
          </section>
          {sim && sim.drives > 0 && <p class="app-note">Not counted above: {sim.drives} SIMULATED drive(s), {fmtNum(sim.km, 1)} km.</p>}

          <h2 class="app-h2">How well it detects</h2>
          {ev ? (
            <div class="mx-card">
              <table class="mx-table" data-testid="metrics-eval">
                <thead><tr><th scope="col">Detector</th><th scope="col">Found</th><th scope="col">Alerts real</th><th scope="col">False alarms per km</th></tr></thead>
                <tbody>
                  {[{ a: ev.rule, label: 'Breaker rule (on the map)', id: 'rule' }, { a: ev.model, label: 'ML model (logistic regression)', id: 'model' }].map(({ a, label, id }) => {
                    const r = detectRow(a);
                    return (
                      <tr data-testid={`eval-${id}`}>
                        <th scope="row">{label}</th>
                        <td><b>{r.found}</b></td>
                        <td><b>{r.real}</b></td>
                        <td><b>{r.perKm}</b></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              <p class="mx-foot">Leave-one-drive-out on {ev.drives} labelled drives; {ev.main_breakers} main-road breakers, small test.
                {' '}Main roads (20 km/h and up), {fmtNum(ev.main_km, 2)} km. The breaker rule decides what the map shows; the ML model is a second opinion.</p>
            </div>
          ) : <p class="app-note">No evaluation shipped with this build.</p>}
        </>
      )}
    </main>
  );
}
