// Draft 3 "Road Sign": static mock. Fake data only, no app code. Screen chosen by URL hash: #live, #survey, #crash.
import * as maplibregl from '../vendor/maplibre-gl.mjs';
import { signSVG, tapSVG, sevSVG, octagonSVG, ICON } from './icons.js';

maplibregl.setWorkerUrl(new URL('../vendor/maplibre-gl-worker.mjs', import.meta.url).href);

// MG Road, Bengaluru, eastbound carriageway (OSM ways, © OpenStreetMap contributors), Anil Kumble Circle to Trinity.
const ROAD = [[77.601864,12.976637],[77.601984,12.976633],[77.602228,12.976563],[77.603634,12.976235],[77.604286,12.97608],[77.605445,12.975801],[77.607443,12.975312],[77.607787,12.975228],[77.607832,12.975216],[77.607965,12.975185],[77.608078,12.975154],[77.608214,12.975122],[77.608254,12.975113],[77.608781,12.974992],[77.61101,12.974467],[77.611036,12.974461],[77.611066,12.974454],[77.611112,12.974442],[77.611184,12.974426],[77.611245,12.974413],[77.611541,12.974342],[77.611588,12.974331],[77.612831,12.974033],[77.613772,12.973808],[77.61379,12.973804],[77.613855,12.973788],[77.613953,12.973766],[77.613989,12.973757],[77.614552,12.973633],[77.615193,12.973487],[77.615303,12.973461],[77.615654,12.973379],[77.615712,12.973366],[77.615796,12.973347],[77.616156,12.973267],[77.616343,12.973226],[77.616367,12.973221],[77.616608,12.973163],[77.616809,12.973115],[77.616868,12.973101],[77.616899,12.973093],[77.616955,12.97308],[77.617069,12.973053],[77.617149,12.973033],[77.617332,12.972989],[77.61749,12.972951],[77.617617,12.972921],[77.617717,12.972899],[77.618107,12.972802],[77.6183,12.972762],[77.61852,12.972717],[77.618684,12.972683],[77.618896,12.972653],[77.619186,12.972631],[77.619309,12.972639],[77.619343,12.972641],[77.619396,12.972645],[77.619448,12.972651],[77.619544,12.972663]];

// ---- geometry along the road -------------------------------------------------------------------------------------
const R = 6371008.8, rad = Math.PI / 180;
const segLen = (a, b) => { const x = (b[0] - a[0]) * rad * Math.cos(((a[1] + b[1]) / 2) * rad), y = (b[1] - a[1]) * rad; return Math.hypot(x, y) * R; };
const CUM = [0]; for (let i = 1; i < ROAD.length; i++) CUM.push(CUM[i - 1] + segLen(ROAD[i - 1], ROAD[i]));
function at(d) {
  d = Math.max(0, Math.min(CUM[CUM.length - 1], d));
  let i = 1; while (i < CUM.length - 1 && CUM[i] < d) i++;
  const t = (d - CUM[i - 1]) / (CUM[i] - CUM[i - 1] || 1), a = ROAD[i - 1], b = ROAD[i];
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
}
function bearingAt(d) {
  const a = at(d - 40), b = at(d + 40);
  const y = Math.sin((b[0] - a[0]) * rad) * Math.cos(b[1] * rad);
  const x = Math.cos(a[1] * rad) * Math.sin(b[1] * rad) - Math.sin(a[1] * rad) * Math.cos(b[1] * rad) * Math.cos((b[0] - a[0]) * rad);
  return (Math.atan2(y, x) / rad + 360) % 360;
}
function slice(d0, d1) { const pts = [at(d0)]; for (let i = 0; i < CUM.length; i++) if (CUM[i] > d0 && CUM[i] < d1) pts.push(ROAD[i]); pts.push(at(d1)); return pts; }
const line = (coords) => ({ type: 'Feature', geometry: { type: 'LineString', coordinates: coords }, properties: {} });

// ---- base map: OSM standard raster, desaturated and dimmed so the sign chrome is the brightest thing on screen.
// (CARTO basemaps now return 'API key required' tiles without a key, so this draft uses OSM, like the real app.) ------------------
const ATTR = '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
const style = {
  version: 8,
  sources: { osm: { type: 'raster', tileSize: 256, maxzoom: 19, attribution: ATTR,
    tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'] } },
  layers: [
    { id: 'bg', type: 'background', paint: { 'background-color': '#2b2e33' } },
    { id: 'osm', type: 'raster', source: 'osm', paint: { 'raster-brightness-max': 0.6, 'raster-saturation': -0.9, 'raster-contrast': -0.05 } },
  ],
};

function makeMap(el, { d, zoom, puckY, height }) {
  const map = new maplibregl.Map({
    container: el, style, center: at(d), zoom, bearing: bearingAt(d), attributionControl: false,
    interactive: false, fadeDuration: 0, pixelRatio: 2,
  });
  map.setPadding({ top: Math.max(0, 2 * puckY - height), bottom: Math.max(0, height - 2 * puckY), left: 0, right: 0 });
  map.jumpTo({ center: at(d), bearing: bearingAt(d), zoom });
  return map;
}

function marker(map, lngLat, html, cls = '', anchor = 'center', offset = [0, 0]) {
  const el = document.createElement('div'); el.className = `mk ${cls}`; el.innerHTML = html;
  new maplibregl.Marker({ element: el, anchor, offset }).setLngLat(lngLat).addTo(map);
  return el;
}

const hazHTML = (kind, grade, opts = {}) => {
  const w = { 1: 34, 2: 40, 3: 48 }[grade];
  return `<div class="haz g${grade}${opts.fresh ? ' fresh' : ''}">${opts.fresh ? '<span class="ping"></span>' : ''}
    ${signSVG(kind, w)}${sevSVG(grade, w * 0.72)}${opts.maybe ? '<span class="maybe">?</span>' : ''}</div>`;
};
const bumpHTML = () => `<div class="stud"></div>`;
const puckHTML = (big = true) => `<div class="puck${big ? '' : ' sm'}"><span class="halo"></span><span class="cone"></span><span class="dot"><svg viewBox="0 0 24 24" width="16" height="16"><path d="M12 3 L19 19 L12 15.5 L5 19 Z" fill="#fff"/></svg></span></div>`;

function addRough(map, d0, d1, id = 'rough') {
  map.addSource(id, { type: 'geojson', data: line(slice(d0, d1)) });
  map.addLayer({ id: id + '-base', type: 'line', source: id, layout: { 'line-cap': 'butt' }, paint: { 'line-color': '#121212', 'line-width': 12, 'line-opacity': 0.92 } });
  map.addLayer({ id: id + '-hatch', type: 'line', source: id, layout: { 'line-cap': 'butt' }, paint: { 'line-color': '#FFC700', 'line-width': 8, 'line-dasharray': [1.1, 1.1] } });
}
function addStretch(map, d0, d1, id, color) {
  map.addSource(id, { type: 'geojson', data: line(slice(d0, d1)) });
  map.addLayer({ id: id + '-case', type: 'line', source: id, layout: { 'line-cap': 'round' }, paint: { 'line-color': '#fff', 'line-width': 13 } });
  map.addLayer({ id: id, type: 'line', source: id, layout: { 'line-cap': 'round' }, paint: { 'line-color': color, 'line-width': 8 } });
}

const statusBar = (t, acc, hz, stage) => `
  <header class="status" role="status">
    <span class="rec"><i></i>REC <b class="num">${t}</b></span>
    <span class="stage">${stage}</span>
    <span class="cell">${ICON.sat}<b class="num">±${acc} m</b></span>
    <span class="cell">${ICON.wave}<b class="num">${hz} Hz</b></span>
  </header>`;

const ready = [];
function whenIdle(map) { ready.push(new Promise((res) => map.once('idle', res))); }

// ---- #live: MAP stage while driving ------------------------------------------------------------------------------
function live(root) {
  const D = 760;
  root.innerHTML = `
    <div class="map" id="map"></div>
    ${statusBar('12:48', 15, 100, 'MAP')}
    <div class="toast" role="alert">
      <div class="toast-sign">${signSVG('breaker', 52)}</div>
      <div class="toast-text">
        <strong>Speed breaker</strong>
        <span class="toast-meta">${sevSVG(2, 34)}<span>severity 2<i class="sep"></i><b class="num">18</b>&thinsp;km/h</span></span>
      </div>
      <span class="toast-age num">now</span>
    </div>
    <div class="speed" aria-label="Speed 27 kilometres per hour"><b class="num">27</b><span>km/h</span></div>
    <div class="attr live-attr">${ATTR}</div>
    <footer class="controls">
      <button class="speak on" aria-pressed="true">${ICON.speaker}<span>Speak<br><b>On</b></span></button>
      <button class="stop" aria-label="Hold 2 seconds to stop recording">
        <span class="stop-oct">${octagonSVG(46, false)}<em>STOP</em></span>
        <span class="stop-text"><b>Hold to stop</b><small>2 s<i class="sep"></i>ends the drive</small></span>
      </button>
    </footer>`;
  const map = makeMap(root.querySelector('#map'), { d: D, zoom: 16.5, puckY: 600, height: 844 });
  map.on('load', () => {
    addRough(map, D + 250, D + 302);
    marker(map, at(D + 276), `<div class="tag rough-tag">${signSVG('rough', 30)}<span>Rough road <b class="num">56 m</b></span></div>`, '', 'left');
    marker(map, at(D - 74), hazHTML('breaker', 2, { fresh: true }));
    marker(map, at(D + 92), hazHTML('pothole', 3, { maybe: true }));
    marker(map, at(D + 165), hazHTML('breaker', 1));
    marker(map, at(D + 212), bumpHTML());
    marker(map, at(D + 232), bumpHTML());
    marker(map, at(D + 352), hazHTML('breaker', 3));
    marker(map, at(D), puckHTML());
  });
  whenIdle(map);
}

// ---- #survey: SURVEY stage, passenger labels ---------------------------------------------------------------------
function survey(root) {
  const D = 1240;
  root.innerHTML = `
    <section class="smap">
      <div class="map" id="map"></div>
      ${statusBar('08:17', 6, 100, 'SURVEY')}
      <div class="speed sm" aria-label="Speed 22 kilometres per hour"><b class="num">22</b><span>km/h</span></div>
      <div class="key">
        <span>${signSVG('breaker', 20)}detector</span>
        <span>${tapSVG('breaker', 20)}your tap</span>
      </div>
      <div class="attr">${ATTR}</div>
    </section>
    <section class="pad">
      <div class="row stretch">
        <button class="toggle good on" aria-pressed="true">
          <span class="t-label">Good road</span>
          <span class="t-state"><i></i><b class="num">0:42</b> running</span>
        </button>
        <button class="toggle bad" aria-pressed="false">
          <span class="hatch" aria-hidden="true"></span>
          <span class="t-label">Bad road</span>
          <span class="t-state">tap to start</span>
        </button>
      </div>
      <div class="row hits">
        <button class="hit">
          <span class="count num">7</span>
          ${signSVG('breaker', 124)}
          <span class="hit-label">Speed breaker</span>
        </button>
        <button class="hit">
          <span class="count num">3</span>
          ${signSVG('pothole', 124)}
          <span class="hit-label">Pothole</span>
        </button>
      </div>
      <button class="undo">${ICON.undo}<b>Undo last</b><small>Pothole, 9 s ago</small></button>
      <div class="row tail">
        <button class="stop slim" aria-label="Hold 2 seconds to stop recording">
          <span class="stop-fill"></span>
          <span class="stop-oct">${octagonSVG(30, false)}</span>
          <span class="stop-text"><b>Hold 2 s to Stop</b></span>
        </button>
      </div>
    </section>`;
  const map = makeMap(root.querySelector('#map'), { d: D, zoom: 16, puckY: 84, height: 300 });
  map.on('load', () => {
    addRough(map, D - 236, D - 142, 'badhatch');
    addStretch(map, D - 112, D - 8, 'good', '#00A859');
    // detector marks (filled) and passenger taps (hollow), offset a few metres like real reaction lag
    // detector marks sit right of the line, passenger taps left; a few metres apart, like real reaction lag
    const R_ = [30, 0], L_ = [-30, 0];
    marker(map, at(D - 40), hazHTML('breaker', 2), '', 'center', R_);
    marker(map, at(D - 47), tapSVG('breaker', 34), 'tapmk', 'center', L_);
    marker(map, at(D - 82), bumpHTML(), '', 'center', [22, 0]);
    marker(map, at(D - 124), tapSVG('pothole', 34), 'tapmk', 'center', L_);
    marker(map, at(D - 180), hazHTML('breaker', 1), '', 'center', R_);
    marker(map, at(D - 188), tapSVG('breaker', 34), 'tapmk', 'center', L_);
    marker(map, at(D), puckHTML(false));
  });
  whenIdle(map);
}

// ---- #crash: crash overlay ---------------------------------------------------------------------------------------
function crash(root) {
  const left = 26, total = 30, r = 118, circ = 2 * Math.PI * r;
  root.innerHTML = `
    <section class="crash" role="alertdialog" aria-labelledby="crash-h">
      <div class="chevrons top" aria-hidden="true"></div>
      <div class="crash-head">
        ${signSVG('danger', 64)}
        <h1 id="crash-h">Crash detected</h1>
        <p>An alert with your location goes out when this reaches zero.</p>
      </div>
      <div class="count-disc" aria-label="${left} seconds left">
        <svg viewBox="0 0 260 260" width="260" height="260" aria-hidden="true">
          <circle cx="130" cy="130" r="${r}" fill="#fff" stroke="#121212" stroke-width="14" opacity=".25"/>
          <circle class="ring" cx="130" cy="130" r="${r}" fill="none" stroke="#121212" stroke-width="14"
            stroke-dasharray="${circ}" stroke-dashoffset="${circ * (1 - left / total)}" transform="rotate(-90 130 130)" stroke-linecap="butt"/>
        </svg>
        <b class="num">${left}</b><span>seconds</span>
      </div>
      <div class="where">${ICON.pin}<span><b>MG Road, near Trinity Circle</b><small class="num">12.97292, 77.61762<i class="sep"></i>±15 m<i class="sep"></i>22:41</small></span></div>
      <button class="ok">${ICON.check}<span>I'm OK</span></button>
      <button class="send-now">${ICON.send}Send alert now</button>
      <div class="chevrons bottom" aria-hidden="true"></div>
    </section>`;
}

// ---- boot --------------------------------------------------------------------------------------------------------
const screens = { live, survey, crash };
const name = (location.hash || '#live').slice(1);
const screen = screens[name] ? name : 'live';
document.body.dataset.screen = screen;
document.querySelectorAll('.switch a').forEach((a) => a.classList.toggle('cur', a.getAttribute('href') === '#' + screen));
if (new URLSearchParams(location.search).has('still')) document.body.classList.add('still');
screens[screen](document.getElementById('phone'));
addEventListener('hashchange', () => location.reload());
Promise.all([document.fonts.ready, ...ready]).then(() => setTimeout(() => { window.__ready = true; }, 400));
