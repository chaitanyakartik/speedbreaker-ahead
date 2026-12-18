// Current theme: getTheme()/setTheme(id), persisted in localStorage 'sba.theme', applied as data-theme on <html> plus
// the theme's --sba-* CSS variables. useTheme() re-renders on change. Safe to import in node (no DOM at import time);
// storage and document are injectable for tests.
import { useEffect, useState } from 'preact/hooks';
import { DEFAULT_THEME, THEMES, isThemeId, type ThemeDef, type ThemeId } from './themes';

export const THEME_STORAGE_KEY = 'sba.theme';

interface KV { getItem(k: string): string | null; setItem(k: string, v: string): void }
interface Env { storage: KV | null; doc: Document | null }

function defaultEnv(): Env {
  let storage: KV | null = null;
  try { storage = typeof localStorage !== 'undefined' ? localStorage : null; } catch { storage = null; } // Safari private mode can throw
  return { storage, doc: typeof document !== 'undefined' ? document : null };
}

let env: Env | null = null;
let current: ThemeId | null = null;
const subs = new Set<(id: ThemeId) => void>();

/** Tests only: swap storage/document and forget the cached theme. */
export function _setThemeEnv(e: Partial<Env> | null) {
  env = e ? { ...defaultEnv(), ...e } : null;
  current = null;
}
function E(): Env { return env ?? (env = defaultEnv()); }

/** Stored theme, or the default when nothing (or garbage) is stored. */
export function readStoredTheme(storage: KV | null = E().storage): ThemeId {
  try {
    const v = storage?.getItem(THEME_STORAGE_KEY);
    return isThemeId(v) ? v : DEFAULT_THEME;
  } catch { return DEFAULT_THEME; }
}

export function getTheme(): ThemeId {
  if (current == null) current = readStoredTheme();
  return current;
}
export function getThemeDef(id: ThemeId = getTheme()): ThemeDef { return THEMES[id]; }

/** Write data-theme + CSS vars on <html> (and theme-color meta). No-op without a document. */
export function applyTheme(id: ThemeId = getTheme(), doc: Document | null = E().doc) {
  if (!doc?.documentElement) return;
  const root = doc.documentElement;
  const t = THEMES[id];
  root.dataset.theme = id;
  for (const [k, v] of Object.entries(t.vars)) root.style.setProperty(k, v);
  root.style.setProperty('--sba-font-ui', t.fontUi);
  root.style.setProperty('--sba-font-num', t.fontNum);
  root.style.colorScheme = t.dark ? 'dark' : 'light';
  const meta = doc.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', t.vars['--sba-bg'] ?? '#000');
}

export function setTheme(id: ThemeId) {
  if (!isThemeId(id)) return;
  current = id;
  try { E().storage?.setItem(THEME_STORAGE_KEY, id); } catch { /* storage full / private mode: theme still applies */ }
  applyTheme(id);
  subs.forEach((f) => { try { f(id); } catch (e) { console.error(e); } });
}

export function onThemeChange(f: (id: ThemeId) => void): () => void {
  subs.add(f);
  return () => { subs.delete(f); };
}

/** Call once at boot (main.tsx) so the stored theme is on <html> before the first paint of a page. */
export function initTheme(): ThemeId {
  const id = getTheme();
  applyTheme(id);
  return id;
}

/** Current theme id; re-renders when setTheme() is called anywhere. Applies the theme on first use. */
export function useTheme(): ThemeId {
  const [id, setId] = useState<ThemeId>(getTheme);
  useEffect(() => {
    const doc = E().doc;
    if (doc && doc.documentElement.dataset.theme !== getTheme()) applyTheme();
    setId(getTheme());
    return onThemeChange(setId);
  }, []);
  return id;
}
