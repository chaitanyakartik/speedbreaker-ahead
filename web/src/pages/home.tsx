// Home (/): this phone's name + the look, the three stages, and past drives from the server (GET /v1/drives,
// docs/CONTRACTS.md §14) filtered by phone and by stage, so the owner's drives and a teammate's are easy to tell apart.
import { useEffect, useState } from 'preact/hooks';
import { useTheme } from '../theme/theme';
import { HazardIcon, UiIcon } from '../components/icons';
import { StageTag } from '../components/StageTag';
import { ThemePicker } from '../components/ThemePicker';
import { AuthRequiredError, deviceLabel, listDrives, type DeviceItem, type DriveList, type DriveListItem } from '../lib/drivesapi';
import { getDeviceName, shortDeviceId } from '../lib/device';
import { deviceId, type Stage } from '../lib/recorder';
import { subscribeUploads } from '../lib/uploader';
import { PageHead, statusWord } from './ui';

const SAFETY_KEY = 'sba.safety.v1';
const STAGES: { stage: Stage; href: string; title: string; note: string }[] = [
  { stage: 'survey', href: '/record', title: 'Survey', note: 'Label a drive: a passenger taps breakers and potholes' },
  { stage: 'map', href: '/live', title: 'Live map', note: 'The detector on a map, marking bumps as you drive' },
  { stage: 'warn', href: '/drive', title: 'Warn', note: 'Drive with spoken warnings before each mapped breaker' },
];

function StageIcon({ stage }: { stage: Stage }) {
  const t = useTheme();
  if (stage === 'survey') return <HazardIcon kind="breaker" variant="hollow" size={40} theme={t} />;
  if (stage === 'map') return <HazardIcon kind="breaker" variant="filled" size={40} theme={t} />;
  return <UiIcon name="speak" size={36} theme={t} />;
}

function fmtWhen(ms: number | null): string {
  if (ms == null) return 'Unknown time';
  const d = new Date(ms), now = new Date();
  const time = d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
  const sameDay = d.toDateString() === now.toDateString();
  const y = new Date(now); y.setDate(now.getDate() - 1);
  if (sameDay) return `Today ${time}`;
  if (d.toDateString() === y.toDateString()) return `Yesterday ${time}`;
  return `${d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })} ${time}`;
}

function DriveRow({ d, me }: { d: DriveListItem; me: string }) {
  const t = useTheme();
  const det = d.n_detections;
  const nDet = det ? det.breaker + det.bump_unknown + det.bump + det.rough_stretch + det.rumble : null;
  return (
    <li>
      <a class="app-drive" href={`/drives/${encodeURIComponent(d.drive_id)}`} data-testid="past-drive" data-stage={d.stage} data-device={d.device_id} data-drive={d.drive_id}>
        <span class="app-drive__top"><StageTag stage={d.stage} /><span class="app-drive__when">{fmtWhen(d.started_at)}</span></span>
        <span class="app-pill" data-s={d.status} data-testid="past-drive-status">{statusWord(d.status)}</span>
        <span class="app-drive__meta">
          <span><b>{d.minutes != null ? (d.minutes < 10 ? d.minutes.toFixed(1) : d.minutes.toFixed(0)) : '—'}</b> min</span>
          <span><b>{d.km != null ? d.km.toFixed(1) : '—'}</b> km</span>
          {(d.n_labels.breaker > 0 || d.stage === 'survey') && <span class="app-count" title="Speed breakers tapped"><HazardIcon kind="breaker" variant="hollow" size={18} theme={t} /><b>{d.n_labels.breaker}</b></span>}
          {(d.n_labels.pothole > 0 || d.stage === 'survey') && <span class="app-count" title="Potholes tapped"><HazardIcon kind="pothole" variant="hollow" size={18} theme={t} /><b>{d.n_labels.pothole}</b></span>}
          <span title="Live detector events"><b>{d.n_live_events}</b> live</span>
          <span title="Offline detections"><b>{nDet ?? '—'}</b> detected</span>
        </span>
        <span class="app-drive__phone">
          {d.device_name || `Phone ${shortDeviceId(d.device_id)}`}{d.device_id === me && ' · this phone'}{d.simulated && ' · SIMULATED'}
        </span>
      </a>
    </li>
  );
}

export function Home() {
  const me = deviceId();
  const name = getDeviceName();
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
      setData(r);
      if (r.devices.length) setDevices(r.devices); // the server lists every phone even when filtered; keep the last full list
    }, (e) => { if (live && !(e instanceof AuthRequiredError)) setErr((e as Error).message); });
    return () => { live = false; };
  }, [phone, stage, reload]);

  // An upload finishing (auto-upload after Stop) refreshes the list; poll while something is still on its way.
  useEffect(() => subscribeUploads(() => setReload((n) => n + 1)), []);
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
          <span data-testid="home-phone">This phone: <b>{name || `phone ${shortDeviceId(me)}`}</b></span>
          {!name && <a href="/settings">Name it</a>}
          <span class="app-head__right">
          <button type="button" class="app-iconbtn with-text" aria-expanded={look} onClick={() => setLook(!look)} data-testid="home-look">Look</button>
          <a class="app-iconbtn with-text" href="/settings" data-testid="home-settings">Settings</a>
          </span>
        </>} />
      {look && <div class="app-drawer"><ThemePicker /></div>}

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

      {err && <p class="app-err" data-testid="past-error">Could not load drives: {err}. <button type="button" class="app-btn" onClick={() => setReload((n) => n + 1)}>Retry</button></p>}
      {!data && !err && <p class="app-note">Loading drives…</p>}
      {data && data.drives.length === 0 && <div class="app-empty" data-testid="past-empty">No drives{phone || stage ? ' match these filters' : ' yet'}.</div>}
      {data && data.drives.length > 0 && (
        <ul class="app-drives" data-testid="past-drives">{data.drives.map((d) => <DriveRow key={d.drive_id} d={d} me={me} />)}</ul>
      )}
      <p class="app-note">Drives still on this phone (export, retry an upload): <a href="/drives">On this phone</a>.</p>
    </main>
  );
}
