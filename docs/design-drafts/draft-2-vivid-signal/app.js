// Draft 2 · Vivid Signal — static mock. Illustrative data only, no app code.
import * as maplibregl from './vendor/maplibre-gl.mjs';

maplibregl.setWorkerUrl(new URL('./vendor/maplibre-gl-worker.mjs', import.meta.url).href);

const phone = document.getElementById('phone');
const road = await (await fetch('road.json')).json(); // Kasturba Road, NE-bound (OSM geometry)

// ---- geometry helpers ----
const R = 6371000, rad = (d) => (d * Math.PI) / 180, deg = (r) => (r * 180) / Math.PI;
function dist(a, b) {
  const la = rad((a[1] + b[1]) / 2);
  return Math.hypot(rad(b[0] - a[0]) * Math.cos(la) * R, rad(b[1] - a[1]) * R);
}
const cum = [0];
for (let i = 1; i < road.length; i++) cum.push(cum[i - 1] + dist(road[i - 1], road[i]));
function at(m) {
  let i = cum.findIndex((c) => c >= m);
  if (i <= 0) return road[Math.max(i, 0)];
  const t = (m - cum[i - 1]) / (cum[i] - cum[i - 1]);
  return [road[i - 1][0] + (road[i][0] - road[i - 1][0]) * t, road[i - 1][1] + (road[i][1] - road[i - 1][1]) * t];
}
function bearing(a, b) {
  const y = Math.sin(rad(b[0] - a[0])) * Math.cos(rad(b[1]));
  const x = Math.cos(rad(a[1])) * Math.sin(rad(b[1])) - Math.sin(rad(a[1])) * Math.cos(rad(b[1])) * Math.cos(rad(b[0] - a[0]));
  return (deg(Math.atan2(y, x)) + 360) % 360;
}
function slice(m0, m1) {
  const pts = [at(m0)];
  cum.forEach((c, i) => { if (c > m0 && c < m1) pts.push(road[i]); });
  pts.push(at(m1));
  return pts;
}

const PUCK_M = 1005;
const puckAt = at(PUCK_M);
const heading = bearing(at(PUCK_M - 40), at(PUCK_M + 40));

// ---- fake detections (metres along the road) ----
const detections = [
  { m: 862, c: 'bump', s: 1 },
  { m: 905, c: 'pothole', s: 1 },
  { m: 948, c: 'breaker', s: 2, isNew: true },
  { m: 1062, c: 'bump', s: 1 },
  { m: 1112, c: 'breaker', s: 3 },
  { m: 1150, c: 'bump', s: 1 },
  { m: 1205, c: 'pothole', s: 2 },
  { m: 1372, c: 'breaker', s: 1 },
];
const taps = [ // survey: passenger's own labels (hollow)
  { m: 952, c: 'breaker' },
  { m: 1108, c: 'breaker' },
  { m: 1199, c: 'pothole' },
  { m: 1290, c: 'pothole' },
];
const ROUGH = [1236, 1332];

const icon = (c) => `<svg viewBox="0 0 40 40"><use href="#i-${c}"/></svg>`;
function hazardEl(d, tap = false) {
  const el = document.createElement('div');
  el.className = `hz hz--${d.c} s${d.s || 2}${d.isNew ? ' is-new' : ''}${tap ? ' is-tap' : ''}`;
  el.innerHTML = `<span class="hz-badge">${icon(d.c)}</span>` +
    (!tap && d.c !== 'bump' ? `<span class="hz-sev"><i></i><i></i><i></i></span>` : '');
  return el;
}

// ---- map ----
const style = {
  version: 8,
  sources: {
    carto: {
      type: 'raster', tileSize: 256,
      // Stadia "Alidade Smooth Dark" (keyless on localhost; production needs a Stadia key or self-hosted tiles)
      tiles: ['https://tiles.stadiamaps.com/tiles/alidade_smooth_dark/{z}/{x}/{y}@2x.png'],
      attribution: '© <a href="https://stadiamaps.com/">Stadia Maps</a> © <a href="https://openmaptiles.org/">OpenMapTiles</a> © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    },
  },
  layers: [
    { id: 'bg', type: 'background', paint: { 'background-color': '#0d1142' } },
    { id: 'carto', type: 'raster', source: 'carto', paint: { 'raster-opacity': 0.62, 'raster-contrast': 0.45 } },
  ],
};

const view = () => (location.hash.replace('#', '') || 'live');
const PADS = { live: { top: 250, bottom: 250, left: 0, right: 0 }, survey: { top: 100, bottom: 0, left: 0, right: 0 } };

const map = new maplibregl.Map({
  container: 'map', style, center: puckAt, zoom: 16.6, bearing: heading, pitch: 48,
  attributionControl: false, interactive: false, fadeDuration: 0, canvasContextAttributes: { preserveDrawingBuffer: true },
});
map.addControl(new maplibregl.AttributionControl({ compact: false }), 'bottom-right');

map.on('load', () => {
  map.addSource('trail', { type: 'geojson', data: { type: 'Feature', geometry: { type: 'LineString', coordinates: slice(520, PUCK_M) } } });
  map.addSource('rough', { type: 'geojson', data: { type: 'Feature', geometry: { type: 'LineString', coordinates: slice(...ROUGH) } } });
  map.addSource('ahead', { type: 'geojson', data: { type: 'Feature', geometry: { type: 'LineString', coordinates: slice(PUCK_M, 1480) } } });
  map.addLayer({ id: 'ahead', type: 'line', source: 'ahead', layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': '#3a42b8', 'line-width': 14, 'line-opacity': 0.9 } });
  map.addLayer({ id: 'trail-glow', type: 'line', source: 'trail', layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': '#4aa8ff', 'line-width': 22, 'line-blur': 12, 'line-opacity': 0.55 } });
  map.addLayer({ id: 'trail', type: 'line', source: 'trail', layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': '#4aa8ff', 'line-width': 9 } });
  map.addLayer({ id: 'rough', type: 'line', source: 'rough', layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': '#b48cff', 'line-width': 14, 'line-dasharray': [0.9, 0.8] } });
});

const markers = [];
function place() {
  markers.forEach((mk) => mk.remove());
  markers.length = 0;
  const v = view();
  for (const d of detections) markers.push(new maplibregl.Marker({ element: hazardEl(d), offset: v === 'survey' ? [-14, 0] : [0, 0] }).setLngLat(at(d.m)).addTo(map));
  if (v === 'survey') for (const t of taps) markers.push(new maplibregl.Marker({ element: hazardEl(t, true), offset: [16, 0] }).setLngLat(at(t.m)).addTo(map));
  // rough-stretch label chip
  const chip = document.createElement('div');
  chip.className = 'rough-chip';
  chip.innerHTML = '<i></i>Rough road';
  if (v === 'live') markers.push(new maplibregl.Marker({ element: chip, anchor: 'left', offset: [18, 0] }).setLngLat(at((ROUGH[0] + ROUGH[1]) / 2)).addTo(map));
  // puck with heading arrow (map is heading-up, so the arrow points up the road)
  const p = document.createElement('div');
  p.className = 'puck';
  p.innerHTML = '<span class="puck-halo"></span><span class="puck-core"><svg viewBox="0 0 24 24"><path d="M12 2.5l7.5 18-7.5-4.2-7.5 4.2z"/></svg></span>';
  markers.push(new maplibregl.Marker({ element: p, rotationAlignment: 'map', pitchAlignment: 'map', rotation: heading }).setLngLat(puckAt).addTo(map));
}

function apply() {
  const v = view();
  phone.className = `phone v-${v}`;
  document.querySelectorAll('.switcher a').forEach((a) => a.classList.toggle('is-active', a.getAttribute('href') === `#${v}`));
  document.getElementById('stageChip').textContent = v === 'survey' ? 'SURVEY' : 'MAP';
  map.resize();
  const pad = PADS[v] || PADS.live;
  map.jumpTo({ center: puckAt, padding: pad, zoom: v === 'survey' ? 15.5 : 16.9, pitch: v === 'survey' ? 0 : 50, bearing: heading });
  place();
}
addEventListener('hashchange', apply);
apply();
window.__map = map;
