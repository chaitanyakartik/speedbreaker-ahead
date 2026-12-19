// The three switchable themes, one per design draft (docs/design-drafts/*). Pure data: no DOM, no maplibre, so node
// tests can import it. CSS variables are applied on <html> by theme.ts; the component rules live in theme.css keyed by
// [data-theme=...]. Every colour has one meaning (the drafts' rule): hazard classes, you, rec, crash, surfaces, text.
//
// Map colours are separate hex values (MapLibre paint wants plain colours; the cockpit CSS uses oklch()). The cockpit
// hexes are the ones draft-1's app.js already uses for its map layers.

export type ThemeId = 'cockpit' | 'vivid' | 'sign';
export const THEME_IDS: readonly ThemeId[] = ['cockpit', 'vivid', 'sign'];
export const DEFAULT_THEME: ThemeId = 'vivid'; // owner 2026-12-19: Vivid (Cockpit was the default before)

export type HazardKind = 'breaker' | 'pothole' | 'bump' | 'rough';
export type RoadKind = 'good' | 'bad';

/** Amazon Location Maps v2 style choice (style descriptor `<style>/descriptor?color-scheme=<scheme>`). */
export interface LocationStyle { style: 'Standard' | 'Monochrome'; scheme: 'Dark' | 'Light' }

/** OSM raster fallback: the draft's own paint values for the standard OSM tiles. */
export interface RasterLook {
  background: string;
  paint: {
    'raster-saturation'?: number;
    'raster-contrast'?: number;
    'raster-brightness-min'?: number;
    'raster-brightness-max'?: number;
    'raster-opacity'?: number;
    'raster-hue-rotate'?: number;
  };
}

export interface MapColours {
  breaker: string; pothole: string; bump: string; rough: string; good: string; bad: string;
  you: string; track: string; trackGlow: string; halo: string; haloLine: string; background: string;
}

/** Camera defaults per theme (the drafts: cockpit heading-up pitched 36°, vivid heading-up pitched ~50°, sign heading-up flat). */
export interface MapView { headingUp: boolean; pitch: number; zoom: number }

export interface ThemeLabels {
  stage: { survey: string; map: string; warn: string };
  holdToStop: string;
  holdHint: string;
  speak: string;
  crashTitle: string;
  crashSub: string;
  imOk: string;
  sendNow: string;
  kmh: string;
}

export interface ThemeDef {
  id: ThemeId;
  name: string;          // shown in the picker
  blurb: string;         // one line in the picker
  dark: boolean;         // <meta name=theme-color> / color-scheme
  fontUi: string;
  fontNum: string;
  /** CSS custom properties applied on <html>. All namespaced --sba-* so they never clash with web/src/style.css. */
  vars: Record<string, string>;
  map: { location: LocationStyle; osm: RasterLook; colours: MapColours; view: MapView };
  labels: ThemeLabels;
  /** Hazard display names (same in all three today; kept per theme so a theme can shorten them). */
  hazardNames: Record<HazardKind | RoadKind, string>;
  /** Three colours for the picker swatch: ground, primary accent, secondary accent. */
  swatch: [string, string, string];
}

const HAZARD_NAMES: ThemeDef['hazardNames'] = {
  breaker: 'Speed breaker', pothole: 'Pothole', bump: 'Small bump', rough: 'Rough road', good: 'Good road', bad: 'Bad road',
};

const BASE_LABELS: ThemeLabels = {
  stage: { survey: 'Survey', map: 'Map', warn: 'Warn' },
  holdToStop: 'Hold to stop',
  holdHint: 'keep pressed 2 s',
  speak: 'Speak',
  crashTitle: 'Crash detected',
  crashSub: 'An alert with your location goes out when this reaches zero.',
  imOk: "I'm OK",
  sendNow: 'Send alert now',
  kmh: 'km/h',
};

// ---------- draft 1: Night cockpit ----------
const cockpit: ThemeDef = {
  id: 'cockpit',
  name: 'Night cockpit',
  blurb: 'Instrument black, one big numeral, colour only where it means something',
  dark: true,
  fontUi: '"Sofia Sans Condensed", system-ui, sans-serif',
  fontNum: '"Sofia Sans Extra Condensed", "Sofia Sans Condensed", system-ui, sans-serif',
  vars: {
    '--sba-bg': '#07080a',
    '--sba-surface': 'oklch(0.175 0.006 260)',
    '--sba-surface-2': 'oklch(0.22 0.008 260)',
    '--sba-line': 'oklch(1 0 0 / 0.11)',
    '--sba-line-2': 'oklch(1 0 0 / 0.2)',
    '--sba-text': 'oklch(0.965 0.004 260)',
    '--sba-text-2': 'oklch(0.79 0.008 260)',
    '--sba-text-3': 'oklch(0.66 0.01 260)',
    '--sba-on-accent': '#160f02',
    '--sba-breaker': 'oklch(0.83 0.155 76)',
    '--sba-pothole': 'oklch(0.70 0.21 308)',
    '--sba-bump': 'oklch(0.83 0.155 76)',
    '--sba-rough': 'oklch(0.71 0.18 18)',
    '--sba-good': 'oklch(0.85 0.13 168)',
    '--sba-bad': 'oklch(0.71 0.18 18)',
    '--sba-you': 'oklch(0.93 0.045 222)',
    '--sba-rec': 'oklch(0.65 0.22 27)',
    '--sba-crash': 'oklch(0.43 0.17 27)',
    '--sba-focus': 'oklch(0.93 0.045 222)',
    '--sba-r-sm': '10px',
    '--sba-r-md': '16px',
    '--sba-r-lg': '20px',
    '--sba-r-xl': '22px',
    '--sba-shadow': '0 10px 30px -8px #000c',
    '--sba-shadow-sm': '0 4px 10px -2px #000',
    '--sba-ease': 'cubic-bezier(0.16, 1, 0.3, 1)',
    '--sba-pop-ease': 'cubic-bezier(0.16, 1, 0.3, 1)',
  },
  map: {
    location: { style: 'Monochrome', scheme: 'Dark' },
    // draft-1 app.js: OSM desaturated and inverted (brightness-min > max) into a near-black monochrome night map
    osm: { background: '#07080a', paint: { 'raster-saturation': -1, 'raster-contrast': 0.18, 'raster-brightness-min': 0.5, 'raster-brightness-max': 0 } },
    colours: {
      breaker: '#f5b440', pothole: '#b56cf0', bump: '#f5b440', rough: '#f0697a', good: '#5fe3bf', bad: '#f0697a',
      you: '#d3ecf8', track: '#d3ecf8', trackGlow: '#d3ecf8', halo: '#d3ecf8', haloLine: '#d3ecf8', background: '#0a0b0d',
    },
    view: { headingUp: true, pitch: 36, zoom: 17 },
  },
  labels: { ...BASE_LABELS, crashSub: 'Alert goes out with your location in' },
  hazardNames: HAZARD_NAMES,
  swatch: ['#07080a', '#f5b440', '#b56cf0'],
};

// ---------- draft 2: Vivid signal ----------
const vivid: ThemeDef = {
  id: 'vivid',
  name: 'Vivid signal',
  blurb: 'Deep indigo, chunky colour tokens, springy pops',
  dark: true,
  fontUi: '"Baloo 2", ui-rounded, system-ui, sans-serif',
  fontNum: '"Baloo 2", ui-rounded, system-ui, sans-serif',
  vars: {
    '--sba-bg': '#0d1142',
    '--sba-surface': '#171c5e',
    '--sba-surface-2': '#232a7a',
    '--sba-line': 'rgba(185, 189, 240, .18)',
    '--sba-line-2': 'rgba(185, 189, 240, .3)',
    '--sba-text': '#f4f5ff',
    '--sba-text-2': '#b9bdf0',
    '--sba-text-3': '#9599d6',
    '--sba-on-accent': '#0b0e33',
    '--sba-glass': 'rgba(23, 28, 94, .74)',
    '--sba-glass-hi': 'rgba(255, 255, 255, .10)',
    '--sba-breaker': '#ffc72c',
    '--sba-breaker-deep': '#e3a400',
    '--sba-pothole': '#ff5a5f',
    '--sba-pothole-deep': '#e23a43',
    '--sba-bump': '#23e0bd',
    '--sba-bump-deep': '#14b498',
    '--sba-rough': '#b48cff',
    '--sba-good': '#5be37d',
    '--sba-good-deep': '#34b956',
    '--sba-bad': '#ff8a3d',
    '--sba-you': '#4aa8ff',
    '--sba-rec': '#ff2d4b',
    '--sba-crash': '#e8213f',
    '--sba-focus': '#ffc72c',
    '--sba-r-sm': '12px',
    '--sba-r-md': '18px',
    '--sba-r-lg': '26px',
    '--sba-r-xl': '34px',
    '--sba-shadow': '0 14px 34px rgba(4, 6, 30, .5)',
    '--sba-shadow-sm': '0 8px 18px rgba(4, 6, 30, .45)',
    '--sba-ease': 'cubic-bezier(.16, 1, .3, 1)',
    '--sba-pop-ease': 'cubic-bezier(.34, 1.56, .64, 1)',
  },
  map: {
    location: { style: 'Standard', scheme: 'Dark' },
    // draft-2 drew a dark tile set at 62% over the indigo ground. OSM standard is light, so invert it first (as draft 1)
    // and let the indigo show through.
    osm: { background: '#0d1142', paint: { 'raster-saturation': -1, 'raster-contrast': 0.45, 'raster-brightness-min': 0.55, 'raster-brightness-max': 0, 'raster-opacity': 0.62 } },
    colours: {
      breaker: '#ffc72c', pothole: '#ff5a5f', bump: '#23e0bd', rough: '#b48cff', good: '#5be37d', bad: '#ff8a3d',
      you: '#4aa8ff', track: '#4aa8ff', trackGlow: '#4aa8ff', halo: '#4aa8ff', haloLine: '#4aa8ff', background: '#0d1142',
    },
    view: { headingUp: true, pitch: 50, zoom: 16.9 },
  },
  labels: { ...BASE_LABELS, stage: { survey: 'SURVEY', map: 'MAP', warn: 'WARN' }, crashSub: 'Alerting in' },
  hazardNames: HAZARD_NAMES,
  swatch: ['#0d1142', '#ffc72c', '#ff5a5f'],
};

// ---------- draft 3: Road sign ----------
const sign: ThemeDef = {
  id: 'sign',
  name: 'Road sign',
  blurb: 'IRC warning triangles, a speed-limit disc, hi-vis yellow on black',
  dark: true,
  fontUi: '"Overpass", system-ui, sans-serif',
  fontNum: '"Overpass", system-ui, sans-serif',
  vars: {
    '--sba-bg': '#1B1D21',
    '--sba-surface': '#2A2D33',
    '--sba-surface-2': '#34383f',
    '--sba-line': '#444a52',
    '--sba-line-2': '#5a616b',
    '--sba-text': '#FFFFFF',
    '--sba-text-2': '#B9BEC7',
    '--sba-text-3': '#9aa0aa',
    '--sba-on-accent': '#121212',
    '--sba-sign-red': '#D21F26',
    '--sba-sign-white': '#FFFFFF',
    '--sba-sign-black': '#121212',
    '--sba-kerb': '#FFC700',
    '--sba-info': '#0A5BB4',
    '--sba-hwy': '#00703C',
    '--sba-hwy-hi': '#00A859',
    '--sba-breaker': '#D21F26',
    '--sba-pothole': '#D21F26',
    '--sba-bump': '#FFC700',
    '--sba-rough': '#FFC700',
    '--sba-good': '#00703C',
    '--sba-bad': '#FFC700',
    '--sba-you': '#0A5BB4',
    '--sba-rec': '#FF3B30',
    '--sba-crash': '#C8102E',
    '--sba-focus': '#FFC700',
    '--sba-r-sm': '6px',
    '--sba-r-md': '10px',
    '--sba-r-lg': '10px',
    '--sba-r-xl': '14px',
    '--sba-shadow': '0 6px 18px rgba(0, 0, 0, .35), 0 1px 3px rgba(0, 0, 0, .4)',
    '--sba-shadow-sm': '0 2px 4px rgba(0, 0, 0, .5)',
    '--sba-ease': 'cubic-bezier(.16, 1, .3, 1)',
    '--sba-pop-ease': 'cubic-bezier(.16, 1, .3, 1)',
  },
  map: {
    location: { style: 'Standard', scheme: 'Light' },
    // draft-3 app.js: OSM standard, desaturated and dimmed so the signs stay brightest
    osm: { background: '#2b2e33', paint: { 'raster-brightness-max': 0.6, 'raster-saturation': -0.9, 'raster-contrast': -0.05 } },
    colours: {
      breaker: '#D21F26', pothole: '#D21F26', bump: '#FFC700', rough: '#FFC700', good: '#00703C', bad: '#FFC700',
      you: '#0A5BB4', track: '#0A5BB4', trackGlow: '#FFFFFF', halo: '#0A5BB4', haloLine: '#0A5BB4', background: '#2b2e33',
    },
    view: { headingUp: true, pitch: 0, zoom: 16.5 },
  },
  labels: { ...BASE_LABELS, stage: { survey: 'SURVEY', map: 'MAP', warn: 'WARN' }, holdHint: '2 s · ends the drive' },
  hazardNames: HAZARD_NAMES,
  swatch: ['#121212', '#FFC700', '#D21F26'],
};

export const THEMES: Record<ThemeId, ThemeDef> = { cockpit, vivid, sign };

export function isThemeId(x: unknown): x is ThemeId {
  return typeof x === 'string' && (THEME_IDS as readonly string[]).includes(x);
}

/** Text for a severity grade (1-3, the app's grade scale). */
export function gradeLabel(grade: 1 | 2 | 3 | null | undefined): string {
  return grade ? `severity ${grade}` : 'severity unknown';
}
