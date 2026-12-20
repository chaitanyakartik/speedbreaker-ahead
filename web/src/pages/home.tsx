// Home (/): this phone's name + the look, the three stages, and past drives from the server (GET /v1/drives,
// docs/CONTRACTS.md §14) filtered by phone and by stage, so the owner's drives and a teammate's are easy to tell apart.
import { useEffect, useRef, useState } from 'preact/hooks';
import { useTheme } from '../theme/theme';
import { HazardIcon, UiIcon } from '../components/icons';
import { StageTag } from '../components/StageTag';
import { ThemePicker } from '../components/ThemePicker';
import { AuthRequiredError, deviceLabel, listDrives, type DeviceItem, type DriveList, type DriveListItem } from '../lib/drivesapi';
import { getDeviceName, setDeviceName, shortDeviceId, DEVICE_NAME_MAX } from '../lib/device';
import { deviceId, type Stage } from '../lib/recorder';
import { subscribeUploads } from '../lib/uploader';
import { PageHead, statusWord } from './ui';
import { NavigateCard } from './navigate';
import { MetricsCard } from './metrics';

const SAFETY_KEY = 'sba.safety.v1';
const CACHE_KEY = 'sba.drives.cache.v1';
const PAGE = 12;
const STAGES: { stage: Stage; href: string; title: string; note: string }[] = [
  { stage: 'survey', href: '/record', title: 'Survey', note: 'Label a drive: a passenger taps breakers and potholes' },
  { stage: 'map', href: '/live', title: 'Live map', note: 'The detector on a map, marking bumps as you drive' },
  { stage: 'warn', href: '/drive', title: 'Warn', note: 'Drive with spoken warnings before each mapped breaker' },
];

/** Survey = a tap on a label pad (a passenger's finger on a button). Drawn in currentColor, like the theme icons. */
function TapGlyph({ size }: { size: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" aria-hidden="true">
      <rect x="5" y="5" width="30" height="21" rx="5" fill="none" stroke="currentColor" stroke-width="3.6" />
      <path d="M11 19c2-5 4-7 6-7s3.4 2 5 7" fill="none" stroke="currentColor" stroke-width="3.2" stroke-linecap="round" />
      <path d="M24 37l-4.4-9.2a2.3 2.3 0 0 1 4.1-2l1.6 3V18.6a2.3 2.3 0 0 1 4.6 0v6.6l3.3.9a3 3 0 0 1 2.2 3.4L34.6 37" fill="currentColor" />
    </svg>
  );
}

function StageIcon({ stage }: { stage: Stage }) {
  const t = useTheme();
  if (stage === 'survey') return <TapGlyph size={40} />;
  if (stage === 'map') return <UiIcon name="pin" size={38} theme={t} />;
  return <UiIcon name="speak" size={36} theme={t} />;
}

/** A stable colour per phone (hue from the id), so a teammate's drives are recognisable at a glance. */
export function phoneHue(id: string): number {
  let h = 0;
  for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0;
  return h % 360;
}

function PhoneDot({ id, mine }: { id: string; mine: boolean }) {
  return <i class={`app-dot${mine ? ' is-me' : ''}`} style={mine ? undefined : { '--h': String(phoneHue(id)) }} aria-hidden="true" />;
}

function dayKey(ms: number | null): string {
  if (ms == null) return 'Unknown day';
  const d = new Date(ms), now = new Date();
  const y = new Date(now); y.setDate(now.getDate() - 1);
  if (d.toDateString() === now.toDateString()) return 'Today';
  if (d.toDateString() === y.toDateString()) return 'Yesterday';
  return d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' });
}

function friendlyErr(e: unknown): string {
  const m = (e as Error)?.message || String(e);
  if (e instanceof TypeError || /failed to fetch|networkerror|load failed|timed? ?out|abort/i.test(m)) {
    return 'Offline or the server is unreachable. Drives on this phone are safe.';
  }
  return `Could not load drives (${m}).`;
}

function readCache(): DriveList | null {
  try { const v = localStorage.getItem(CACHE_KEY); return v ? JSON.parse(v) as DriveList : null; } catch { return null; }
}

function fmtWhen(ms: number | null): string {
  if (ms == null) return 'Unknown time';
  return new Date(ms).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
}

function DriveRow({ d, me }: { d: DriveListItem; me: string }) {
  const t = useTheme();
  const det = d.n_detections;
  const nDet = det ? det.breaker + det.bump_unknown + det.bump + det.rough_stretch + det.rumble : null;
  const mine = d.device_id === me;
  const sign = t === 'sign'; // the sign pictos are unreadable at 18 px: words instead
  return (
    <li>
      <a class="app-drive" data-mine={mine ? '1' : undefined} href={`/drives/${encodeURIComponent(d.drive_id)}`} data-testid="past-drive" data-stage={d.stage} data-device={d.device_id} data-drive={d.drive_id}>
        <span class="app-drive__top"><StageTag stage={d.stage} /><span class="app-drive__when">{fmtWhen(d.started_at)}</span></span>
        <span class="app-pill" data-s={d.status} data-testid="past-drive-status">{statusWord(d.status)}</span>
        <span class="app-drive__meta">
          <span><b>{d.minutes != null ? (d.minutes < 10 ? d.minutes.toFixed(1) : d.minutes.toFixed(0)) : '—'}</b> min</span>
          <span><b>{d.km != null ? d.km.toFixed(1) : '—'}</b> km</span>
          {(d.n_labels.breaker > 0 || d.stage === 'survey') && <span class="app-count" title="Speed breakers tapped">{!sign && <HazardIcon kind="breaker" variant="hollow" size={18} theme={t} />}<b>{d.n_labels.breaker}</b>{sign && ' breakers'}</span>}
          {(d.n_labels.pothole > 0 || d.stage === 'survey') && <span class="app-count" title="Potholes tapped">{!sign && <HazardIcon kind="pothole" variant="hollow" size={18} theme={t} />}<b>{d.n_labels.pothole}</b>{sign && ' potholes'}</span>}
          <span title="Live detector events"><b>{d.n_live_events}</b> live</span>
          <span title="Offline detections"><b>{nDet ?? '—'}</b> detected</span>
        </span>
        <span class="app-drive__phone">
          <PhoneDot id={d.device_id} mine={mine} />
          {mine ? <b>This phone</b> : (d.device_name || `Phone ${shortDeviceId(d.device_id)}`)}
          {mine && d.device_name && <span>· {d.device_name}</span>}{d.simulated && <span>· SIMULATED</span>}
        </span>
      </a>
    </li>
  );
}

export function Home() {
  const me = deviceId();
  const [name, setName] = useState(getDeviceName);
  const [draftName, setDraftName] = useState('');
  const [more, setMore] = useState(false);
  const [stale, setStale] = useState(false);
  const [look, setLook] = useState(false);
  const [phone, setPhone] = useState<string | null>(null);
  const [stage, setStage] = useState<Stage | null>(null);
  const [data, setData] = useState<DriveList | null>(null);
  const [devices, setDevices] = useState<DeviceItem[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  const [safetyOk, setSafetyOk] = useState(() => { try { return localStorage.getItem(SAFETY_KEY) === '1'; } catch { return false; } });

  useEffect(() => {
    let live = true;
    setErr(null);
    listDrives({ device_id: phone, stage, limit: 100 }).then((r) => {
      if (!live) return;
      setData(r); setStale(false);
      if (r.devices.length) setDevices(r.devices); // the server lists every phone even when filtered; keep the last full list
      if (!phone && !stage) { try { localStorage.setItem(CACHE_KEY, JSON.stringify(r)); } catch { /* full / private */ } }
    }, (e) => {
      if (!live || e instanceof AuthRequiredError) return;
      setErr(friendlyErr(e));
      // keep what is on screen; on a cold start show the last list this phone saw, marked as saved
      setData((cur) => {
        if (cur) return cur;
        const c = readCache();
        if (c) { setStale(true); if (c.devices?.length) setDevices(c.devices); }
        return c;
      });
    });
    return () => { live = false; };
  }, [phone, stage, reload]);

  // An upload reaching a new phase (finished, failed) refreshes the list; chunk-by-chunk progress does not (each
  // refresh is a full scan on the server). Polling below covers drives still processing.
  const phases = useRef(new Map<string, string>());
  useEffect(() => subscribeUploads((r, id) => {
    const ph = r ? r.phase : 'gone';
    if (phases.current.get(id) === ph) return;
    phases.current.set(id, ph);
    setReload((n) => n + 1);
  }), []);
  const pending = data?.drives.some((d) => d.status === 'uploading' || d.status === 'uploaded' || d.status === 'processing');
  useEffect(() => {
    if (!pending) return;
    const id = setTimeout(() => setReload((n) => n + 1), 5000);
    return () => clearTimeout(id);
  }, [pending, data]);

  const devs = [...devices].sort((a, b) => (a.device_id === me ? -1 : b.device_id === me ? 1 : b.n_drives - a.n_drives));
  if (!devs.some((d) => d.device_id === me)) devs.unshift({ device_id: me, device_name: name, n_drives: 0 });

  return (
    <main class="app" data-testid="home">
      <PageHead title="Speed-Breaker Ahead"
        sub={<>
          <span data-testid="home-phone"><PhoneDot id={me} mine />This phone: <b>{name || `phone ${shortDeviceId(me)}`}</b></span>
          <span class="app-head__right">
          <button type="button" class="app-iconbtn with-text" aria-expanded={look} onClick={() => setLook(!look)} data-testid="home-look">Look</button>
          <a class="app-iconbtn with-text" href="/settings" data-testid="home-settings">Settings</a>
          </span>
        </>} />
      {look && <div class="app-drawer"><ThemePicker /></div>}

      {!name && (
        <form class="app-card app-namecard" data-testid="name-card" onSubmit={(e) => { e.preventDefault(); const n = setDeviceName(draftName); if (n) setName(n); }}>
          <label class="app-label" for="home-name">Name this phone</label>
          <p class="app-note" style="margin:0 0 10px">So your drives and your teammates' are easy to tell apart. Every new drive carries the name.</p>
          <div class="app-namecard__row">
            <input id="home-name" class="app-input" maxLength={DEVICE_NAME_MAX} placeholder="e.g. Chai's Pixel" value={draftName}
              onInput={(e) => setDraftName((e.target as HTMLInputElement).value)} enterKeyHint="done" data-testid="name-input" />
            <button type="submit" class="app-btn app-btn--primary" disabled={!draftName.trim()}>Save</button>
          </div>
        </form>
      )}

      {!safetyOk && (
        <div class="app-card" role="note">
          <b>Before you drive.</b> Set up before you move: above 10 km/h only the passenger's buttons work. Warnings are advice
          from past passes, not a safety limit; obey road signs.
          <div style="margin-top:10px"><button type="button" class="app-btn" onClick={() => { try { localStorage.setItem(SAFETY_KEY, '1'); } catch { /* private */ } setSafetyOk(true); }}>I understand</button></div>
        </div>
      )}

      <nav class="app-stages" aria-label="Stages">
        {STAGES.map((s) => (
          <a class="app-stage" data-stage={s.stage} href={s.href} data-testid={`stage-${s.stage}`}>
            <span class="app-stage__ic"><StageIcon stage={s.stage} /></span>
            <span class="app-stage__txt"><b>{s.title}</b><span>{s.note}</span></span>
            <span class="app-stage__go" aria-hidden="true" />
          </a>
        ))}
      </nav>
      <a class="app-stage app-roadlink" data-stage="road" href="/roadmap" data-testid="stage-road">
        <span class="app-stage__ic"><HazardIcon kind="breaker" size={40} /></span>
        <span class="app-stage__txt"><b>Road map</b><span>Every mapped speed breaker, as users see it</span></span>
        <span class="app-stage__go" aria-hidden="true" />
      </a>
      <NavigateCard />
      <MetricsCard />

      <h2 class="app-h2">Past drives</h2>
      <div class="app-filterlabel">Phone</div>
      <div class="app-chips" role="group" aria-label="Filter by phone">
        <button type="button" class={`app-chip${phone == null ? ' is-on' : ''}`} onClick={() => setPhone(null)} data-testid="filter-phone-all">All phones</button>
        {devs.map((d) => (
          <button type="button" class={`app-chip${phone === d.device_id ? ' is-on' : ''}`} onClick={() => setPhone(d.device_id)}
            data-testid="filter-phone" data-device={d.device_id}>
            {d.device_id === me && <span class="app-me">this phone</span>}{deviceLabel(d)}<small>{d.n_drives}</small>
          </button>
        ))}
      </div>
      <div class="app-filterlabel">Stage</div>
      <div class="app-chips" role="group" aria-label="Filter by stage">
        <button type="button" class={`app-chip${stage == null ? ' is-on' : ''}`} onClick={() => setStage(null)} data-testid="filter-stage-all">All</button>
        {STAGES.map((s) => (
          <button type="button" class={`app-chip${stage === s.stage ? ' is-on' : ''}`} onClick={() => setStage(s.stage)} data-testid={`filter-stage-${s.stage}`}>{s.title}</button>
        ))}
      </div>

      {err && (
        <div class="app-errbox" data-testid="past-error" role="alert">
          <p class="app-err">{err}</p>
          {stale && <p class="app-note">Showing the last list this phone loaded.</p>}
          <button type="button" class="app-btn app-btn--wide" onClick={() => setReload((n) => n + 1)}>Retry</button>
        </div>
      )}
      {!data && !err && <p class="app-note">Loading drives…</p>}
      {data && data.drives.length === 0 && <div class="app-empty" data-testid="past-empty">No drives{phone || stage ? ' match these filters' : ' yet'}.</div>}
      {data && data.drives.length > 0 && (() => {
        const shown = more ? data.drives : data.drives.slice(0, PAGE);
        const groups: { day: string; rows: DriveListItem[] }[] = [];
        for (const d of shown) {
          const k = dayKey(d.started_at);
          if (!groups.length || groups[groups.length - 1].day !== k) groups.push({ day: k, rows: [] });
          groups[groups.length - 1].rows.push(d);
        }
        return (
          <div data-testid="past-drives" class={stale ? 'is-stale' : undefined}>
            {groups.map((g) => (
              <section class="app-day" key={g.day}>
                <h3 class="app-day__h">{g.day}</h3>
                <ul class="app-drives">{g.rows.map((d) => <DriveRow key={d.drive_id} d={d} me={me} />)}</ul>
              </section>
            ))}
            {!more && data.drives.length > PAGE && (
              <button type="button" class="app-btn app-btn--wide app-more" onClick={() => setMore(true)} data-testid="past-more">
                Show {data.drives.length - PAGE} more
              </button>
            )}
          </div>
        );
      })()}
      <p class="app-note">Drives still on this phone (export, retry an upload): <a href="/drives">On this phone</a>.</p>
    </main>
  );
}
