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
import { DebugPill } from './lib/debugpill';

// Tiny history router. Every page is one file; one owner per file (docs/CONTRACTS.md).
const ROUTES: Record<string, () => preact.JSX.Element> = {
  '/': Home,
  '/check': Check,
  '/record': Record,
  '/drives': Drives,
  '/debug': Debug,
  '/drive': Drive,
  '/map': MapPage,
  '/demo': Demo,
  '/label': Label,
};

export function navigate(path: string) {
  history.pushState(null, '', path);
  window.dispatchEvent(new PopStateEvent('popstate'));
}

export function App() {
  const [path, setPath] = useState(location.pathname);
  useEffect(() => {
    const on = () => setPath(location.pathname);
    window.addEventListener('popstate', on);
    return () => window.removeEventListener('popstate', on);
  }, []);
  const Page = ROUTES[path] ?? Home;
  return (
    <>
      <Page />
      {path !== '/drive' && <DebugPill />}
    </>
  );
}
