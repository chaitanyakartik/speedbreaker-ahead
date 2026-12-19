// Login (docs/CONTRACTS.md §14). POST /v1/auth/login {username, password} ->
// {token, user, role, expires_at_ms}. role "admin" = every page; "user" = the polished app (Live map, Warn, Road map).
// A stored session without a role (saved before roles existed) is an admin's, like the server's token rule. The token is kept in localStorage and sent as `Authorization: Bearer <token>` on the
// authed reads (GET /v1/drives, /v1/drives/{id}) and on uploads (the server takes a token OR the write passcode).
// Credentials are never in this bundle: the server checks them (SSM /sba/login on AWS, env locally).
// Any 401 from an authed call clears the token (`handleAuthStatus`), so the app falls back to the login page.
import { useEffect, useState } from 'preact/hooks';

export const TOKEN_KEY = 'sba.auth.v1';

export type Role = 'admin' | 'user';
export interface Session { token: string; user: string; role: Role; expires_at_ms: number }

function roleOf(x: unknown): Role { return x === 'user' ? 'user' : 'admin'; }

export type LoginResult = { ok: true; session: Session } | { ok: false; status: number; error: string };

function ls(): Storage | null {
  try { return typeof localStorage !== 'undefined' ? localStorage : null; } catch { return null; }
}

export function apiBase(): string {
  const env = (import.meta as unknown as { env?: Record<string, string | undefined> }).env;
  return env?.VITE_API_BASE ?? '/v1';
}

/** "/v1" + "auth/login" -> "/v1/auth/login"; an absolute base keeps its host. */
export function authUrl(path: string, base = apiBase()): string {
  return `${base.replace(/\/+$/, '')}/${path.replace(/^\/+/, '')}`;
}

const subs = new Set<() => void>();
function emit() { subs.forEach((f) => f()); }
export function subscribeAuth(f: () => void): () => void { subs.add(f); return () => { subs.delete(f); }; }

/** The stored session, or null when missing, unreadable or expired (an expired one is removed). */
export function getSession(now = Date.now()): Session | null {
  const s = ls();
  if (!s) return null;
  let raw: string | null = null;
  try { raw = s.getItem(TOKEN_KEY); } catch { return null; }
  if (!raw) return null;
  try {
    const o = JSON.parse(raw) as Partial<Session>;
    if (typeof o.token !== 'string' || !o.token || typeof o.expires_at_ms !== 'number') throw new Error('bad');
    if (o.expires_at_ms <= now) { s.removeItem(TOKEN_KEY); return null; }
    return { token: o.token, user: typeof o.user === 'string' ? o.user : '', role: roleOf(o.role), expires_at_ms: o.expires_at_ms };
  } catch {
    try { s.removeItem(TOKEN_KEY); } catch { /* ignore */ }
    return null;
  }
}

export function getToken(now = Date.now()): string | null { return getSession(now)?.token ?? null; }
export function isLoggedIn(now = Date.now()): boolean { return getSession(now) != null; }
/** True for the admin login (every page). False for the "user" login and when logged out. */
export function isAdmin(now = Date.now()): boolean { return getSession(now)?.role === 'admin'; }

/** {Authorization: 'Bearer …'} when logged in, else {}. Spread it into fetch headers. */
export function authHeader(now = Date.now()): Record<string, string> {
  const t = getToken(now);
  return t ? { Authorization: `Bearer ${t}` } : {};
}

export function logout(): void {
  try { ls()?.removeItem(TOKEN_KEY); } catch { /* private mode */ }
  emit();
}

/** Call with the status of every authed response: a 401 means the token is no longer good, so it is dropped. */
export function handleAuthStatus(status: number): void {
  if (status === 401 && getSession() != null) logout();
}

function errorText(body: unknown, status: number): string {
  const e = (body as { error?: unknown } | null)?.error;
  if (typeof e === 'string' && e) return e;
  if (e && typeof e === 'object' && typeof (e as { message?: unknown }).message === 'string') return (e as { message: string }).message;
  return status === 401 ? 'Wrong username or password.' : `HTTP ${status}`;
}

export async function login(username: string, password: string,
  f: (url: string, init: RequestInit) => Promise<Response> = (u, i) => fetch(u, i)): Promise<LoginResult> {
  let r: Response;
  try {
    r = await f(authUrl('auth/login'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'ngrok-skip-browser-warning': '1' },
      body: JSON.stringify({ username, password }),
      cache: 'no-store',
    });
  } catch {
    return { ok: false, status: 0, error: 'No connection to the server. Check your signal and try again.' };
  }
  let body: unknown = null;
  try { body = await r.json(); } catch { body = null; }
  if (!r.ok) return { ok: false, status: r.status, error: r.status === 401 ? 'Wrong username or password.' : errorText(body, r.status) };
  const b = body as Partial<Session> | null;
  if (!b || typeof b.token !== 'string' || !b.token || typeof b.expires_at_ms !== 'number') {
    return { ok: false, status: r.status, error: 'the server answered without a token' };
  }
  const session: Session = { token: b.token, user: typeof b.user === 'string' ? b.user : username, role: roleOf(b.role), expires_at_ms: b.expires_at_ms };
  try { ls()?.setItem(TOKEN_KEY, JSON.stringify(session)); } catch { /* private mode: logged in for this page only */ }
  emit();
  return { ok: true, session };
}

/** Re-renders on login / logout. Returns the session (null when logged out). */
export function useAuth(): { session: Session | null; loggedIn: boolean; admin: boolean; logout: () => void } {
  const [session, setSession] = useState<Session | null>(() => getSession());
  useEffect(() => subscribeAuth(() => setSession(getSession())), []);
  return { session, loggedIn: session != null, admin: session?.role === 'admin', logout };
}
