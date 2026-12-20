import { useEffect, useState } from 'preact/hooks';
import { Home } from './pages/home';
import { Check } from './pages/check';
import { Record } from './pages/record';
import { Drives } from './pages/drives';
import { Debug } from './pages/debug';
import { Drive } from './pages/drive';
import { MapPage } from './pages/map';
import { Demo } from './pages/demo';
import { Label } from './pages/label';
import { Login } from './pages/login';
import { Settings } from './pages/settings';
import { LivePage } from './pages/live';
import { DriveDetailPage } from './pages/drivedetail';
import { RoadMapPage } from './pages/roadmap';
import { UserHome } from './pages/userhome';
import { NavigatePage } from './pages/navigate';
import { MetricsPage } from './pages/metrics';
import { ThemeGallery } from './components/Gallery';
import { CrashOverlay } from './components/CrashOverlay';
import { DebugPill } from './lib/debugpill';
import { useAuth } from './lib/auth';
import { useRecorder } from './lib/recorder';
import { simulateCrash } from './lib/crashsession';
import { useTheme } from './theme/theme';
import './pages/app.css';

// Tiny history router. Every page is one file; one owner per file (docs/CONTRACTS.md).
const ROUTES: Record<string, () => preact.JSX.Element> = {
  '/': Home,
  '/login': Login,
  '/settings': Settings,
  '/record': Record,     // SURVEY
  '/live': LivePage,     // MAP
  '/drive': Drive,       // WARN
  '/gallery': ThemeGallery,
  '/drives': Drives,     // drives still on this phone (export, finalise, manual upload)
  '/check': Check,
  '/debug': Debug,
  '/map': MapPage,
  '/demo': Demo,
  '/label': Label,
  '/roadmap': RoadMapPage,
  '/navigate': NavigatePage, // pick the best road (docs/CONTRACTS.md §15)
  '/metrics': MetricsPage,   // project numbers + rule vs ML model (docs/CONTRACTS.md §16)
};
/** The "user" login (docs/CONTRACTS.md §14) sees only these; any other page (survey, past drives, tools) goes Home. */
export const USER_PATHS = new Set(['/', '/login', '/live', '/drive', '/demo', '/roadmap', '/navigate', '/metrics', '/settings']);
export function userMayOpen(path: string): boolean { return USER_PATHS.has(path) && driveIdFromPath(path) == null; }
/** Older tool pages keep the plain look and the debug pill; the themed stage pages own the whole screen. */
const PILL_PAGES = new Set(['/check', '/debug', '/drives', '/label', '/demo', '/map']);

export function navigate(path: string, replace = false) {
  if (replace) history.replaceState(null, '', path); else history.pushState(null, '', path);
  window.dispatchEvent(new PopStateEvent('popstate'));
}

/** `/drives/<id>` -> the id, else null. */
export function driveIdFromPath(p: string): string | null {
  const m = /^\/drives\/([^/]+)\/?$/.exec(p);
  return m ? decodeURIComponent(m[1]) : null;
}

/** Same-origin <a href> clicks become history pushes, so a link never reloads the page (a reload ends a recording). */
function onLinkClick(e: MouseEvent) {
  if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  const a = (e.target as Element | null)?.closest?.('a[href]') as HTMLAnchorElement | null;
  if (!a || a.target || a.hasAttribute('download')) return;
  const url = new URL(a.href, location.href);
  if (url.origin !== location.origin || url.protocol === 'blob:') return;
  e.preventDefault();
  if (url.pathname + url.search !== location.pathname + location.search) navigate(url.pathname + url.search);
}

declare global { interface Window { sbaSimulateCrash?: typeof simulateCrash } }

export function App() {
  useTheme(); // the stored theme on <html>; re-render on change
  const [path, setPath] = useState(location.pathname);
  const { loggedIn, admin } = useAuth();
  const rec = useRecorder();
  useEffect(() => {
    const on = () => { setPath(location.pathname); window.scrollTo(0, 0); };
    window.addEventListener('popstate', on);
    document.addEventListener('click', onLinkClick);
    window.sbaSimulateCrash = simulateCrash; // test + demo hook: shows the crash countdown without a real crash
    return () => { window.removeEventListener('popstate', on); document.removeEventListener('click', onLinkClick); };
  }, []);

  // Login gate: every page but /login. A drive that is recording is never interrupted by a logout (an upload 401
  // logs out): the page stays until the drive is stopped, then the gate applies.
  const gated = !loggedIn && path !== '/login' && !rec.active && !rec.stopping;
  useEffect(() => {
    if (gated) navigate(`/login?next=${encodeURIComponent(location.pathname + location.search)}`, true);
  }, [gated]);

  // Role gate: a "user" who opens an admin page (typed URL, old bookmark) is sent Home, and the admin page never
  // mounts (so it never fetches). A recording drive is never interrupted (the user's own /live keeps it).
  const recording = rec.active || rec.stopping;
  const blocked = loggedIn && !admin && !userMayOpen(path) && !(recording && (path === '/live' || path === '/drive'));
  useEffect(() => { if (blocked) navigate('/', true); }, [blocked]);

  const id = driveIdFromPath(path);
  const Page = gated ? Login
    : !admin && loggedIn && (blocked || path === '/') ? UserHome
    : id ? DriveDetailPage : ROUTES[path] ?? Home;
  return (
    <>
      <Page />
      <CrashOverlay />
      {PILL_PAGES.has(path) && admin && <DebugPill />}
    </>
  );
}
