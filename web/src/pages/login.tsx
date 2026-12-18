// Login page (/login): the one shared account (docs/CONTRACTS.md "Auth"). The username and password are checked by
// the server only; nothing about them is in this bundle. On success: home. On 401: an error line.
// Plain on purpose: the integrator wires the route and the theme styling.
import { useState } from 'preact/hooks';
import { navigate } from '../app';
import { login, useAuth } from '../lib/auth';

const INPUT = 'width:100%;box-sizing:border-box;min-height:48px;font:inherit;padding:10px 12px;border-radius:10px;border:1px solid #444;background:#111;color:var(--fg)';

export function Login() {
  const { loggedIn, session, logout } = useAuth();
  const [user, setUser] = useState('');
  const [pass, setPass] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const submit = async (e: Event) => {
    e.preventDefault();
    if (busy || !user.trim() || !pass) return;
    setBusy(true); setErr(null);
    const r = await login(user.trim(), pass);
    setBusy(false);
    if (r.ok) { setPass(''); navigate('/'); } else setErr(r.error);
  };

  return (
    <div class="page" style="max-width:420px">
      <h1 style="margin-bottom:4px">Speed-Breaker Ahead</h1>
      <p class="dim" style="margin-top:0">Log in to upload drives and see past drives.</p>
      {loggedIn && (
        <div class="card" data-testid="login-already">
          <p style="margin-top:0">Logged in as <b>{session?.user || 'the team account'}</b>.</p>
          <div class="row">
            <button type="button" class="primary" onClick={() => navigate('/')}>Continue</button>
            <button type="button" onClick={logout} data-testid="login-logout">Log out</button>
          </div>
        </div>
      )}
      {!loggedIn && (
        <form class="card" onSubmit={submit} data-testid="login-form">
          <label class="small dim" for="sba-user">Username</label>
          <input id="sba-user" name="username" autocomplete="username" autocapitalize="none" spellcheck={false} value={user}
            onInput={(e) => setUser((e.target as HTMLInputElement).value)} style={INPUT} data-testid="login-user" />
          <div style="height:12px" />
          <label class="small dim" for="sba-pass">Password</label>
          <input id="sba-pass" name="password" type="password" autocomplete="current-password" value={pass}
            onInput={(e) => setPass((e.target as HTMLInputElement).value)} style={INPUT} data-testid="login-pass" />
          {err && <p class="err" role="alert" data-testid="login-error">{err}</p>}
          <button type="submit" class="primary bigbtn" style="width:100%;margin-top:16px" disabled={busy || !user.trim() || !pass}
            data-testid="login-submit">{busy ? 'Logging in…' : 'Log in'}</button>
        </form>
      )}
    </div>
  );
}
