// The recording phase's live panel: flat-road calibration + live bump feed (lib/live.ts, lib/livesession.ts).
// Every button here stays tappable while moving (like the label pad): calibration has to be done at road speed.
import { useEffect, useRef, useState } from 'preact/hooks';
import { kindWord, live, useLive, clearCalibration } from '../lib/livesession';
import type { Calibration, LiveEvent } from '../lib/live';

const GRADE_CLS = ['', 'g1', 'g2', 'g3'];

function ago(tMono: number): string {
  const s = Math.max(0, Math.round((performance.now() - tMono) / 1000));
  return s < 60 ? `${s}s ago` : `${Math.floor(s / 60)}m${String(s % 60).padStart(2, '0')}s ago`;
}

function CalSummary({ c }: { c: Calibration | null }) {
  if (!c) return <p class="dim small" data-testid="cal-none">Not calibrated for this vehicle and mount: live feed uses a running background.</p>;
  const when = new Date(c.at_epoch_ms);
  return (
    <p class="small" data-testid="cal-summary">
      Baseline <b class="mono">σ {c.sigma_mps2.toFixed(2)}</b> m/s² · trigger <b class="mono">{c.threshold_mps2.toFixed(2)}</b> m/s² ·{' '}
      <span class={`calq ${c.quality}`}>{c.quality}</span> · {c.mode === 'vertical' ? 'vertical axis' : 'magnitude'}
      {c.speed_kmh_median != null ? ` · at ${c.speed_kmh_median.toFixed(0)} km/h` : ''}
      <span class="dim"> · {when.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span>
    </p>
  );
}

export function CalibratePanel({ compact }: { compact?: boolean }) {
  const L = useLive();
  const [dur, setDur] = useState(15);
  const [, tick] = useState(0);
  useEffect(() => {
    if (!L.cal) return;
    const id = setInterval(() => tick((n) => n + 1), 200);
    return () => clearInterval(id);
  }, [L.cal]);

  if (L.cal) {
    const p = L.calProgress();
    const left = Math.max(0, Math.ceil(L.cal.durationS * (1 - p)));
    return (
      <div class="card calcard calrun" data-testid="cal-running">
        <h3 style="margin:0">Calibrating… {left}s</h3>
        <div class="calbar"><span style={`width:${(p * 100).toFixed(0)}%`} /></div>
        <p class="small">Keep a steady speed (20–40 km/h) on a smooth, flat road. Don't touch the phone.</p>
        <p class="dim small mono">{L.cal.samples.length} samples</p>
        <button type="button" onClick={() => live.cancelCalibration()}>Cancel</button>
      </div>
    );
  }
  if (L.lastCalResult) {
    const c = L.lastCalResult;
    return (
      <div class={`card calcard calres ${c.quality}`} data-testid="cal-result">
        <h3 style="margin:0">Calibration: <span class={`calq ${c.quality}`}>{c.quality}</span></h3>
        <div class="sumgrid">
          <div><b class="mono">{c.sigma_mps2.toFixed(3)}</b><span>σ m/s²</span></div>
          <div><b class="mono">{c.threshold_mps2.toFixed(2)}</b><span>trigger m/s²</span></div>
          <div><b class="mono">{c.peak_abs_mps2.toFixed(2)}</b><span>peak m/s²</span></div>
          <div><b class="mono">{c.speed_kmh_median != null ? c.speed_kmh_median.toFixed(0) : '—'}</b><span>km/h</span></div>
          <div><b class="mono">{c.hz != null ? c.hz.toFixed(0) : '—'}</b><span>Hz</span></div>
          <div><b class="mono">{c.tilt_spread_deg != null ? c.tilt_spread_deg.toFixed(1) : '—'}°</b><span>wobble</span></div>
        </div>
        {c.warnings.map((w) => <p class="warnbox small">{w}</p>)}
        <div class="row">
          <button type="button" class="primary" onClick={() => live.acceptCalibration(true)} data-testid="cal-keep">Keep</button>
          <button type="button" onClick={() => live.acceptCalibration(false)} data-testid="cal-discard">Discard</button>
        </div>
      </div>
    );
  }
  return (
    <div class="card calcard" data-testid="cal-idle">
      {!compact && <h3 style="margin-top:0">Flat-road calibration</h3>}
      <CalSummary c={L.calib} />
      <div class="row calrow">
        <div class="seg" role="radiogroup" aria-label="Calibration length">
          {[10, 15, 20].map((s) => (
            <button type="button" role="radio" aria-checked={dur === s} class={dur === s ? 'on' : ''} onClick={() => setDur(s)}>{s}s</button>
          ))}
        </div>
        <button type="button" class="primary" onClick={() => live.startCalibration(dur)} data-testid="cal-start">
          {L.calib ? 'Recalibrate' : 'Calibrate'}: flat road now
        </button>
        {L.calib && !compact && <button type="button" class="dim" onClick={() => { clearCalibration(live.vehicle, live.mount); live.configure(live.vehicle, live.mount); }}>Forget</button>}
      </div>
    </div>
  );
}

/** |vertical| over the last 10 s with the trigger line. */
function Strip() {
  const L = useLive();
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const cv = ref.current;
    const det = L.det;
    if (!cv || !det) return;
    const dpr = window.devicePixelRatio || 1;
    const w = cv.clientWidth, h = cv.clientHeight;
    if (cv.width !== Math.round(w * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
    const g = cv.getContext('2d');
    if (!g) return;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    const tr = det.trace;
    const thr = det.threshold();
    const ymax = Math.max(thr * 2, 3);
    const tEnd = tr.length ? tr[tr.length - 1].t : 0;
    const yOf = (v: number) => h / 2 - (v / ymax) * (h / 2);
    g.strokeStyle = 'rgba(255,190,60,0.7)'; g.setLineDash([4, 4]); g.lineWidth = 1;
    for (const v of [thr, -thr]) { g.beginPath(); g.moveTo(0, yOf(v)); g.lineTo(w, yOf(v)); g.stroke(); }
    g.setLineDash([]);
    g.strokeStyle = '#7cc7ff'; g.lineWidth = 1.5; g.beginPath();
    tr.forEach((q, i) => {
      const x = w - ((tEnd - q.t) / 10000) * w;
      const y = yOf(Math.max(-ymax, Math.min(ymax, q.y)));
      if (i === 0) g.moveTo(x, y); else g.lineTo(x, y);
    });
    g.stroke();
  });
  return <canvas ref={ref} class="strip" aria-label="Live vertical acceleration, last 10 s" />;
}

function EventRow({ e }: { e: LiveEvent }) {
  const quiet = e.tags.find((t) => t.startsWith('quiet:'));
  return (
    <li class={`ev ${GRADE_CLS[e.grade]} ${quiet ? 'quiet' : ''}`} data-testid="live-event">
      <span class={`gbadge ${GRADE_CLS[e.grade]}`}>{e.grade}</span>
      <span class="evkind">{kindWord(e.kind)}</span>
      <span class="mono small">{e.jolt_peak.toFixed(1)} m/s²{e.x_baseline != null ? ` · ${e.x_baseline.toFixed(0)}×` : ''}</span>
      <span class="mono small dim">{e.speed_kmh != null ? `${e.speed_kmh.toFixed(0)} km/h` : '— km/h'}{e.hit_len_m != null ? ` · ${e.hit_len_m.toFixed(1)} m` : ''}</span>
      <span class="dim small">{ago(e.t_mono_ms)}{quiet ? ` · ${quiet.slice(6)}` : ''}{e.tags.includes('slow') ? ' · slow' : ''}</span>
    </li>
  );
}

export function LiveFeed() {
  const L = useLive();
  const [, tick] = useState(0);
  useEffect(() => { const id = setInterval(() => tick((n) => n + 1), 1000); return () => clearInterval(id); }, []);
  const last = L.events[0];
  const counts = L.events.reduce((m, e) => { m[e.kind] = (m[e.kind] ?? 0) + 1; return m; }, {} as Record<string, number>);
  const fresh = last && performance.now() - last.t_mono_ms < 6000;
  return (
    <div class="livefeed" data-testid="live-feed">
      <div class="row" style="justify-content:space-between;align-items:center">
        <h3 style="margin:0">Live feed</h3>
        <label class="toggle small" style="margin:0">
          <input type="checkbox" checked={L.speak} onChange={(e) => live.setSpeak((e.target as HTMLInputElement).checked)} />
          <span>Speak</span>
        </label>
      </div>
      <Strip />
      {last ? (
        <div class={`card evbig ${GRADE_CLS[last.grade]} ${fresh ? 'fresh' : ''}`} data-testid="live-last">
          <div class="evbig-kind">{kindWord(last.kind)}</div>
          <div class="evbig-grade">Severity {last.grade}<span class="dim">/3</span></div>
          <div class="mono small">
            peak {last.jolt_peak.toFixed(1)} m/s² · front {last.jolt_front.toFixed(1)} · q {last.q_mps2.toFixed(1)}
            {last.x_baseline != null ? ` · ${last.x_baseline.toFixed(0)}× baseline` : ''}
          </div>
          <div class="dim small">
            {last.speed_kmh != null ? `${last.speed_kmh.toFixed(0)} km/h` : 'no GPS speed'}
            {last.hit_len_m != null ? ` · ${last.hit_len_m.toFixed(1)} m long` : ''} · {last.first === 'up' ? 'up first' : 'down first'} · {ago(last.t_mono_ms)}
            {last.tags.length ? ` · ${last.tags.join(', ')}` : ''}
          </div>
        </div>
      ) : (
        <p class="dim small" data-testid="live-empty">No bumps yet. Trigger {L.det ? L.det.threshold().toFixed(2) : '—'} m/s².</p>
      )}
      {L.events.length > 1 && (
        <ul class="evlist">{L.events.slice(1, 7).map((e) => <EventRow e={e} />)}</ul>
      )}
      <p class="dim small">
        {L.events.length} event{L.events.length === 1 ? '' : 's'}
        {Object.keys(counts).length ? `: ${Object.entries(counts).map(([k, n]) => `${n} ${kindWord(k).toLowerCase()}`).join(', ')}` : ''}.
        {' '}"Pothole" is a guess from a down-first jolt; the saved drive is re-checked by the full detector later.
      </p>
    </div>
  );
}

/** One-line latest event + calibration state, kept above the label pad so the pad and Stop stay on screen. */
export function LiveLast() {
  const L = useLive();
  const [, tick] = useState(0);
  useEffect(() => { const id = setInterval(() => tick((n) => n + 1), 1000); return () => clearInterval(id); }, []);
  const e = L.events[0];
  const fresh = e && performance.now() - e.t_mono_ms < 6000;
  return (
    <div class={`card livelast ${e ? GRADE_CLS[e.grade] : ''} ${fresh ? 'fresh' : ''}`} data-testid="live-top"
      onClick={() => document.querySelector('.livefeed')?.scrollIntoView({ behavior: 'smooth' })}>
      {e ? (
        <>
          <span class={`gbadge ${GRADE_CLS[e.grade]}`}>{e.grade}</span>
          <span class="ll-kind">{kindWord(e.kind)}</span>
          <span class="mono small">{e.jolt_peak.toFixed(1)} m/s²{e.x_baseline != null ? ` · ${e.x_baseline.toFixed(0)}×` : ''}</span>
          <span class="dim small">{ago(e.t_mono_ms)} · {L.events.length} total</span>
        </>
      ) : (
        <span class="dim small">Live: no bumps yet · {L.calib ? `calibrated (${L.calib.quality})` : 'not calibrated (scroll down)'}</span>
      )}
    </div>
  );
}
