// /navigate: pick a start and a destination (tap the map, or a preset place), "Find roads" asks POST /v1/route
// (docs/CONTRACTS.md §15) for up to three car routes, and each is scored by the speed breakers of the published pack
// (real drives, or SIMULATED when the pack says so; counted only on the part of a route recorded drives cover) and a
// SIMULATED road-quality field. A road under half driven shows "Not driven yet" / its driven share and is never
// recommended for its breaker count. All routes are drawn (the selected one bold in the theme's accent, the others
// muted), the selected route's breakers as icons, and one card per route. Every quality number is tagged SIMULATED.
import { useEffect, useRef, useState } from 'preact/hooks';
import { Marker, type GeoJSONSource, type Map as MlMap } from 'maplibre-gl';
import { useTheme } from '../theme/theme';
import { THEMES, type ThemeId } from '../theme/themes';
import { LiveMap } from '../components/LiveMap';
import { HazardIcon } from '../components/icons';
import { AuthRequiredError } from '../lib/drivesapi';
import { boundsOf } from '../lib/marks';
import {
  PRESETS, RouteError, selectedBreakersFC, breakerText, drivenPct, isDriven, fmtKm, fmtMin, otherBreakersFC, planRoute, poorFC, qualityWord, routesFC, whyLine,
  type LatLon, type RoutePlan, type ScoredRoute,
} from '../lib/routeapi';
import { PageHead } from './ui';
import './navigate.css';

type Slot = 'from' | 'to';
interface Pick extends LatLon { name: string }

const SRC_ROUTES = 'nav-routes', SRC_POOR = 'nav-poor', SRC_OTHER = 'nav-other-brk', SRC_SEL = 'nav-sel-brk';
const emptyFC = { type: 'FeatureCollection' as const, features: [] };
const START_CENTER: [number, number] = [77.665, 12.958];

/** Route colours per theme: the accent for the selected route, a muted line for the rest. */
function routePaint(t: ThemeId) {
  const c = THEMES[t].map.colours;
  if (t === 'vivid') return { accent: '#ffc72c', glow: '#ffc72c', muted: '#c9cdfb', casing: '#0d1142', bad: c.pothole };
  if (t === 'sign') return { accent: '#0A5BB4', glow: '#ffffff', muted: '#7d838c', casing: '#ffffff', bad: '#D21F26' };
  return { accent: '#5fe3bf', glow: '#5fe3bf', muted: '#6b7480', casing: '#0a0b0d', bad: c.rough };
}

function addNavLayers(map: MlMap, t: ThemeId) {
  const p = routePaint(t);
  for (const id of [SRC_ROUTES, SRC_POOR, SRC_OTHER, SRC_SEL]) if (!map.getSource(id)) map.addSource(id, { type: 'geojson', data: emptyFC });
  const add = (spec: Parameters<MlMap['addLayer']>[0]) => { if (!map.getLayer(spec.id)) map.addLayer(spec); };
  const sel = ['==', ['get', 'sel'], 1] as unknown as boolean;
  const line = { 'line-cap': 'round', 'line-join': 'round' } as const;
  const wide = t === 'vivid' ? 9 : t === 'sign' ? 7 : 5;
  add({ id: 'nav-route-case', type: 'line', source: SRC_ROUTES, layout: line,
    paint: { 'line-color': p.casing, 'line-width': ['case', sel, wide + 5, 6], 'line-opacity': ['case', sel, t === 'sign' ? 1 : 0.7, 0.55] } });
  add({ id: 'nav-route-glow', type: 'line', source: SRC_ROUTES, layout: line, filter: ['==', ['get', 'sel'], 1],
    paint: { 'line-color': p.glow, 'line-width': t === 'vivid' ? 24 : 14, 'line-blur': t === 'vivid' ? 12 : 8, 'line-opacity': t === 'sign' ? 0 : t === 'vivid' ? 0.45 : 0.3 } });
  add({ id: 'nav-route', type: 'line', source: SRC_ROUTES, layout: line,
    paint: { 'line-color': ['case', sel, p.accent, p.muted], 'line-width': ['case', sel, wide, t === 'vivid' ? 4.5 : 3.5], 'line-opacity': ['case', sel, 1, t === 'vivid' ? 1 : 0.85] } });
  add({ id: 'nav-poor', type: 'line', source: SRC_POOR, layout: { 'line-cap': 'butt', 'line-join': 'round' },
    paint: { 'line-color': p.bad, 'line-width': wide - 1, 'line-dasharray': [1.2, 1] } });
  // breakers as map circles, not DOM icons: a route can cross 20+ of them, and at city zoom icons pile up
  const brk = THEMES[t].map.colours.breaker;
  add({ id: 'nav-other-brk', type: 'circle', source: SRC_OTHER,
    paint: { 'circle-radius': 3.5, 'circle-color': brk, 'circle-stroke-color': p.casing, 'circle-stroke-width': 1, 'circle-opacity': 0.75 } });
  add({ id: 'nav-sel-brk-halo', type: 'circle', source: SRC_SEL,
    paint: { 'circle-radius': 11, 'circle-color': brk, 'circle-opacity': t === 'sign' ? 0 : 0.25, 'circle-blur': 0.6 } });
  add({ id: 'nav-sel-brk', type: 'circle', source: SRC_SEL,
    paint: { 'circle-radius': t === 'vivid' ? 7 : 6, 'circle-color': brk, 'circle-stroke-color': t === 'sign' ? '#ffffff' : p.casing, 'circle-stroke-width': 2 } });
}

function pinEl(text: string, cls: string): HTMLDivElement {
  const el = document.createElement('div');
  el.className = `sba-end ${cls} nav-pin`;
  el.textContent = text;
  el.style.zIndex = '3';
  return el;
}

/** Two pins joined by a winding road, in currentColor like the other stage icons. */
function RouteGlyph({ size }: { size: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" aria-hidden="true">
      <path d="M9 31c0-7 22-4 22-12S13 15 13 9" fill="none" stroke="currentColor" stroke-width="3.4" stroke-linecap="round" stroke-dasharray="0.1 6.2" />
      <circle cx="9" cy="31" r="4.2" fill="currentColor" />
      <path d="M13 3.5a5.5 5.5 0 0 1 5.5 5.5c0 4.2-5.5 9.5-5.5 9.5S7.5 13.2 7.5 9A5.5 5.5 0 0 1 13 3.5z" fill="currentColor" />
      <circle cx="13" cy="9" r="2" fill="var(--sba-bg)" />
    </svg>
  );
}

/** The Home card for this page (pages/home.tsx renders it under the three stages). */
export function NavigateCard() {
  return (
    <a class="app-stage nav-stage" data-stage="navigate" href="/navigate" data-testid="stage-navigate">
      <span class="app-stage__ic"><RouteGlyph size={40} /></span>
      <span class="app-stage__txt"><b>Navigate</b><span>Pick the road with the fewest speed breakers</span></span>
      <span class="app-stage__go" aria-hidden="true" />
    </a>
  );
}

function QualityBar({ q }: { q: number }) {
  return <span class="nav-qbar" aria-hidden="true"><i style={{ width: `${Math.max(4, Math.min(100, q * 10))}%` }} data-q={qualityWord(q).toLowerCase()} /></span>;
}

function RouteCard({ r, sel, onPick, routesSim, brkSim }: { r: ScoredRoute; sel: boolean; onPick: () => void; routesSim: boolean; brkSim: boolean }) {
  const t = useTheme();
  const n = r.breakers.count;
  const pct = drivenPct(r);
  return (
    <li>
      <button type="button" class={`nav-card${sel ? ' is-sel' : ''}${r.recommended ? ' is-rec' : ''}`} aria-pressed={sel} onClick={onPick}
        data-testid="nav-card" data-route={r.id} data-breakers={n} data-driven-pct={pct} data-recommended={r.recommended ? '1' : '0'}>
        <span class="nav-card__top">
          <b class="nav-card__name">{r.label}</b>
          {r.recommended && <span class="nav-badge">Best road</span>}
          <span class="nav-card__time">{fmtMin(r.duration_min)}</span>
        </span>
        <span class="nav-card__stats">
          <span><b>{fmtKm(r.distance_km)}</b> km</span>
          <span class={`nav-brk${n === 0 ? ' is-zero' : ''}${pct === 0 ? ' is-nodata' : ''}`} data-testid="nav-brk" title={breakerText(r)}>
            <HazardIcon kind="breaker" variant="filled" size={t === 'sign' ? 20 : 18} theme={t} />
            {pct === 0 ? <span>Not driven yet: no breaker data</span>
              : <span>Speed breakers: <b>{n}</b>{pct < 100 ? ` (${pct}% of this road driven)` : ''}</span>}
          </span>
        </span>
        <span class="nav-card__q">
          <span class="nav-card__qtxt">Road quality <b>{r.quality_mean.toFixed(1)}</b>/10 · {qualityWord(r.quality_mean)}{r.poor_km >= 0.05 ? ` · ${fmtKm(r.poor_km)} km poor` : ''}</span>
          <QualityBar q={r.quality_mean} />
        </span>
        <span class="nav-card__tags">
          <span class="nav-sim" data-testid="nav-sim-quality">Simulated road quality</span>
          {brkSim && pct > 0 && <span class="nav-sim" data-testid="nav-sim-breakers">Simulated speed breakers</span>}
          {!isDriven(r) && pct > 0 && <span class="nav-sim nav-sim--soft" data-testid="nav-few-driven">Too little driven to rank by breakers</span>}
          {routesSim && r.geometry === 'recorded-drive' && <span class="nav-sim nav-sim--soft">Path of a recorded drive · simulated route</span>}
          {routesSim && r.geometry !== 'recorded-drive' && <span class="nav-sim nav-sim--soft">Simulated route (offline)</span>}
          {r.via && r.geometry !== 'recorded-drive' && <span class="nav-via">via {r.via}</span>}
        </span>
      </button>
    </li>
  );
}

export function NavigatePage() {
  const t = useTheme();
  const [from, setFrom] = useState<Pick | null>(null);
  const [to, setTo] = useState<Pick | null>(null);
  const [slot, setSlot] = useState<Slot>('from');
  const [plan, setPlan] = useState<RoutePlan | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const map = useRef<MlMap | null>(null);
  const pins = useRef<{ from?: Marker; to?: Marker }>({});
  const latest = useRef({ slot, plan, selected, t });
  latest.current = { slot, plan, selected, t };

  const setPoint = (s: Slot, p: Pick) => {
    if (s === 'from') setFrom(p); else setTo(p);
    setPlan(null); setSelected(null); setErr(null);
    setSlot('to'); // after either pick, the next tap sets the destination
  };

  const onReady = (m: MlMap) => {
    map.current = m;
    const refresh = () => { try { addNavLayers(m, latest.current.t); } catch (e) { console.warn('nav layers', e); } pushData(); };
    m.on('style.load', refresh);
    refresh();
    m.on('click', (e) => {
      const s = latest.current.slot;
      setPoint(s, { lat: +e.lngLat.lat.toFixed(6), lon: +e.lngLat.lng.toFixed(6), name: 'Point on the map' });
    });
    setReady(true);
  };

  function pushData() {
    const m = map.current;
    if (!m) return;
    const { plan: p, selected: s } = latest.current;
    const rs = p?.routes ?? [];
    (m.getSource(SRC_ROUTES) as GeoJSONSource | undefined)?.setData(routesFC(rs, s));
    (m.getSource(SRC_POOR) as GeoJSONSource | undefined)?.setData(poorFC(rs, s));
    (m.getSource(SRC_OTHER) as GeoJSONSource | undefined)?.setData(otherBreakersFC(rs, s));
    (m.getSource(SRC_SEL) as GeoJSONSource | undefined)?.setData(selectedBreakersFC(rs, s));
  }
  useEffect(pushData, [plan, selected, ready]);
  // a theme swap restyles the map; the layers come back on style.load with the new theme's colours
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    for (const id of ['nav-route-case', 'nav-route-glow', 'nav-route', 'nav-poor', 'nav-other-brk', 'nav-sel-brk-halo', 'nav-sel-brk']) if (m.getLayer(id)) m.removeLayer(id);
    try { addNavLayers(m, t); pushData(); } catch { /* style still loading: style.load re-adds */ }
  }, [t]);

  // start / destination pins
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    for (const [k, p, label, cls] of [['from', from, 'Start', 'sba-end--start'], ['to', to, 'Destination', 'sba-end--end']] as const) {
      const have = pins.current[k];
      if (!p) { have?.remove(); pins.current[k] = undefined; continue; }
      if (have) have.setLngLat([p.lon, p.lat]);
      else pins.current[k] = new Marker({ element: pinEl(label, cls), anchor: 'bottom', offset: [0, -4] }).setLngLat([p.lon, p.lat]).addTo(m);
    }
    if (!plan && (from || to)) {
      const pts = [from, to].filter(Boolean).map((p) => [p!.lon, p!.lat] as [number, number]);
      const b = boundsOf(pts);
      if (b && pts.length === 2) m.fitBounds(b, { padding: 70, maxZoom: 15, duration: 400 });
      else if (pts.length === 1) m.easeTo({ center: pts[0], duration: 400 });
    }
  }, [from, to, ready]);

  // fit every route once a plan arrives
  useEffect(() => {
    const m = map.current;
    if (!m || !plan) return;
    const b = boundsOf(plan.routes.flatMap((r) => r.polyline));
    if (b) m.fitBounds(b, { padding: { top: 64, bottom: 40, left: 52, right: 52 }, maxZoom: 16, duration: 500 });
  }, [plan]);

  const find = async () => {
    if (!from || !to) return;
    setBusy(true); setErr(null);
    try {
      const p = await planRoute({ lat: from.lat, lon: from.lon }, { lat: to.lat, lon: to.lon });
      setPlan(p);
      setSelected(p.routes.find((r) => r.recommended)?.id ?? p.routes[0]?.id ?? null);
    } catch (e) {
      if (e instanceof AuthRequiredError) return;
      const m = (e as Error)?.message || String(e);
      if (e instanceof RouteError && e.code === 'rate_limited') { setErr(`Too many route searches for now: ${m}.`); return; }
      setErr(e instanceof TypeError || /failed to fetch|networkerror|abort/i.test(m)
        ? 'Offline or the server is unreachable. Try again when you have signal.' : `Could not find roads (${m}).`);
    } finally { setBusy(false); }
  };

  const swap = () => { setFrom(to); setTo(from); setPlan(null); setSelected(null); };

  const sel = plan?.routes.find((r) => r.id === selected) ?? null;
  const why = plan ? whyLine(plan.routes) : null;
  const routesSim = plan?.routes_source === 'SIMULATED';
  const prov = plan?.breakers_source.provenance ?? null;
  const brkSim = prov === 'SIMULATED';
  const nDrives = plan?.coverage?.n_drives;

  return (
    <main class="app nav" data-testid="navigate">
      <PageHead back="/" title="Navigate"
        sub={<><span>Pick the road with the fewest speed breakers</span><span class="nav-sim" title="Road quality on this page is simulated">Simulated road quality</span>
          {brkSim && <span class="nav-sim" title="The published pack was built from simulated drives">Simulated speed breakers</span>}</>} />

      <div class="nav-slots" role="group" aria-label="Start and destination">
        {(['from', 'to'] as const).map((s) => {
          const p = s === 'from' ? from : to;
          return (
            <button type="button" class={`nav-slot${slot === s ? ' is-on' : ''}`} data-slot={s} aria-pressed={slot === s}
              onClick={() => setSlot(s)} data-testid={`nav-slot-${s}`}>
              <i class={`nav-dot nav-dot--${s}`} aria-hidden="true" />
              <span class="nav-slot__k">{s === 'from' ? 'Start' : 'Destination'}</span>
              <span class="nav-slot__v">{p ? p.name : slot === s ? 'Tap the map or a place below' : 'Not set'}</span>
            </button>
          );
        })}
        <button type="button" class="app-iconbtn nav-swap" onClick={swap} disabled={!from && !to} aria-label="Swap start and destination">⇅</button>
      </div>

      <div class="app-chips nav-presets" role="group" aria-label={`Set ${slot === 'from' ? 'start' : 'destination'} to a place`}>
        {PRESETS.map((p) => {
          const on = (slot === 'from' ? from : to)?.name === p.name;
          return (
            <button type="button" class={`app-chip${on ? ' is-on' : ''}`} onClick={() => setPoint(slot, { lat: p.lat, lon: p.lon, name: p.name })}
              data-testid="nav-preset" data-place={p.id}>{p.name}</button>
          );
        })}
      </div>

      <div class="dd-map nav-map" data-testid="nav-map" data-map-ready={ready ? '1' : '0'} data-routes={plan?.routes.length ?? 0}>
        <LiveMap fix={null} follow={false} headingUp={false} pitch={0} zoom={12.6} center={START_CENTER}
          showRecenter={false} freshMs={0} onReady={onReady} />
        {!plan && <div class="nav-maphint" aria-hidden="true">Tap the map to set the {slot === 'from' ? 'start' : 'destination'}</div>}
      </div>

      <button type="button" class="app-btn app-btn--primary app-btn--wide nav-find" disabled={!from || !to || busy} onClick={find} data-testid="nav-find">
        {busy ? 'Finding roads…' : plan ? 'Find roads again' : 'Find roads'}
      </button>

      {err && <div class="app-errbox" role="alert"><p class="app-err">{err}</p></div>}

      {plan && (
        <section data-testid="nav-results">
          {why && <p class="nav-why" data-testid="nav-why">{why}</p>}
          <ul class="nav-cards">
            {plan.routes.map((r) => <RouteCard key={r.id} r={r} sel={r.id === selected} routesSim={routesSim} brkSim={brkSim} onPick={() => setSelected(r.id)} />)}
          </ul>
          <div class="nav-legend" aria-label="Map key">
            <span><i class="nav-key nav-key--sel" />Selected route</span>
            <span><i class="nav-key nav-key--other" />Other routes</span>
            <span><i class="nav-key nav-key--poor" />Poor road (simulated)</span>
            <span><i class="nav-key nav-key--brk" />Speed breaker ({brkSim ? 'simulated' : 'mapped'})</span>
          </div>
          <p class="app-note nav-foot" data-testid="nav-foot">
            {prov == null ? 'Speed breakers: no map pack is published yet.'
              : brkSim ? <>Speed breakers: <b>{plan.breakers_source.n_breakers_in_pack} SIMULATED</b> (the published pack was built from simulated drives)</>
              : `Speed breakers: ${plan.breakers_source.n_breakers_in_pack} mapped from recorded drives`}
            {plan.breakers_source.pack_version ? ` (pack ${plan.breakers_source.pack_version})` : ''}, counted within 20 m of a route in its direction of travel,
            {' '}only on the part of a route within 30 m of a recorded drive{nDrives != null ? ` (${nDrives} drive${nDrives === 1 ? '' : 's'} so far)` : ''}.
            {' '}A road less than half driven has no breaker ranking: it is compared on time and simulated road quality only.
            {' '}<b>Road quality is SIMULATED</b> (a synthetic field, not measured yet).
            {' '}{routesSim ? <><b>Routes are SIMULATED</b> on this server (offline: no Amazon Location).</> : 'Routes: Amazon Location Service.'}
            {' '}Best road = lowest {plan.scoring.formula}.
          </p>
        </section>
      )}
      {!plan && !err && <p class="app-note">{from && to ? 'Ready: tap Find roads.' : 'Set a start and a destination: tap the map, or pick a place.'}</p>}
    </main>
  );
}
