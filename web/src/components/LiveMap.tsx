// LiveMap: a MapLibre map that follows the current GPS fix, in the current theme.
//  - puck in the theme's look + a heading arrow (heading.ts: GPS course above 2 m/s, else the bearing of the last fixes
//    >= 5 m apart) + an accuracy halo (a GeoJSON circle in metres, so it scales with zoom and pitch);
//  - heading-up (tilted like the drafts) or north-up; a recenter button appears once the user drags or rotates;
//  - `marks` drawn as DOM markers with the theme's icons (label = hollow, live/detection = filled, grade as the drafts
//    show it); `track` drawn as a line;
//  - created once (the effect has no deps); the theme swap calls setStyle and re-adds the track/halo layers on
//    style.load (setStyle drops custom layers; DOM markers survive; their contents are portals, so they re-render
//    with the theme like any other child);
//  - never throws: no WebGL -> a themed empty field; a failed Amazon Location descriptor -> the OSM fallback; no tiles
//    at all -> every style has a background layer in the theme's ground colour.
import { useEffect, useRef, useState } from 'preact/hooks';
import { Fragment } from 'preact';
import { createPortal } from 'preact/compat';
import { AttributionControl, Map as MlMap, Marker, setWorkerUrl, type StyleSpecification, type GeoJSONSource } from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url';
import 'maplibre-gl/dist/maplibre-gl.css';
import './livemap.css';
import { gpsState, onGpsFix } from '../lib/gps';
import type { GpsFix } from '../lib/recorder';
import { mapStyleFor, osmStyle, type LocationEnv } from '../lib/mapstyle';
import { useTheme } from '../theme/theme';
import { THEMES, type HazardKind, type ThemeId } from '../theme/themes';
import { HazardIcon, Severity, UiIcon } from './icons';
import { HeadingTracker, circleRing } from './heading';
import { bearingDeg, haversineM } from '../lib/geo';

setWorkerUrl(workerUrl);

export interface MapMark {
  id: string;
  lat: number;
  lon: number;
  kind: HazardKind;                     // 'breaker' | 'pothole' | 'bump' | 'rough'
  grade?: 1 | 2 | 3;
  source: 'live' | 'label' | 'detection';
  t: number;                            // epoch ms (newest mark gets the "fresh" ping for a few seconds)
  /** Drive detail: a detector event worth showing by default (live: it popped/spoke; offline: the breaker rule). */
  confident?: boolean;
  /** Road map: not confirmed yet ("possible"), drawn lighter. */
  possible?: boolean;
}

export interface LiveMapProps {
  marks?: MapMark[];
  track?: [number, number][];           // [lon, lat][]
  /** Override the GPS fix (gallery, replay). Default: the live watch (gps.ts gpsState.last + onGpsFix). */
  fix?: GpsFix | null;
  follow?: boolean;                     // start following the fix (default true)
  headingUp?: boolean;                  // default: the theme's (all three drafts are heading-up)
  pitch?: number;                       // default: the theme's (cockpit 36, vivid 50, sign 0); 0 when north-up
  zoom?: number;                        // default: the theme's
  center?: [number, number];            // [lon, lat] before the first fix (default Bengaluru centre)
  tiles?: boolean;                      // false = background only, no network (tests, offline demo)
  preferOsm?: boolean;                  // ignore the Amazon Location key
  interactive?: boolean;                // default true
  /** Screen padding so the puck sits low (e.g. { bottom: 260 } under a bottom sheet). */
  padding?: { top?: number; bottom?: number; left?: number; right?: number };
  showRecenter?: boolean;               // default true
  /** Past drives: arrows along the track in the direction of travel, and Start / End pills at its ends. */
  trackArrows?: boolean;
  freshMs?: number;                     // how long a new mark pings (default 4000)
  /** Tap on a mark (Road map card). Marks are only tappable when this is set. */
  onMarkClick?: (id: string) => void;
  /** The mark drawn as selected (a ring), e.g. the one whose card is open. */
  selectedId?: string | null;
  env?: LocationEnv;                    // tests only
  theme?: ThemeId;
  class?: string;
  onReady?: (map: MlMap) => void;
}

const DEFAULT_CENTER: [number, number] = [77.5946, 12.9716];
const TRACK = 'sba-track', HALO = 'sba-halo', ARROW = 'sba-arrow', ARROWS = 'sba-track-arrows';
const emptyFC = { type: 'FeatureCollection' as const, features: [] };

function Puck({ t, heading }: { t: ThemeId; heading: number | null }) {
  const hasH = heading != null;
  if (t === 'cockpit') {
    return (
      <div class="sba-puck" data-theme={t}>
        <svg viewBox="0 0 46 46" aria-hidden="true">
          <circle cx="23" cy="23" r="15" class="ring" />
          {hasH ? <path d="M23 10 L30 30 L23 25.5 L16 30 Z" class="arrow" /> : <circle cx="23" cy="23" r="6" class="arrow" />}
        </svg>
      </div>
    );
  }
  if (t === 'vivid') {
    return (
      <div class="sba-puck" data-theme={t}>
        <span class="core">{hasH ? <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.5l7.5 18-7.5-4.2-7.5 4.2z" /></svg> : null}</span>
      </div>
    );
  }
  return (
    <div class="sba-puck" data-theme={t}>
      {hasH && <span class="cone" />}
      <span class="dot">{hasH ? <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path d="M12 3 L19 19 L12 15.5 L5 19 Z" fill="#fff" /></svg> : null}</span>
    </div>
  );
}

function MarkEl({ m, t, fresh, passed, onClick, selected }: { m: MapMark; t: ThemeId; fresh: boolean; passed: boolean; onClick?: () => void; selected?: boolean }) {
  const hollow = m.source === 'label';
  const g = m.grade;
  const cls = `sba-mark sba-mark--${m.kind} sba-mark--${m.source}${fresh ? ' is-fresh' : ''}${passed ? ' is-passed' : ''}${g ? ` g${g}` : ''}`
    + `${m.possible ? ' is-possible' : ''}${onClick ? ' is-tappable' : ''}${selected ? ' is-selected' : ''}`;
  const tap = onClick ? { onClick: (e: Event) => { e.stopPropagation(); onClick(); }, role: 'button' as const, 'aria-label': 'Speed breaker details', 'data-mark': m.id } : {};
  if (m.kind === 'bump' || (t === 'cockpit' && passed && !hollow)) {
    // cockpit (draft 1): a passed hazard keeps only a dim road mark, no disc
    return <div class={cls} data-theme={t} {...tap}><span class="sba-mark__dot" />{fresh && <span class="sba-mark__ping" />}</div>;
  }
  if (t === 'vivid' && m.kind === 'rough' && !hollow) {
    return <div class={cls} data-theme={t} {...tap}><span class="sba-mark__chip"><i />Rough road</span></div>;
  }
  // grade drives the size, as in the drafts (cockpit disc 34/38/44, vivid token 30/38/46, sign triangle 34/40/48)
  const sizes: Record<ThemeId, [number, number, number]> = { cockpit: [34, 38, 44], vivid: [30, 38, 46], sign: [34, 40, 48] };
  // offline-detector marks (drive detail) are smaller, inside a dashed ring, beside the live ones: never mistaken for them
  const det = m.source === 'detection';
  const size = hollow ? (t === 'sign' ? 32 : 30) : det ? (t === 'sign' ? 26 : 24) : sizes[t][(g ?? 2) - 1];
  return (
    <div class={cls} data-theme={t} {...tap}>
      {fresh && <span class="sba-mark__ping" />}
      <HazardIcon kind={m.kind} theme={t} size={size} variant={hollow ? 'hollow' : 'filled'} />
      {!hollow && g ? <Severity grade={g} theme={t} size={t === 'sign' ? size / 42 : 1} class="sba-mark__sev" /> : null}
      {t === 'cockpit' && !hollow && !det && <span class="sba-mark__stem" />}
    </div>
  );
}

/** Behind the puck (more than 90° off the heading, beyond the GPS accuracy): drawn dimmed, as in draft 1. */
function isPassed(m: MapMark, fix: GpsFix | null, heading: number | null): boolean {
  if (!fix || heading == null) return false;
  if (haversineM(fix.lat, fix.lon, m.lat, m.lon) <= Math.max(10, fix.acc_m ?? 0)) return false;
  const b = bearingDeg(fix.lat, fix.lon, m.lat, m.lon);
  const d = Math.abs(((b - heading + 540) % 360) - 180);
  return d > 90;
}

function trackFC(track: [number, number][] | undefined) {
  const pts = (track ?? []).filter((p) => Number.isFinite(p[0]) && Number.isFinite(p[1]));
  if (pts.length < 2) return emptyFC;
  return { type: 'FeatureCollection' as const, features: [{ type: 'Feature' as const, properties: {}, geometry: { type: 'LineString' as const, coordinates: pts } }] };
}
function haloFC(fix: GpsFix | null) {
  if (!fix || fix.acc_m == null || !Number.isFinite(fix.acc_m) || fix.acc_m <= 0) return emptyFC;
  const r = Math.min(fix.acc_m, 500);
  return { type: 'FeatureCollection' as const, features: [{ type: 'Feature' as const, properties: {}, geometry: { type: 'Polygon' as const, coordinates: [circleRing(fix.lat, fix.lon, r)] } }] };
}

/** A chevron pointing east (MapLibre turns line-placed icons along the line, first point to last), in the track colour
 * with a dark outline so it reads on the track and on the ground. Drawn once per style (setStyle drops images). */
function addArrowImage(map: MlMap, colour: string) {
  if (map.hasImage(ARROW) || typeof document === 'undefined') return;
  const px = 2, w = 22 * px, h = 22 * px;
  const cv = document.createElement('canvas'); cv.width = w; cv.height = h;
  const g = cv.getContext('2d');
  if (!g) return; // jsdom / no canvas: no arrows, nothing breaks
  g.lineCap = 'round'; g.lineJoin = 'round';
  const chev = () => { g.beginPath(); g.moveTo(7 * px, 4 * px); g.lineTo(16 * px, 11 * px); g.lineTo(7 * px, 18 * px); g.stroke(); };
  g.strokeStyle = 'rgba(0,0,0,0.75)'; g.lineWidth = 7 * px; chev();
  g.strokeStyle = colour; g.lineWidth = 3.5 * px; chev();
  map.addImage(ARROW, g.getImageData(0, 0, w, h), { pixelRatio: px });
}

function addOverlayLayers(map: MlMap, t: ThemeId) {
  const c = THEMES[t].map.colours;
  if (!map.getSource(HALO)) map.addSource(HALO, { type: 'geojson', data: emptyFC });
  if (!map.getSource(TRACK)) map.addSource(TRACK, { type: 'geojson', data: emptyFC });
  const add = (spec: Parameters<MlMap['addLayer']>[0]) => { if (!map.getLayer(spec.id)) map.addLayer(spec); };
  add({ id: 'sba-halo-fill', type: 'fill', source: HALO, paint: { 'fill-color': c.halo, 'fill-opacity': t === 'sign' ? 0.22 : t === 'vivid' ? 0.18 : 0.13 } });
  add({ id: 'sba-halo-line', type: 'line', source: HALO, paint: { 'line-color': c.haloLine, 'line-opacity': 0.55, 'line-width': t === 'cockpit' ? 1 : 2 } });
  if (t === 'sign') {
    add({ id: 'sba-track-case', type: 'line', source: TRACK, layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': '#ffffff', 'line-width': 9 } });
    add({ id: 'sba-track', type: 'line', source: TRACK, layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': c.track, 'line-width': 5 } });
  } else {
    add({ id: 'sba-track-glow', type: 'line', source: TRACK, layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': c.trackGlow, 'line-opacity': t === 'vivid' ? 0.55 : 0.25, 'line-width': t === 'vivid' ? 22 : 9, 'line-blur': t === 'vivid' ? 12 : 6 } });
    add({ id: 'sba-track', type: 'line', source: TRACK, layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': c.track, 'line-opacity': t === 'vivid' ? 1 : 0.9, 'line-width': t === 'vivid' ? 9 : 2.5 } });
  }
  addArrowImage(map, c.track);
  if (map.hasImage(ARROW)) {
    add({ id: ARROWS, type: 'symbol', source: TRACK, layout: { 'symbol-placement': 'line', 'symbol-spacing': 60, 'icon-image': ARROW,
      'icon-size': t === 'sign' ? 1.15 : 1, 'icon-rotation-alignment': 'map', 'icon-allow-overlap': true, 'icon-ignore-placement': true, visibility: 'none' } });
  }
}

export function LiveMap(props: LiveMapProps) {
  const cur = useTheme();
  const t = props.theme ?? cur;
  const view = THEMES[t].map.view;
  const headingUp = props.headingUp ?? view.headingUp;
  const pitch = headingUp ? (props.pitch ?? view.pitch) : 0;
  const zoom = props.zoom ?? view.zoom;

  const box = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MlMap | null>(null);
  const puckRef = useRef<Marker | null>(null);
  const puckEl = useRef<HTMLDivElement | null>(null);
  const marksRef = useRef(new Map<string, { marker: Marker; anchor: string; pos: string; off: string }>());
  const markEls = useRef(new Map<string, HTMLDivElement>());
  const tracker = useRef(new HeadingTracker());
  const [fix, setFix] = useState<GpsFix | null>(props.fix !== undefined ? props.fix : gpsState.last);
  const [heading, setHeading] = useState<number | null>(null);
  const [following, setFollowing] = useState(props.follow ?? true);
  const [failed, setFailed] = useState(false);
  const [styleTick, setStyleTick] = useState(0);
  const styleState = useRef({ amazon: false, loaded: false });
  const latest = useRef({ t, props, fix, heading, following, headingUp, pitch, zoom });
  latest.current = { t, props, fix, heading, following, headingUp, pitch, zoom };

  // ---- fix source: prop override or the live GPS watch
  useEffect(() => {
    if (props.fix !== undefined) { setFix(props.fix); return; }
    setFix(gpsState.last);
    return onGpsFix((f) => setFix(f));
  }, [props.fix]);
  useEffect(() => { if (fix) setHeading(tracker.current.push(fix)); }, [fix]);

  // ---- create the map once
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const { t: t0, props: p0 } = latest.current;
    const choice = mapStyleFor(t0, { tiles: p0.tiles, preferOsm: p0.preferOsm, env: p0.env });
    const start = latest.current.fix ? [latest.current.fix.lon, latest.current.fix.lat] as [number, number] : (p0.center ?? DEFAULT_CENTER);
    let map: MlMap;
    try {
      map = new MlMap({
        container: el,
        style: (choice.kind === 'amazon' ? choice.url : choice.style) as StyleSpecification | string,
        center: start, zoom: latest.current.zoom, pitch: latest.current.pitch, bearing: 0,
        attributionControl: false, interactive: p0.interactive ?? true, fadeDuration: 0, maxPitch: 70,
      });
    } catch (e) {
      console.warn('LiveMap: map could not start (WebGL?)', e);
      setFailed(true);
      return;
    }
    mapRef.current = map;
    map.addControl(new AttributionControl({ compact: false }), 'bottom-right'); // OSM attribution always visible
    styleState.current = { amazon: choice.kind === 'amazon', loaded: false };
    map.on('error', (ev) => {
      // An Amazon descriptor that fails (offline, key revoked) leaves no style at all: swap to the OSM look. Only an
      // error BEFORE this style's style.load counts (a failed tile later must not flip a working Amazon map to OSM).
      const st = styleState.current;
      if (st.amazon && !st.loaded) {
        st.amazon = false;
        console.warn('LiveMap: Amazon Location style failed, using OSM', ev?.error);
        map.setStyle(osmStyle(latest.current.t, latest.current.props.tiles !== false) as StyleSpecification);
      }
    });
    map.on('style.load', () => {
      styleState.current.loaded = true;
      try { addOverlayLayers(map, latest.current.t); } catch (e) { console.warn('LiveMap overlays', e); }
      setStyleTick((n) => n + 1);
    });
    const unfollow = (e: { originalEvent?: unknown }) => { if (e.originalEvent) setFollowing(false); };
    map.on('dragstart', unfollow);
    map.on('rotatestart', unfollow);
    map.on('pitchstart', unfollow);
    if (p0.padding) map.setPadding({ top: 0, bottom: 0, left: 0, right: 0, ...p0.padding });
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(() => map.resize()) : null;
    ro?.observe(el);
    map.once('load', () => latest.current.props.onReady?.(map));
    return () => {
      ro?.disconnect();
      marksRef.current.forEach((m) => m.marker.remove());
      marksRef.current.clear();
      puckRef.current?.remove();
      puckRef.current = null;
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // ---- theme change: new base style (overlay layers come back on style.load)
  const lastStyleKey = useRef(`${t}|${props.tiles}|${props.preferOsm}`);
  useEffect(() => {
    const map = mapRef.current;
    const key = `${t}|${props.tiles}|${props.preferOsm}`;
    if (!map || key === lastStyleKey.current) return;
    lastStyleKey.current = key;
    const choice = mapStyleFor(t, { tiles: props.tiles, preferOsm: props.preferOsm, env: props.env });
    styleState.current = { amazon: choice.kind === 'amazon', loaded: false };
    try { map.setStyle((choice.kind === 'amazon' ? choice.url : choice.style) as StyleSpecification | string, { diff: false }); }
    catch (e) { console.warn('LiveMap setStyle', e); }
  }, [t, props.tiles, props.preferOsm]);

  // ---- padding
  useEffect(() => {
    const map = mapRef.current;
    if (map && props.padding) map.setPadding({ top: 0, bottom: 0, left: 0, right: 0, ...props.padding });
  }, [props.padding?.top, props.padding?.bottom, props.padding?.left, props.padding?.right]);

  // ---- track + halo data (after every style load too)
  useEffect(() => {
    const map = mapRef.current;
    (map?.getSource(TRACK) as GeoJSONSource | undefined)?.setData(trackFC(props.track));
  }, [props.track, styleTick]);
  useEffect(() => {
    const map = mapRef.current;
    (map?.getSource(HALO) as GeoJSONSource | undefined)?.setData(haloFC(fix));
  }, [fix, styleTick]);
  useEffect(() => {
    const map = mapRef.current;
    if (map?.getLayer(ARROWS)) map.setLayoutProperty(ARROWS, 'visibility', props.trackArrows ? 'visible' : 'none');
  }, [props.trackArrows, styleTick]);

  // ---- Start / End pills at the track's ends (past drives only)
  const endsRef = useRef<Marker[]>([]);
  useEffect(() => {
    const map = mapRef.current;
    endsRef.current.forEach((m) => m.remove()); endsRef.current = [];
    const pts = (props.track ?? []).filter((p) => Number.isFinite(p[0]) && Number.isFinite(p[1]));
    if (!map || !props.trackArrows || pts.length < 2) return;
    const pill = (txt: string, cls: string) => { const el = document.createElement('div'); el.className = `sba-end ${cls}`; el.textContent = txt; el.style.zIndex = '2'; return el; };
    endsRef.current = [
      new Marker({ element: pill('Start', 'sba-end--start'), anchor: 'bottom', offset: [0, -6] }).setLngLat(pts[0]).addTo(map),
      new Marker({ element: pill('End', 'sba-end--end'), anchor: 'bottom', offset: [0, -6] }).setLngLat(pts[pts.length - 1]).addTo(map),
    ];
    return () => { endsRef.current.forEach((m) => m.remove()); endsRef.current = []; };
  }, [props.track, props.trackArrows, failed]);

  // ---- puck marker (rotates with the map, so the arrow points along the heading on the ground). Its content is a
  // portal (see the JSX below), so no nested preact render roots.
  if (typeof document !== 'undefined' && !puckEl.current) { puckEl.current = document.createElement('div'); puckEl.current.style.zIndex = '3'; }
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !puckEl.current) return;
    if (!fix) { puckRef.current?.remove(); puckRef.current = null; return; }
    if (!puckRef.current) {
      puckRef.current = new Marker({ element: puckEl.current, rotationAlignment: 'map', pitchAlignment: 'map' }).setLngLat([fix.lon, fix.lat]).addTo(map);
    }
    puckRef.current.setLngLat([fix.lon, fix.lat]);
    puckRef.current.setRotation(heading ?? 0);
  }, [fix, heading, failed]);

  // ---- camera follow
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !fix || !following) return;
    const bearing = headingUp ? (heading ?? map.getBearing()) : 0;
    map.easeTo({ center: [fix.lon, fix.lat], bearing, pitch, zoom: map.getZoom() || zoom, duration: 700, essential: true });
  }, [fix, heading, following, headingUp, pitch]);

  // ---- hazard marks (keyed by id; re-rendered when the mark or the theme changes)
  const [now, setNow] = useState(Date.now());
  const freshMs = props.freshMs ?? 4000;
  useEffect(() => {
    const newest = Math.max(0, ...(props.marks ?? []).map((m) => m.t));
    const left = newest + freshMs - Date.now();
    if (left <= 0) { if (now < newest + freshMs) setNow(Date.now()); return; } // expired already: drop the ping now
    const id = setTimeout(() => setNow(Date.now()), left + 50);
    return () => clearTimeout(id);
  }, [props.marks, freshMs]);
  const validMarks = (props.marks ?? []).filter((m) => Number.isFinite(m.lat) && Number.isFinite(m.lon));
  const markEl = (id: string) => {
    let el = markEls.current.get(id);
    if (!el) { el = document.createElement('div'); markEls.current.set(id, el); }
    return el;
  };
  if (typeof document !== 'undefined') validMarks.forEach((m) => markEl(m.id));
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const seen = new Set<string>();
    for (const m of validMarks) {
      seen.add(m.id);
      // passenger taps sit beside the road, detector/live marks on it (all three drafts)
      const chip = t === 'vivid' && m.kind === 'rough' && m.source !== 'label';
      const passed = isPassed(m, fix, heading);
      const offset: [number, number] = m.source === 'label' ? [-26, 0] : m.source === 'detection' ? [24, 0] : chip ? [18, 0] : [0, 0];
      const anchor = chip ? 'left' : t === 'cockpit' && m.source === 'live' && m.kind !== 'bump' && !passed ? 'bottom' : 'center';
      const pos = `${m.lon},${m.lat}`, off = offset.join(',');
      const have = marksRef.current.get(m.id);
      if (have && have.anchor === anchor) {
        if (have.pos !== pos) { have.marker.setLngLat([m.lon, m.lat]); have.pos = pos; }
        if (have.off !== off) { have.marker.setOffset(offset); have.off = off; }
        continue;
      }
      have?.marker.remove();
      const el = markEl(m.id);
      el.style.zIndex = m.kind === 'bump' ? '1' : '2'; // road studs under the signs; the puck (3) on top
      const marker = new Marker({ element: el, anchor, offset, pitchAlignment: 'viewport', rotationAlignment: 'viewport' }).setLngLat([m.lon, m.lat]).addTo(map);
      marksRef.current.set(m.id, { marker, anchor, pos, off });
    }
    marksRef.current.forEach((v, id) => { if (!seen.has(id)) { v.marker.remove(); marksRef.current.delete(id); } });
    markEls.current.forEach((_, id) => { if (!seen.has(id)) markEls.current.delete(id); });
  }, [props.marks, t, failed, fix, heading]);
  // the selected mark (Road map card) on top of its neighbours: each marker element is its own stacking context
  useEffect(() => {
    for (const m of validMarks) {
      const el = markEls.current.get(m.id);
      if (el) el.style.zIndex = m.id === props.selectedId ? '4' : m.kind === 'bump' ? '1' : '2';
    }
  }, [props.selectedId, props.marks]);

  const recenter = () => {
    setFollowing(true);
    const map = mapRef.current;
    const f = latest.current.fix;
    if (map && f) map.easeTo({ center: [f.lon, f.lat], bearing: headingUp ? (heading ?? 0) : 0, pitch, zoom, duration: 500 });
  };

  return (
    <div class={`sba-livemap ${props.class ?? ''}`} data-theme={t} style={{ background: THEMES[t].map.colours.background }}>
      <div ref={box} class="sba-livemap__canvas" />
      {failed && <div class="sba-livemap__nogl">Map unavailable on this device</div>}
      {(props.showRecenter ?? true) && !following && fix && (
        <button type="button" class="sba-livemap__recenter" onClick={recenter} aria-label="Recenter on my position">
          <UiIcon name="recenter" theme={t} size={22} /><span>Recenter</span>
        </button>
      )}
      {fix && puckEl.current && createPortal(<Puck t={t} heading={heading} />, puckEl.current)}
      {validMarks.map((m) => {
        const el = markEls.current.get(m.id);
        const click = props.onMarkClick;
        return el ? <Fragment key={m.id}>{createPortal(<MarkEl m={m} t={t} fresh={now - m.t < freshMs} passed={isPassed(m, fix, heading)}
          onClick={click ? () => click(m.id) : undefined} selected={props.selectedId === m.id} />, el)}</Fragment> : null;
      })}
    </div>
  );
}
