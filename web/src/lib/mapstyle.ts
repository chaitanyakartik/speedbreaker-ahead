// Base-map style per theme. Amazon Location Maps v2 when a key is configured (VITE_LOCATION_KEY + VITE_LOCATION_REGION,
// injected at build time by tools/amplify_deploy.sh), else OSM standard raster tiles painted the way each design draft
// paints them, with the OSM attribution. Pure: no maplibre import, so node tests can use it.
//
// Every style has a background layer in the theme's ground colour, so a map with no tiles (offline, blocked, 403) is a
// dark/neutral field, never white. A remote Amazon descriptor that fails to load is replaced by osmStyle() by the caller
// (components/LiveMap.tsx listens for the error).
import { THEMES, type ThemeId } from '../theme/themes';

export const OSM_TILES = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
export const OSM_ATTRIBUTION = '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors';

export interface LocationEnv { VITE_LOCATION_KEY?: string; VITE_LOCATION_REGION?: string }

// A minimal StyleSpecification shape (kept local so this file does not import maplibre types at runtime or in tests).
export interface RasterStyle {
  version: 8;
  sources: Record<string, { type: 'raster'; tiles: string[]; tileSize: number; maxzoom: number; attribution: string }>;
  layers: ({ id: string; type: 'background'; paint: Record<string, unknown> } | { id: string; type: 'raster'; source: string; paint: Record<string, unknown> })[];
}

export type MapStyleChoice =
  | { kind: 'amazon'; url: string; attribution: string; background: string }
  | { kind: 'osm'; style: RasterStyle; attribution: string; background: string }
  | { kind: 'none'; style: RasterStyle; attribution: string; background: string };

function readEnv(): LocationEnv {
  try { return (import.meta.env as LocationEnv | undefined) ?? {}; } catch { return {}; }
}

/** The Amazon Location v2 style descriptor URL for a theme, or null without a key/region. */
export function amazonStyleUrl(theme: ThemeId, env: LocationEnv = readEnv()): string | null {
  const key = env.VITE_LOCATION_KEY?.trim();
  const region = env.VITE_LOCATION_REGION?.trim();
  if (!key || !region) return null;
  const { style, scheme } = THEMES[theme].map.location;
  return `https://maps.geo.${encodeURIComponent(region)}.amazonaws.com/v2/styles/${style}/descriptor`
    + `?key=${encodeURIComponent(key)}&color-scheme=${scheme}`;
}

/** OSM raster style painted like the theme's draft. `tiles: false` gives the background only (no network). */
export function osmStyle(theme: ThemeId, tiles = true): RasterStyle {
  const look = THEMES[theme].map.osm;
  const style: RasterStyle = {
    version: 8,
    sources: {},
    layers: [{ id: 'sba-bg', type: 'background', paint: { 'background-color': look.background } }],
  };
  if (tiles) {
    style.sources.osm = { type: 'raster', tiles: [OSM_TILES], tileSize: 256, maxzoom: 19, attribution: OSM_ATTRIBUTION };
    style.layers.push({ id: 'sba-osm', type: 'raster', source: 'osm', paint: { ...look.paint, 'raster-fade-duration': 0 } });
  }
  return style;
}

/** What the map should load for a theme: Amazon when keyed (unless forced off), else OSM, or 'none' for no tiles. */
export function mapStyleFor(theme: ThemeId, opts: { env?: LocationEnv; tiles?: boolean; preferOsm?: boolean } = {}): MapStyleChoice {
  const background = THEMES[theme].map.osm.background;
  if (opts.tiles === false) return { kind: 'none', style: osmStyle(theme, false), attribution: '', background };
  const url = opts.preferOsm ? null : amazonStyleUrl(theme, opts.env ?? readEnv());
  if (url) return { kind: 'amazon', url, attribution: '', background }; // the descriptor's sources carry their own attribution
  return { kind: 'osm', style: osmStyle(theme, true), attribution: OSM_ATTRIBUTION, background };
}
