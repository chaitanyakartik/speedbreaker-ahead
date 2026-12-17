// /map (SPEC §6.6, F21): MapLibre GL + OSM raster tiles, one pin per hazard coloured by grade, outline by state,
// a direction arrow, a legend, a popup (SPEC §5.5 Tier 1), the OSM attribution always visible.
//
// Pin rendering choice: DOM markers (maplibre Marker with our own element), not style layers. The raster-only style has
// no glyphs URL, so text symbols ("▲", "possible") would not render, and circle-stroke has no dash pattern. A DOM
// element gives a real CSS dashed outline (Unconfirmed / Fading), a solid one (Confirmed), and a rotated arrow for the
// direction. Fine for Tier 1 pack sizes (hundreds of pins); switch to a symbol layer + addImage if packs get large.
import { useEffect, useRef, useState } from 'preact/hooks';
import { AttributionControl, Map as MlMap, Marker, NavigationControl, Popup, setWorkerUrl, type StyleSpecification } from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url';
import 'maplibre-gl/dist/maplibre-gl.css';
import { getJSON } from '../lib/api';
import { cachedPack, fmtAge, isSimulated, loadPack, packAgeMs, type Pack } from '../lib/pack';
import { stateAt } from '../lib/trust';
import { finiteOrNull } from '../lib/geo';
import { useStatus, controlsLocked } from '../lib/status';

setWorkerUrl(workerUrl);

export const GRADE_COLOURS: Record<string, string> = { '1': '#FFD60A', '2': '#FF9F0A', '3': '#FF3B30', none: '#8E8E93' };
export const OSM_ATTRIBUTION = '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>';

/** OSM raster base map, darkened (night-friendly). */
export function osmStyle(): StyleSpecification {
  return {
    version: 8,
    sources: {
      osm: {
        type: 'raster',
        tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
        tileSize: 256,
        maxzoom: 19,
        attribution: OSM_ATTRIBUTION,
      },
    },
    layers: [
      { id: 'bg', type: 'background', paint: { 'background-color': '#111' } },
      { id: 'osm', type: 'raster', source: 'osm', paint: { 'raster-brightness-max': 0.6, 'raster-saturation': -0.5 } },
    ],
  };
}

/** One hazard as the map needs it: the `/v1/hazards` GeoJSON properties (STACK-LOCAL §7). */
export interface HazardProps {
  id: string;
  class: string;
  grade: number | null;
  advised_speed_kmh: number | null;
  s: number | null;
  state: string;
  n_hit: number | null;
  n_clean: number | null;
  last_seen: number | string | null;
  heading_deg: number | null;
  provenance?: string;
  n?: number | null; // pack fallback only
}
export interface HazardPoint { lat: number; lon: number; p: HazardProps }

/** Pack → map points (the offline fallback). State decayed to `now` on the phone (SPEC §10.8). */
export function packToPoints(pack: Pack, now: number = Date.now()): HazardPoint[] {
  return pack.hazards.map((h) => {
    const { s, state } = stateAt(h, now, pack.thresholds);
    return {
      lat: h.lat, lon: h.lon,
      p: {
        id: h.id, class: h.t, grade: h.sev ?? null, advised_speed_kmh: h.v ?? null, s, state,
        n_hit: null, n_clean: null, last_seen: h.tl, heading_deg: h.hd, n: h.n ?? null, provenance: pack.provenance,
      },
    };
  });
}

interface FC { type: 'FeatureCollection'; provenance?: string; features: { geometry: { type: string; coordinates: number[] }; properties: HazardProps }[] }
function fcToPoints(fc: FC): HazardPoint[] {
  return fc.features.filter((f) => f?.geometry?.type === 'Point').map((f) => ({
    lon: f.geometry.coordinates[0], lat: f.geometry.coordinates[1], p: { ...f.properties, provenance: f.properties.provenance ?? fc.provenance },
  }));
}

const esc = (s: unknown) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]!));
const COMPASS = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];
function compass(deg: number | null): string {
  if (deg == null || !Number.isFinite(deg)) return 'unknown';
  const d = ((deg % 360) + 360) % 360;
  return `${COMPASS[Math.round(d / 45) % 8]}-bound (${Math.round(d)}°)`;
}
function cap(s: string) { return s ? s[0].toUpperCase() + s.slice(1) : s; }
function fmtWhen(t: number | string | null): string {
  if (t == null) return 'unknown';
  const d = typeof t === 'number' ? new Date(t) : new Date(t);
  return Number.isFinite(d.getTime()) ? d.toLocaleString() : String(t);
}

/** SPEC §5.5 Tier 1 popup: type, direction, grade, advised speed or "slow down", state, hits and cleans, last seen. */
export function popupHtml(p: HazardProps): string {
  const type = p.class === 'breaker' ? 'Speed breaker' : p.class === 'bump_unknown' || p.class === 'bump' ? 'Bump (class unknown)' : cap(p.class);
  const advised = p.advised_speed_kmh == null ? 'slow down' : `slow to ${p.advised_speed_kmh} km/h`;
  const counts = p.n_hit != null
    ? `${p.n_hit} hit${p.n_hit === 1 ? '' : 's'} · ${p.n_clean ?? 0} clean`
    : `hits/cleans not in the offline pack${p.n != null ? ` (n = ${p.n})` : ''}`;
  const sim = String(p.provenance ?? '').toUpperCase() === 'SIMULATED' ? '<div><b style="color:#000;background:#FFB000;padding:0 4px">SIMULATED</b></div>' : '';
  return `<div style="font:14px/1.4 system-ui;color:#111;min-width:180px">
    ${sim}<div><b>${esc(type)}</b></div>
    <div>Direction: ${esc(compass(p.heading_deg))}</div>
    <div>Grade: ${p.grade == null ? 'none' : esc(p.grade)} · ${esc(advised)}</div>
    <div>${esc(cap(p.state))} · ${esc(counts)}</div>
    <div>Last seen: ${esc(fmtWhen(p.last_seen))}</div></div>`;
}

/** The pin element: fill by grade, outline by state, glyph by class, arrow by heading. */
export function pinElement(p: HazardProps): HTMLElement {
  const wrap = document.createElement('div');
  // no inline `position`: maplibre's .maplibregl-marker class makes it absolute (inline relative would stack pins)
  wrap.style.cssText = 'width:26px;height:26px;cursor:pointer';
  const fill = GRADE_COLOURS[p.grade != null ? String(p.grade) : 'none'] ?? GRADE_COLOURS.none;
  const confirmed = p.state === 'confirmed';
  const candidate = p.state === 'candidate' || p.state === 'retired';
  const dot = document.createElement('div');
  dot.style.cssText = `position:absolute;inset:0;border-radius:50%;background:${fill};`
    + `border:3px ${confirmed ? 'solid' : candidate ? 'dotted' : 'dashed'} ${confirmed ? '#fff' : '#ddd'};`
    + `box-sizing:border-box;display:flex;align-items:center;justify-content:center;color:#000;font:700 13px/1 system-ui;`
    + (confirmed ? '' : 'background-clip:padding-box;') + (candidate ? 'opacity:.5;' : '');
  dot.textContent = p.class === 'breaker' ? '⌒' : '▴';
  wrap.appendChild(dot);
  const hd = finiteOrNull(p.heading_deg);
  if (hd != null) {
    const arrow = document.createElement('div');
    arrow.style.cssText = 'position:absolute;left:50%;top:50%;width:0;height:0;border-left:6px solid transparent;'
      + 'border-right:6px solid transparent;border-bottom:10px solid #fff;'
      + `transform:translate(-50%,-50%) rotate(${hd}deg) translateY(-21px);pointer-events:none;filter:drop-shadow(0 0 1px #000)`;
    wrap.appendChild(arrow);
  }
  wrap.title = `${p.class} · grade ${p.grade ?? 'none'} · ${p.state}`;
  return wrap;
}

/** Add pins to a map; returns the markers so the caller can remove them. */
export function addPins(map: MlMap, pts: HazardPoint[], showCandidates: boolean): Marker[] {
  const out: Marker[] = [];
  for (const h of pts) {
    if (!showCandidates && (h.p.state === 'candidate' || h.p.state === 'retired')) continue;
    const m = new Marker({ element: pinElement(h.p) })
      .setLngLat([h.lon, h.lat])
      .setPopup(new Popup({ offset: 16, closeButton: false }).setHTML(popupHtml(h.p)))
      .addTo(map);
    out.push(m);
  }
  return out;
}

export function newMap(container: HTMLElement, center: [number, number] = [77.5946, 12.9716], zoom = 14): MlMap {
  const map = new MlMap({ container, style: osmStyle(), center, zoom, attributionControl: false, dragRotate: false, pitchWithRotate: false });
  map.touchZoomRotate.disableRotation();
  map.addControl(new AttributionControl({ compact: false }), 'bottom-right');
  return map;
}

export function fitPoints(map: MlMap, pts: { lat: number; lon: number }[], pad = 40) {
  if (!pts.length) return;
  let w = Infinity, s = Infinity, e = -Infinity, n = -Infinity;
  for (const p of pts) { w = Math.min(w, p.lon); e = Math.max(e, p.lon); s = Math.min(s, p.lat); n = Math.max(n, p.lat); }
  if (w === e && s === n) { map.jumpTo({ center: [w, s], zoom: 16 }); return; }
  map.fitBounds([[w, s], [e, n]], { padding: pad, maxZoom: 17, duration: 0 });
}

export function Legend() {
  const sw = (c: string, b = 'solid') => <span style={`display:inline-block;width:14px;height:14px;border-radius:50%;background:${c};border:2px ${b} #fff;vertical-align:-2px;margin-right:4px`} />;
  return (
    <div style="background:rgba(0,0,0,.75);color:#eee;padding:8px 10px;border-radius:10px;font-size:13px;line-height:1.7">
      <div>{sw(GRADE_COLOURS['1'])}Grade 1 · mild (slow to 25)</div>
      <div>{sw(GRADE_COLOURS['2'])}Grade 2 (slow to 15)</div>
      <div>{sw(GRADE_COLOURS['3'])}Grade 3 · severe (slow to 10)</div>
      <div>{sw(GRADE_COLOURS.none)}No grade (bump)</div>
      <div>{sw('#555')}solid = confirmed · {sw('#555', 'dashed')}dashed = possible / fading</div>
      <div>▲ = direction it applies to</div>
    </div>
  );
}

type Source = { kind: 'api' | 'pack'; label: string };

export function MapPage() {
  const st = useStatus();
  const box = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MlMap | null>(null);
  const markers = useRef<Marker[]>([]);
  const me = useRef<Marker | null>(null);
  const watch = useRef<number | null>(null);
  const [pts, setPts] = useState<HazardPoint[] | null>(null);
  const [src, setSrc] = useState<Source | null>(null);
  const [sim, setSim] = useState(false);
  const [debug, setDebug] = useState(false);
  const [err, setErr] = useState('');
  const fitted = useRef(false);

  useEffect(() => {
    const map = newMap(box.current!);
    mapRef.current = map;
    map.addControl(new NavigationControl({ showCompass: false }), 'top-right');
    if (typeof matchMedia !== 'undefined' && matchMedia('(pointer: coarse)').matches) showMe();
    return () => {
      if (watch.current != null) navigator.geolocation?.clearWatch(watch.current);
      map.remove();
    };
  }, []);

  useEffect(() => {
    let alive = true;
    (async () => {
      // the pack also gets cached here, so /drive has it offline later
      const lp = await loadPack().catch(() => null);
      const pack: Pack | null = lp?.pack ?? cachedPack();
      let points: HazardPoint[] | null = null;
      let source: Source | null = null;
      try {
        const fc = await getJSON<FC>(`/v1/hazards?min_state=${debug ? 'candidate' : 'unconfirmed'}`);
        if (fc && fc.type === 'FeatureCollection' && Array.isArray(fc.features)) {
          points = fcToPoints(fc);
          source = { kind: 'api', label: `live: /v1/hazards · ${points.length} hazards` };
        }
      } catch (e) { if (alive) setErr((e as Error).message); }
      if (!points && pack) {
        points = packToPoints(pack);
        source = { kind: 'pack', label: `offline: cached pack ${pack.version} · ${fmtAge(packAgeMs(pack))}` };
      }
      if (!alive) return;
      setSim(isSimulated(pack) || !!points?.some((p) => String(p.p.provenance ?? '').toUpperCase() === 'SIMULATED'));
      setPts(points ?? []);
      setSrc(source);
    })();
    return () => { alive = false; };
  }, [debug]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !pts) return;
    markers.current.forEach((m) => m.remove());
    markers.current = addPins(map, pts, debug);
    if (!fitted.current && pts.length) { fitPoints(map, pts); fitted.current = true; }
  }, [pts, debug]);

  function showMe() {
    if (!('geolocation' in navigator) || watch.current != null) return;
    watch.current = navigator.geolocation.watchPosition((p) => {
      const map = mapRef.current;
      if (!map) return;
      const ll: [number, number] = [p.coords.longitude, p.coords.latitude];
      if (!me.current) {
        const el = document.createElement('div');
        el.style.cssText = 'width:16px;height:16px;border-radius:50%;background:#0A84FF;border:3px solid #fff;box-shadow:0 0 0 6px rgba(10,132,255,.25)';
        me.current = new Marker({ element: el }).setLngLat(ll).addTo(map);
        if (!fitted.current) { map.jumpTo({ center: ll, zoom: 15 }); fitted.current = true; }
      } else me.current.setLngLat(ll);
    }, () => setErr('Position unavailable'), { enableHighAccuracy: true, maximumAge: 5000 });
  }

  const locked = controlsLocked(st);
  const shown = pts ? pts.filter((p) => debug || (p.p.state !== 'candidate' && p.p.state !== 'retired')).length : 0;
  return (
    <div style="position:fixed;inset:0;background:#111">
      <div ref={box} style="position:absolute;inset:0" />
      <div style="position:absolute;top:10px;left:10px;display:flex;flex-direction:column;gap:8px;max-width:calc(100% - 70px);pointer-events:none">
        <div style="pointer-events:auto;background:rgba(0,0,0,.75);padding:8px 10px;border-radius:10px;font-size:13px">
          <a href={locked ? undefined : '/'} style={locked ? 'opacity:.4' : ''}>← Home</a>
          <b style="margin-left:8px">Speed breakers</b>
          {sim && <span class="label-sim" style="margin-left:8px">SIMULATED</span>}
          <div style="color:var(--dim)">{src ? src.label : pts ? 'no data: the API is unreachable and no pack is cached' : 'loading…'} · {shown} shown</div>
          {err && src?.kind !== 'api' && <div style="color:var(--dim)">API: {err}</div>}
          <div class="row" style="margin-top:6px">
            <label style="font-size:12px;color:var(--dim)"><input type="checkbox" checked={debug} disabled={locked}
              onChange={(e) => setDebug((e.target as HTMLInputElement).checked)} /> debug: show candidates</label>
            {watch.current == null && <button style="padding:4px 8px;font-size:12px" disabled={locked} onClick={showMe}>Show my position</button>}
          </div>
        </div>
        <div style="pointer-events:auto"><Legend /></div>
      </div>
    </div>
  );
}
