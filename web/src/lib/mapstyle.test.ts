import { describe, expect, it } from 'vitest';
import { amazonStyleUrl, mapStyleFor, osmStyle, OSM_TILES } from './mapstyle';
import { THEME_IDS } from '../theme/themes';

const env = { VITE_LOCATION_KEY: 'k3y/with+chars', VITE_LOCATION_REGION: 'ap-south-1' };

describe('mapstyle', () => {
  it('maps each theme to its Amazon Location style + colour scheme', () => {
    expect(amazonStyleUrl('cockpit', env)).toBe('https://maps.geo.ap-south-1.amazonaws.com/v2/styles/Monochrome/descriptor?key=k3y%2Fwith%2Bchars&color-scheme=Dark');
    expect(amazonStyleUrl('vivid', env)).toContain('/v2/styles/Standard/descriptor?');
    expect(amazonStyleUrl('vivid', env)).toContain('color-scheme=Dark');
    expect(amazonStyleUrl('sign', env)).toContain('/v2/styles/Standard/descriptor?');
    expect(amazonStyleUrl('sign', env)).toContain('color-scheme=Light');
  });
  it('needs both key and region', () => {
    expect(amazonStyleUrl('cockpit', {})).toBeNull();
    expect(amazonStyleUrl('cockpit', { VITE_LOCATION_KEY: 'x' })).toBeNull();
    expect(amazonStyleUrl('cockpit', { VITE_LOCATION_KEY: '  ', VITE_LOCATION_REGION: 'ap-south-1' })).toBeNull();
  });
  it('falls back to OSM raster with attribution and a background layer', () => {
    for (const t of THEME_IDS) {
      const c = mapStyleFor(t, { env: {} });
      expect(c.kind).toBe('osm');
      if (c.kind !== 'osm') continue;
      expect(c.style.layers[0].type).toBe('background');
      expect(c.style.sources.osm.tiles).toEqual([OSM_TILES]);
      expect(c.style.sources.osm.attribution).toMatch(/OpenStreetMap/);
      expect(c.attribution).toMatch(/OpenStreetMap/);
    }
  });
  it('uses the drafts\' raster paint (cockpit inverted, sign dimmed)', () => {
    const ck = osmStyle('cockpit').layers[1].paint;
    expect(ck['raster-brightness-min']).toBeGreaterThan(ck['raster-brightness-max'] as number);
    expect(osmStyle('sign').layers[1].paint['raster-brightness-max']).toBe(0.6);
  });
  it('prefers Amazon when keyed, unless forced to OSM or no tiles', () => {
    expect(mapStyleFor('vivid', { env }).kind).toBe('amazon');
    expect(mapStyleFor('vivid', { env, preferOsm: true }).kind).toBe('osm');
    const none = mapStyleFor('vivid', { env, tiles: false });
    expect(none.kind).toBe('none');
    if (none.kind === 'none') {
      expect(Object.keys(none.style.sources)).toHaveLength(0);
      expect(none.style.layers).toHaveLength(1);
    }
  });
});
