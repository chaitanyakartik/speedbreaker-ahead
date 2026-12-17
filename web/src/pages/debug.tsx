// /debug (STACK-LOCAL §3.1): everything in the status store, the browser, permissions, storage, and the last 10 s
// of raw devicemotion values exactly as received.
import { useEffect, useState } from 'preact/hooks';
import { useStatus } from '../lib/status';
import { motionNeedsPermission, motionSupported, ring, useMotion } from '../lib/sensors';
import { gpsState, useGps } from '../lib/gps';
import { wakeLockError, wakeLockSupported } from '../lib/wakelock';
import { platformFromUA, useRecorder } from '../lib/recorder';
import { fmtBytes } from './drives';
import { navigate } from '../app';

const fmt = (v: unknown): string => (v == null ? '—' : typeof v === 'number' ? String(Math.round(v * 1000) / 1000) : typeof v === 'object' ? JSON.stringify(v) : String(v));
const n3 = (v: number | null) => (v == null ? '   null' : v.toFixed(3).padStart(8));

export function Debug() {
  const st = useStatus();
  const motion = useMotion();
  const gps = useGps();
  const rec = useRecorder();
  const [perms, setPerms] = useState<Record<string, string>>({});
  const [storage, setStorage] = useState<{ usage?: number; quota?: number; persisted?: boolean | null } | null>(null);
  const [persistMsg, setPersistMsg] = useState<string | null>(null);
  const [frozen, setFrozen] = useState(false);
  const [, tick] = useState(0);

  useEffect(() => {
    const id = setInterval(() => { if (!frozen) tick((n) => n + 1); }, 500);
    return () => clearInterval(id);
  }, [frozen]);

  const refresh = async () => {
    const out: Record<string, string> = {};
    for (const name of ['geolocation', 'accelerometer', 'gyroscope', 'screen-wake-lock']) {
      try {
        const r = await navigator.permissions.query({ name } as unknown as PermissionDescriptor);
        out[name] = r.state;
      } catch { out[name] = 'not queryable'; }
    }
    setPerms(out);
    try {
      const e = await navigator.storage?.estimate?.();
      let persisted: boolean | null = null;
      try { persisted = (await navigator.storage?.persisted?.()) ?? null; } catch { /* */ }
      setStorage({ usage: e?.usage, quota: e?.quota, persisted });
    } catch { setStorage({}); }
  };
  useEffect(() => { void refresh(); }, []);

  const persist = async () => {
    try {
      const ok = await navigator.storage?.persist?.();
      setPersistMsg(ok ? 'Persistent storage granted' : 'Not granted (the browser decides)');
    } catch (e) { setPersistMsg(String(e)); }
    void refresh();
  };

  const now = ring.length ? ring[ring.length - 1].t : 0;
  const rows = [];
  for (let i = ring.length - 1; i >= 0 && ring[i].t >= now - 10_000; i--) {
    const s = ring[i];
    rows.push(`${s.t.toFixed(1).padStart(10)} ${n3(s.ax)} ${n3(s.ay)} ${n3(s.az)} ${n3(s.lax)} ${n3(s.lay)} ${n3(s.laz)} ${n3(s.gx)} ${n3(s.gy)} ${n3(s.gz)}  ${s.interval ?? 'null'}`);
  }

  const kv: [string, unknown][] = [
    ...Object.entries(st),
    ['motion.supported', motionSupported()],
    ['motion.needsPermission', motionNeedsPermission()],
    ['motion.permission', motion.permission],
    ['motion.listening', motion.listening],
    ['motion.events', motion.count],
    ['motion.clock', motion.clock],
    ['motion.lastError', motion.lastError],
    ['gps.watching', gps.watching],
    ['gps.fixes', gps.fixes],
    ['gps.error', gps.error],
    ['gps.speedSource', gpsState.speedSource],
    ['gps.last', gps.last],
    ['wakeLock.supported', wakeLockSupported()],
    ['wakeLock.error', wakeLockError],
    ['recorder.active', rec.active],
    ['recorder.drive_id', rec.drive?.drive_id],
    ['recorder.samples', rec.samples],
    ['recorder.savedChunks', rec.savedChunks],
    ['recorder.bytes', rec.bytes],
    ['recorder.lastError', rec.lastError],
    ['recorder.clientLog (last 5)', rec.drive?.client_log.slice(-5)],
    ['secureContext', window.isSecureContext],
    ['origin', location.origin],
    ['platform', platformFromUA(navigator.userAgent)],
    ['userAgent', navigator.userAgent],
    ['visibility', document.visibilityState],
  ];

  return (
    <div class="page record">
      <div class="row" style="justify-content:space-between">
        <h2>Debug</h2>
        <span class="row"><a href="/check">Pre-flight</a><a href="/record">Record</a><a href="/">Home</a></span>
      </div>
      {rec.active && (
        <button type="button" class="primary bigbtn" style="width:100%" onClick={() => navigate('/record')} data-testid="back-to-record">
          Recording: back to Record
        </button>
      )}
      <div class="card">
        <dl class="kv">
          {kv.map(([k, v]) => (<><dt>{k}</dt><dd class="mono">{fmt(v)}</dd></>))}
        </dl>
      </div>
      <div class="card">
        <h3 style="margin-top:0">Permissions</h3>
        <dl class="kv">{Object.entries(perms).map(([k, v]) => (<><dt>{k}</dt><dd class="mono">{v}</dd></>))}</dl>
        <h3>Storage (IndexedDB and caches for this origin)</h3>
        <dl class="kv">
          <dt>usage</dt><dd class="mono">{storage?.usage != null ? fmtBytes(storage.usage) : '—'}</dd>
          <dt>quota</dt><dd class="mono">{storage?.quota != null ? fmtBytes(storage.quota) : '—'}</dd>
          <dt>persisted</dt><dd class="mono">{fmt(storage?.persisted)}</dd>
        </dl>
        <div class="row" style="margin-top:8px">
          <button type="button" onClick={() => void refresh()}>Refresh</button>
          <button type="button" onClick={() => void persist()}>Ask for persistent storage</button>
        </div>
        {persistMsg && <p class="small">{persistMsg}</p>}
      </div>
      <div class="card">
        <div class="row" style="justify-content:space-between">
          <h3 style="margin:0">Raw devicemotion, last 10 s ({rows.length})</h3>
          <button type="button" onClick={() => setFrozen(!frozen)}>{frozen ? 'Resume' : 'Freeze'}</button>
        </div>
        <p class="dim small">t_mono_ms · ax ay az (incl. gravity) · lax lay laz · gx gy gz (beta gamma alpha, °/s) · interval as reported</p>
        <div class="rawlist mono">{rows.length ? rows.join('\n') : 'No devicemotion events yet. On iPhone, tap Run checks on Pre-flight first.'}</div>
      </div>
    </div>
  );
}
