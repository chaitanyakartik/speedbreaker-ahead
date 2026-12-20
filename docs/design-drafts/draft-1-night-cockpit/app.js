// Static mock: fake data only, no app code. Hash selects the screen: #live, #survey, #crash.
import { Map as MlMap, Marker, setWorkerUrl } from './vendor/maplibre-gl.mjs';
import { ICON, sevTicks } from './icons.js';
import { ROAD } from './road.js';

setWorkerUrl(new URL('./vendor/maplibre-gl-worker.mjs', import.meta.url).href);

const C = { breaker: '#f5b440', pothole: '#b56cf0', bad: '#f0697a', good: '#5fe3bf', you: '#d3ecf8' };

// ---------- geometry along the real road ----------
const R = 6371008.8, rad = (d) => (d * Math.PI) / 180, deg = (r) => (r * 180) / Math.PI;
const dist = (a, b) => {
  const x = rad(b[0] - a[0]) * Math.cos(rad((a[1] + b[1]) / 2)), y = rad(b[1] - a[1]);
  return Math.hypot(x, y) * R;
};
const cum = [0];
for (let i = 1; i < ROAD.length; i++) cum.push(cum[i - 1] + dist(ROAD[i - 1], ROAD[i]));
const seg = (m) => { let i = 1; while (i < ROAD.length - 1 && cum[i] < m) i++; return i; };
function at(m) {
  const i = seg(m), a = ROAD[i - 1], b = ROAD[i], t = Math.max(0, Math.min(1, (m - cum[i - 1]) / (cum[i] - cum[i - 1])));
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
}
function bearing(m) {
  const a = at(m - 15), b = at(m + 15);
  const y = Math.sin(rad(b[0] - a[0])) * Math.cos(rad(b[1]));
  const x = Math.cos(rad(a[1])) * Math.sin(rad(b[1])) - Math.sin(rad(a[1])) * Math.cos(rad(b[1])) * Math.cos(rad(b[0] - a[0]));
  return (deg(Math.atan2(y, x)) + 360) % 360;
}
function offset(p, brg, meters) { // move point p by meters along bearing
  const d = meters / R, b = rad(brg), la = rad(p[1]), lo = rad(p[0]);
  const la2 = Math.asin(Math.sin(la) * Math.cos(d) + Math.cos(la) * Math.sin(d) * Math.cos(b));
  const lo2 = lo + Math.atan2(Math.sin(b) * Math.sin(d) * Math.cos(la), Math.cos(d) - Math.sin(la) * Math.sin(la2));
  return [deg(lo2), deg(la2)];
}
const slice = (m0, m1) => { const out = []; for (let m = m0; m <= m1; m += 5) out.push(at(m)); return out; };
const circle = (c, r) => [Array.from({ length: 65 }, (_, k) => offset(c, (k * 360) / 64, r))];
const across = (m, half = 8) => { const p = at(m), b = bearing(m); return [offset(p, b - 90, half), offset(p, b + 90, half)]; };

const PUCK_M = 900;
const PUCK = at(PUCK_M), HEADING = bearing(PUCK_M), ACC_M = 9;
window.__puck = PUCK;

// ---------- mock hazards (metres from puck along the road) ----------
const LIVE_HAZ = [
  { d: -54, kind: 'pothole', sev: 1, passed: true },
  { d: -24, kind: 'breaker', sev: 2, passed: true, fresh: true },
  { d: 30, kind: 'bump' },
  { d: 62, kind: 'pothole', sev: 2 },
  { d: 102, kind: 'bump' },
  { d: 142, kind: 'breaker', sev: 1 },
];
const LIVE_ROUGH = [160, 196];

const SURVEY_HAZ = [ // passenger taps (hollow) sit beside the road; detector marks (filled) sit on it
  { d: -112, kind: 'breaker', sev: 2, src: 'det' },
  { d: -106, kind: 'breaker', src: 'tap', side: -1 },
  { d: -72, kind: 'pothole', src: 'tap', side: -1 },
  { d: -40, kind: 'pothole', sev: 2, src: 'det' },
  { d: -35, kind: 'pothole', src: 'tap', side: -1 },
];

// ---------- map ----------
function style() {
  return {
    version: 8,
    sources: {
      osm: {
        type: 'raster', tileSize: 256,
        tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
        attribution: '© OpenStreetMap contributors', maxzoom: 19,
      },
    },
    layers: [
      { id: 'bg', type: 'background', paint: { 'background-color': '#07080a' } },
      // OSM standard tiles, desaturated and INVERTED (brightness-min > max) into a near-black monochrome night map
      { id: 'tiles', type: 'raster', source: 'osm', paint: { 'raster-saturation': -1, 'raster-contrast': 0.18, 'raster-brightness-min': 0.5, 'raster-brightness-max': 0.0, 'raster-fade-duration': 0 } },
    ],
  };
}
const fc = (features) => ({ type: 'FeatureCollection', features });
const line = (coords, props = {}) => ({ type: 'Feature', properties: props, geometry: { type: 'LineString', coordinates: coords } });
const pt = (c, props = {}) => ({ type: 'Feature', properties: props, geometry: { type: 'Point', coordinates: c } });

function el(cls, html = '') { const e = document.createElement('div'); e.className = cls; e.innerHTML = html; return e; }

function hazardEl(h, extra = '') {
  const sev = h.sev ? sevTicks(h.sev) : '';
  return el(`hz ${h.kind} ${h.sev ? 's' + h.sev : ''} ${h.passed ? 'passed' : ''} ${extra}`,
    `<div class="hz-disc">${ICON[h.kind]}</div>${sev}<div class="hz-stem"></div>`);
}

function puckEl() {
  return el('puck', `<svg viewBox="0 0 46 46">
    <path d="M23 10 L30 30 L23 25.5 L16 30 Z" fill="${C.you}" stroke="#0b0c0f" stroke-width="2" stroke-linejoin="round"/>
  </svg>`);
}

function buildMap(container, { zoom, pitch, padTop = 0, padBottom = 0, survey }) {
  const map = new MlMap({
    container, style: style(), center: PUCK, zoom, pitch, bearing: HEADING,
    attributionControl: false, interactive: false, fadeDuration: 0, maxPitch: 70,
  });
  map.setPadding({ top: padTop, bottom: padBottom, left: 0, right: 0 });
  map.on('load', () => {
    map.addSource('road', { type: 'geojson', data: fc([line(ROAD)]) });
    map.addSource('trace', { type: 'geojson', data: fc([line(slice(Math.max(0, PUCK_M - 700), PUCK_M))]) });
    map.addSource('ahead', { type: 'geojson', data: fc([line(slice(PUCK_M, Math.min(cum.at(-1), PUCK_M + 700)))]) });
    map.addSource('halo', { type: 'geojson', data: fc([{ type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: circle(PUCK, ACC_M) } }]) });

    map.addLayer({ id: 'ahead', type: 'line', source: 'ahead', layout: { 'line-cap': 'round' }, paint: { 'line-color': '#ffffff', 'line-opacity': 0.16, 'line-width': ['interpolate', ['exponential', 2], ['zoom'], 15, 6, 18, 26] } });
    map.addLayer({ id: 'ahead-center', type: 'line', source: 'ahead', paint: { 'line-color': '#ffffff', 'line-opacity': 0.4, 'line-width': 1, 'line-dasharray': [6, 6] } });
    map.addLayer({ id: 'trace-glow', type: 'line', source: 'trace', layout: { 'line-cap': 'round' }, paint: { 'line-color': C.you, 'line-opacity': 0.25, 'line-width': 9, 'line-blur': 6 } });
    map.addLayer({ id: 'trace', type: 'line', source: 'trace', layout: { 'line-cap': 'round' }, paint: { 'line-color': C.you, 'line-opacity': 0.9, 'line-width': 2.5 } });

    const haz = survey ? SURVEY_HAZ.filter((h) => h.src === 'det') : LIVE_HAZ;
    const bars = haz.filter((h) => h.kind === 'breaker').map((h) => line(across(PUCK_M + h.d, h.fresh ? 10 : 8), { passed: !!h.passed && !h.fresh, fresh: !!h.fresh }));
    const holes = haz.filter((h) => h.kind === 'pothole').map((h) => pt(at(PUCK_M + h.d), { sev: h.sev, passed: !!h.passed }));
    const bumps = haz.filter((h) => h.kind === 'bump').map((h) => pt(at(PUCK_M + h.d)));
    map.addSource('bars', { type: 'geojson', data: fc(bars) });
    map.addSource('holes', { type: 'geojson', data: fc(holes) });
    map.addSource('bumps', { type: 'geojson', data: fc(bumps) });
    if (!survey) map.addSource('rough', { type: 'geojson', data: fc([line(slice(PUCK_M + LIVE_ROUGH[0], PUCK_M + LIVE_ROUGH[1]))]) });

    if (!survey) {
      map.addLayer({ id: 'rough-glow', type: 'line', source: 'rough', paint: { 'line-color': C.bad, 'line-opacity': 0.28, 'line-width': 16, 'line-blur': 8 } });
      map.addLayer({ id: 'rough', type: 'line', source: 'rough', paint: { 'line-color': C.bad, 'line-width': 4, 'line-dasharray': [1.2, 1] } });
    }
    map.addLayer({ id: 'bars-glow', type: 'line', source: 'bars', layout: { 'line-cap': 'round' }, paint: { 'line-color': C.breaker, 'line-opacity': ['case', ['get', 'fresh'], 0.7, ['get', 'passed'], 0.15, 0.4], 'line-width': ['case', ['get', 'fresh'], 26, 16], 'line-blur': 8 } });
    map.addLayer({ id: 'bars', type: 'line', source: 'bars', layout: { 'line-cap': 'round' }, paint: { 'line-color': C.breaker, 'line-opacity': ['case', ['get', 'passed'], 0.55, 1], 'line-width': ['case', ['get', 'fresh'], 7, 5] } });
    map.addLayer({ id: 'holes-glow', type: 'circle', source: 'holes', paint: { 'circle-color': C.pothole, 'circle-radius': 16, 'circle-blur': 1, 'circle-opacity': 0.5, 'circle-pitch-alignment': 'map' } });
    map.addLayer({ id: 'holes', type: 'circle', source: 'holes', paint: { 'circle-color': '#0b0c0f', 'circle-radius': ['+', 3, ['*', 2, ['get', 'sev']]], 'circle-stroke-color': C.pothole, 'circle-stroke-width': 2.5, 'circle-opacity': ['case', ['get', 'passed'], 0.6, 1], 'circle-stroke-opacity': ['case', ['get', 'passed'], 0.6, 1], 'circle-pitch-alignment': 'map' } });
    map.addLayer({ id: 'bumps', type: 'circle', source: 'bumps', paint: { 'circle-color': C.breaker, 'circle-radius': 5, 'circle-stroke-color': '#0b0c0f', 'circle-stroke-width': 2, 'circle-pitch-alignment': 'map' } });
    map.addLayer({ id: 'halo', type: 'fill', source: 'halo', paint: { 'fill-color': C.you, 'fill-opacity': 0.13 } });
    map.addLayer({ id: 'halo-line', type: 'line', source: 'halo', paint: { 'line-color': C.you, 'line-opacity': 0.55, 'line-width': 1 } });

    // DOM symbols: upright glyph billboards for named hazards
    const symbols = survey ? SURVEY_HAZ : LIVE_HAZ.filter((h) => h.kind !== 'bump' && !h.passed); // passed ones stay as dim road marks only
    for (const h of symbols) {
      const base = at(PUCK_M + h.d);
      const p = h.side ? offset(base, HEADING + 90 * h.side, 26) : base;
      const e = survey ? el(`hz mini mk-${h.src} ${h.kind}`, `<div class="hz-disc">${ICON[h.kind]}</div>`) : hazardEl(h);
      new Marker({ element: e, anchor: survey ? 'center' : 'bottom', pitchAlignment: 'viewport', rotationAlignment: 'viewport' }).setLngLat(p).addTo(map);
    }
    if (!survey) {
      const rm = el('hz rough s1 side', `<div class="hz-disc" style="color:${C.bad}">${ICON.rough}</div>`);
      new Marker({ element: rm, anchor: 'left', offset: [10, 0] }).setLngLat(offset(at(PUCK_M + (LIVE_ROUGH[0] + LIVE_ROUGH[1]) / 2), HEADING + 90, 8)).addTo(map);
    }
    new Marker({ element: puckEl(), rotationAlignment: 'map', pitchAlignment: 'map', rotation: HEADING }).setLngLat(PUCK).addTo(map);
  });
  return new Promise((res) => map.once('idle', () => res(map)));
}

// ---------- boot ----------
document.querySelectorAll('[data-icon]').forEach((n) => { n.innerHTML = ICON[n.dataset.icon]; });
document.querySelectorAll('[data-sev]').forEach((n) => { n.innerHTML = sevTicks(+n.dataset.sev); });
{ // countdown ring ticks: one per second
  const g = document.querySelector('.ring-ticks');
  for (let i = 0; i < 30; i++) {
    const a = (i / 30) * Math.PI * 2, r1 = 124, r2 = i % 5 === 0 ? 114 : 119;
    g.insertAdjacentHTML('beforeend', `<line x1="${150 + r1 * Math.cos(a)}" y1="${150 + r1 * Math.sin(a)}" x2="${150 + r2 * Math.cos(a)}" y2="${150 + r2 * Math.sin(a)}"/>`);
  }
}

const id = (location.hash || '#live').slice(1);
const screen = document.getElementById(id) || document.getElementById('live');
screen.hidden = false;
window.addEventListener('hashchange', () => location.reload());

const jobs = [document.fonts.ready];
if (screen.id === 'live') jobs.push(buildMap('map-live', { zoom: 17.0, pitch: 36, padTop: 20 }));
if (screen.id === 'survey') jobs.push(buildMap('map-survey', { zoom: 16.6, pitch: 0, padBottom: 90, survey: true }));
Promise.all(jobs).then((r) => { window.__map = r[1]; window.__ready = true; });
// mock self-check: where every hazard and the halo land on screen
window.__check = () => {
  const m = window.__map; if (!m) return null;
  const pp = m.project(PUCK), edge = m.project(offset(PUCK, HEADING + 90, ACC_M));
  const list = (screen.id === 'live' ? LIVE_HAZ : SURVEY_HAZ).map((h) => { const q = m.project(at(PUCK_M + h.d)); return { d: h.d, kind: h.kind, x: Math.round(q.x), y: Math.round(q.y) }; });
  return { haloPx: Math.round(Math.hypot(edge.x - pp.x, edge.y - pp.y)), puck: [Math.round(pp.x), Math.round(pp.y)], list };
};

// live-feeling demo: survey stretch timer + crash countdown tick (static on first paint for screenshots)
if (/[?&]still/.test(location.search)) document.documentElement.classList.add('still');
else {
  if (screen.id === 'survey') {
    let s = 42; const t = screen.querySelector('.live-timer');
    setInterval(() => { s++; t.textContent = `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`; }, 1000);
  }
  if (screen.id === 'crash') {
    let s = 30; const n = screen.querySelector('.cd-num'), arc = screen.querySelector('.ring-arc');
    setInterval(() => { s = s > 0 ? s - 1 : 30; n.textContent = s; arc.style.setProperty('--p', s / 30); }, 1000);
  }
}
