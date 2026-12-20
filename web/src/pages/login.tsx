// Login page (/login): the admin or the user login (docs/CONTRACTS.md §14). The username and password are checked by
// the server only; nothing about them is in this bundle. On success: home. On 401: an error line.
// Every other page redirects here while logged out (app.tsx gate) with ?next=<the page>.
import { useState } from 'preact/hooks';
import { navigate } from '../app';
import { login, useAuth } from '../lib/auth';
import { HazardIcon } from '../components/icons';
import { useTheme } from '../theme/theme';


/** The public demo login (README "Try it"): the "user" role, no admin pages, no past drives. */
export const GUEST_USER = 'user123';
export const GUEST_PASS = 'user123';

/** Where to go after login: the ?next= page when it is a same-site path, else home. */
function nextPath(): string {
  const n = new URLSearchParams(location.search).get('next');
  return n && n.startsWith('/') && !n.startsWith('//') && !n.startsWith('/login') ? n : '/';
}

export function Login() {
  const { loggedIn, session, logout } = useAuth();
  const t = useTheme();
  const [user, setUser] = useState('');
  const [pass, setPass] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  // Judges and visitors: one tap into the polished user view (its login is public in the README).
  const guest = async () => {
    if (busy) return;
    setBusy(true); setErr(null);
    const r = await login(GUEST_USER, GUEST_PASS);
    setBusy(false);
    if (r.ok) navigate(nextPath(), true); else setErr(r.error);
  };

  const submit = async (e: Event) => {
    e.preventDefault();
    if (busy || !user.trim() || !pass) return;
    setBusy(true); setErr(null);
    const r = await login(user.trim(), pass);
    setBusy(false);
    if (r.ok) { setPass(''); navigate(nextPath(), true); } else setErr(r.error);
  };

  return (
    <main class="app" style="max-width:440px" data-testid="login">
      <header class="app-head" style="margin-top:8dvh">
        <div class="app-loginmark" aria-hidden="true"><HazardIcon kind="breaker" variant="filled" size={56} theme={t} /></div>
        <h1 class="app-h1">Speed-Breaker Ahead</h1>
        <p class="app-sub">Mapped speed breakers, warned before you reach them. Log in to start.</p>
      </header>
      {loggedIn && (
        <div class="app-card" data-testid="login-already">
          <p style="margin-top:0">Logged in as <b>{session?.user || 'the team account'}</b>.</p>
          <div class="app-links">
            <button type="button" class="app-btn app-btn--primary" onClick={() => navigate(nextPath(), true)}>Continue</button>
            <button type="button" class="app-btn" onClick={logout} data-testid="login-logout">Log out</button>
          </div>
        </div>
      )}
      {!loggedIn && (
        <form class="app-card" onSubmit={submit} data-testid="login-form">
          <label class="app-label" for="sba-user">Username</label>
          <input id="sba-user" class="app-input" name="username" autocomplete="username" autocapitalize="none" spellcheck={false} enterKeyHint="next" value={user}
            onInput={(e) => setUser((e.target as HTMLInputElement).value)} data-testid="login-user" />
          <div style="height:14px" />
          <label class="app-label" for="sba-pass">Password</label>
          <input id="sba-pass" class="app-input" name="password" type="password" autocomplete="current-password" enterKeyHint="go" value={pass}
            onInput={(e) => setPass((e.target as HTMLInputElement).value)} data-testid="login-pass" />
          {err && <p class="app-err" role="alert" data-testid="login-error">{err}</p>}
          <button type="submit" class="app-btn app-btn--primary app-btn--wide" style="margin-top:18px" disabled={busy || !user.trim() || !pass}
            data-testid="login-submit">{busy ? 'Logging in…' : 'Log in'}</button>
        </form>
      )}
      {!loggedIn && (
        <div class="app-card" data-testid="login-guest-card">
          <p style="margin-top:0">Judging or just looking? No account needed.</p>
          <button type="button" class="app-btn app-btn--wide" onClick={guest} disabled={busy} data-testid="login-guest">Continue as guest</button>
        </div>
      )}
    </main>
  );
}
