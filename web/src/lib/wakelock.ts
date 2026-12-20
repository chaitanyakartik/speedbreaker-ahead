// Screen wake lock (STACK-LOCAL §3.1): request on Start, re-acquire on visibilitychange, report to the status store.
import { setStatus } from './status';

type Sentinel = { released: boolean; release(): Promise<void>; addEventListener(t: 'release', f: () => void): void };
type WakeLockApi = { request(type: 'screen'): Promise<Sentinel> };

let sentinel: Sentinel | null = null;
let wanted = false;
let listening = false;
export let wakeLockError: string | null = null;

export const NO_WAKELOCK_FIX = 'Set Auto-Lock to Never for this drive (Settings → Display & Brightness → Auto-Lock).';

export function wakeLockSupported(): boolean {
  return typeof navigator !== 'undefined' && 'wakeLock' in navigator;
}

/** Call synchronously inside the Start click handler; the request starts before any await. */
export function requestWakeLock(): Promise<'held' | 'lost' | 'unsupported'> {
  wanted = true;
  if (!listening && typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', () => {
      if (wanted && document.visibilityState === 'visible' && (!sentinel || sentinel.released)) void acquire();
    });
    listening = true;
  }
  return acquire();
}

function acquire(): Promise<'held' | 'lost' | 'unsupported'> {
  if (!wakeLockSupported()) {
    setStatus({ wakeLock: 'unsupported' });
    return Promise.resolve('unsupported');
  }
  let p: Promise<Sentinel>;
  try {
    p = (navigator as unknown as { wakeLock: WakeLockApi }).wakeLock.request('screen');
  } catch (e) {
    wakeLockError = String(e);
    setStatus({ wakeLock: 'lost' });
    return Promise.resolve('lost');
  }
  return p.then(
    (s) => {
      sentinel = s;
      wakeLockError = null;
      s.addEventListener('release', () => { if (wanted) setStatus({ wakeLock: 'lost' }); });
      setStatus({ wakeLock: 'held' });
      return 'held' as const;
    },
    (e) => {
      wakeLockError = String(e);
      setStatus({ wakeLock: 'lost' });
      return 'lost' as const;
    },
  );
}

export async function releaseWakeLock() {
  wanted = false;
  const s = sentinel;
  sentinel = null;
  setStatus({ wakeLock: null });
  if (s && !s.released) { try { await s.release(); } catch { /* already gone */ } }
}
