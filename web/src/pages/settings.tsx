// Settings page (/settings): this phone's name (written into every new drive as device_name, so the owner's drives and
// a teammate's are easy to tell apart), this phone's id, the look, the older tool pages, and log out.
import { useState } from 'preact/hooks';
import { navigate } from '../app';
import { useAuth } from '../lib/auth';
import { DEVICE_NAME_MAX, getDeviceName, setDeviceName, shortDeviceId } from '../lib/device';
import { deviceId } from '../lib/recorder';
import { ThemePicker } from '../components/ThemePicker';
import { PageHead } from './ui';

export function Settings() {
  const { loggedIn, session, logout, admin } = useAuth();
  const [saved, setSaved] = useState<string | null>(() => getDeviceName());
  const [name, setName] = useState(saved ?? '');
  const [flash, setFlash] = useState<string | null>(null);
  const [id] = useState(() => deviceId());

  const save = (e: Event) => {
    e.preventDefault();
    const v = setDeviceName(name);
    setSaved(v); setName(v ?? '');
    setFlash(v ? 'Saved. New drives carry this name.' : 'Name cleared.');
  };
  const dirty = (name.trim() || null) !== saved;

  return (
    <main class="app" data-testid="settings">
      <PageHead back="/" title="Settings" />

      <form class="app-card" onSubmit={save} data-testid="settings-device">
        <h3 class="app-h3">This phone</h3>
        <label class="app-label" for="sba-devname">Phone name, shown on past drives</label>
        <div style="display:flex;gap:8px">
          <input id="sba-devname" class="app-input" value={name} maxLength={DEVICE_NAME_MAX} placeholder="e.g. Chai's Pixel"
            onInput={(e) => { setName((e.target as HTMLInputElement).value); setFlash(null); }} data-testid="settings-devname" />
          <button type="submit" class="app-btn app-btn--primary" disabled={!dirty} data-testid="settings-devname-save">Save</button>
        </div>
        {flash && <p class="app-note" data-testid="settings-flash">{flash}</p>}
        <p class="app-note">
          Phone id <span class="mono" title={id} data-testid="settings-devid">{shortDeviceId(id)}</span>, made at random on this phone. Every drive carries it.
        </p>
      </form>

      <div class="app-card">
        <h3 class="app-h3">Look</h3>
        <ThemePicker />
      </div>

      <div class="app-card" data-testid="settings-account">
        <h3 class="app-h3">Account</h3>
        {loggedIn ? (
          <div style="display:flex;justify-content:space-between;align-items:center;gap:10px">
            <span>Logged in as <b>{session?.user || 'the team account'}</b></span>
            <button type="button" class="app-btn" onClick={logout} data-testid="settings-logout">Log out</button>
          </div>
        ) : (
          <div style="display:flex;justify-content:space-between;align-items:center;gap:10px">
            <span class="app-note">Not logged in</span>
            <button type="button" class="app-btn app-btn--primary" onClick={() => navigate('/login')} data-testid="settings-login">Log in</button>
          </div>
        )}
      </div>

      {admin && <div class="app-card">
        <h3 class="app-h3">More</h3>
        <ul class="app-list">
          <li><a href="/drives">Drives on this phone <span>export, finalise, upload</span></a></li>
          <li><a href="/check">Pre-flight check <span>motion, GPS, screen</span></a></li>
          <li><a href="/map">Hazard map <span>the merged pack</span></a></li>
          <li><a href="/demo">Desk demo <span>replay a drive</span></a></li>
          <li><a href="/gallery">Theme gallery <span>every component</span></a></li>
          <li><a href="/debug">Debug <span>raw sensors</span></a></li>
        </ul>
      </div>}
    </main>
  );
}
