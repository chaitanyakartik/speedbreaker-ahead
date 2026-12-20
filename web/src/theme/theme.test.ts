import { afterEach, describe, expect, it } from 'vitest';
import { THEMES, THEME_IDS, DEFAULT_THEME, isThemeId } from './themes';
import { _setThemeEnv, getTheme, setTheme, readStoredTheme, onThemeChange, THEME_STORAGE_KEY, applyTheme } from './theme';

function mem() {
  const m = new Map<string, string>();
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => { m.set(k, v); }, m };
}
function fakeDoc() {
  const props: Record<string, string> = {};
  const documentElement = { dataset: {} as Record<string, string>, style: { setProperty: (k: string, v: string) => { props[k] = v; }, colorScheme: '' } };
  return { doc: { documentElement, querySelector: () => null } as unknown as Document, props, documentElement };
}

afterEach(() => _setThemeEnv(null));

describe('themes', () => {
  it('has exactly the three draft themes', () => {
    expect([...THEME_IDS]).toEqual(['cockpit', 'vivid', 'sign']);
    expect(isThemeId('vivid')).toBe(true);
    expect(isThemeId('nope')).toBe(false);
  });
  it('every theme defines the same meaning tokens', () => {
    const need = ['--sba-bg', '--sba-surface', '--sba-text', '--sba-text-2', '--sba-breaker', '--sba-pothole', '--sba-bump', '--sba-rough',
      '--sba-good', '--sba-bad', '--sba-you', '--sba-rec', '--sba-crash', '--sba-r-md', '--sba-shadow'];
    for (const id of THEME_IDS) for (const k of need) expect(THEMES[id].vars[k], `${id} ${k}`).toBeTruthy();
  });
  it('map colours are plain hex (MapLibre paint)', () => {
    for (const id of THEME_IDS) for (const v of Object.values(THEMES[id].map.colours)) expect(v).toMatch(/^#[0-9a-fA-F]{6}$/);
  });
  it('picks the map styles the owner asked for', () => {
    expect(THEMES.cockpit.map.location).toEqual({ style: 'Monochrome', scheme: 'Dark' });
    expect(THEMES.vivid.map.location).toEqual({ style: 'Standard', scheme: 'Dark' });
    expect(THEMES.sign.map.location).toEqual({ style: 'Standard', scheme: 'Light' });
  });
});

describe('theme persistence', () => {
  it('defaults when nothing or garbage is stored', () => {
    const s = mem();
    expect(readStoredTheme(s)).toBe(DEFAULT_THEME);
    s.setItem(THEME_STORAGE_KEY, 'neon');
    expect(readStoredTheme(s)).toBe(DEFAULT_THEME);
    expect(readStoredTheme(null)).toBe(DEFAULT_THEME);
  });
  it('setTheme persists, applies data-theme + vars, notifies', () => {
    const s = mem();
    const d = fakeDoc();
    _setThemeEnv({ storage: s, doc: d.doc });
    const seen: string[] = [];
    const off = onThemeChange((id) => seen.push(id));
    setTheme('sign');
    expect(s.m.get(THEME_STORAGE_KEY)).toBe('sign');
    expect(getTheme()).toBe('sign');
    expect(d.documentElement.dataset.theme).toBe('sign');
    expect(d.props['--sba-kerb']).toBe('#FFC700');
    expect(d.props['--sba-font-ui']).toContain('Overpass');
    expect(seen).toEqual(['sign']);
    off();
    // a fresh load reads it back
    _setThemeEnv({ storage: s, doc: null });
    expect(getTheme()).toBe('sign');
  });
  it('ignores unknown ids and survives a throwing storage', () => {
    const bad = { getItem: () => { throw new Error('denied'); }, setItem: () => { throw new Error('denied'); } };
    _setThemeEnv({ storage: bad, doc: null });
    expect(getTheme()).toBe(DEFAULT_THEME);
    setTheme('vivid');
    expect(getTheme()).toBe('vivid');
    setTheme('neon' as never);
    expect(getTheme()).toBe('vivid');
    expect(() => applyTheme('vivid', null)).not.toThrow();
  });
});
