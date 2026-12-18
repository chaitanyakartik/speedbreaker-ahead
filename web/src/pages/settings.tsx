// Settings page (/settings): this phone's name (written into every new drive as device_name, so the owner's drives and
// a teammate's are easy to tell apart), this phone's id, and log out. Plain on purpose: the integrator adds styling.
import { useState } from 'preact/hooks';
import { navigate } from '../app';
import { useAuth } from '../lib/auth';
import { DEVICE_NAME_MAX, getDeviceName, setDeviceName, shortDeviceId } from '../lib/device';
import { deviceId } from '../lib/recorder';

const INPUT = 'flex:1 1 180px;min-height:48px;font:inherit;padding:10px 12px;border-radius:10px;border:1px solid #444;background:#111;color:var(--fg)';

export function Settings() {
  const { loggedIn, session, logout } = useAuth();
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
    <div class="page" style="max-width:520px">
      <h1>Settings</h1>

      <form class="card" onSubmit={save} data-testid="settings-device">
        <h3 style="margin-top:0">This phone</h3>
        <label class="small dim" for="sba-devname">Phone name (shown on past drives)</label>
        <div class="row" style="margin-top:6px">
          <input id="sba-devname" value={name} maxLength={DEVICE_NAME_MAX} placeholder="e.g. Chai's Pixel" style={INPUT}
            onInput={(e) => { setName((e.target as HTMLInputElement).value); setFlash(null); }} data-testid="settings-devname" />
          <button type="submit" class="primary" disabled={!dirty} data-testid="settings-devname-save">Save</button>
        </div>
        {flash && <p class="small dim" data-testid="settings-flash">{flash}</p>}
        <p class="small dim" style="margin-bottom:0">
          Phone id <span class="mono" title={id} data-testid="settings-devid">{shortDeviceId(id)}</span> (random, made on this phone)
        </p>
      </form>

      {/* THEME: the integrator puts <ThemePicker /> here. */}

      <div class="card" data-testid="settings-account">
        <h3 style="margin-top:0">Account</h3>
        {loggedIn ? (
          <div class="row" style="justify-content:space-between">
            <span>Logged in as <b>{session?.user || 'the team account'}</b></span>
            <button type="button" onClick={logout} data-testid="settings-logout">Log out</button>
          </div>
        ) : (
          <div class="row" style="justify-content:space-between">
            <span class="dim">Not logged in</span>
            <button type="button" class="primary" onClick={() => navigate('/login')} data-testid="settings-login">Log in</button>
          </div>
        )}
      </div>
    </div>
  );
}
