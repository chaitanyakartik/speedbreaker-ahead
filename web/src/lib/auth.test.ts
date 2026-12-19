import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TOKEN_KEY, authHeader, authUrl, getSession, handleAuthStatus, isAdmin, isLoggedIn, login, logout, subscribeAuth } from './auth';

class MemStorage {
  m = new Map<string, string>();
  getItem(k: string) { return this.m.has(k) ? this.m.get(k)! : null; }
  setItem(k: string, v: string) { this.m.set(k, String(v)); }
  removeItem(k: string) { this.m.delete(k); }
  clear() { this.m.clear(); }
  key(i: number) { return [...this.m.keys()][i] ?? null; }
  get length() { return this.m.size; }
}

const json = (status: number, o: unknown) => new Response(JSON.stringify(o), { status, headers: { 'content-type': 'application/json' } });
const FUTURE = Date.now() + 30 * 86400_000;

let store: MemStorage;
beforeEach(() => { store = new MemStorage(); vi.stubGlobal('localStorage', store); });
afterEach(() => { vi.unstubAllGlobals(); });

describe('auth', () => {
  it('login POSTs {username, password} to /v1/auth/login and stores the session', async () => {
    const calls: { url: string; init: RequestInit }[] = [];
    let changes = 0;
    const un = subscribeAuth(() => { changes++; });
    const r = await login('user-x', 'pw-y', async (url, init) => { calls.push({ url, init }); return json(200, { token: 'abc.def', user: 'user-x', expires_at_ms: FUTURE }); });
    un();
    expect(r.ok).toBe(true);
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe('/v1/auth/login');
    expect(calls[0].init.method).toBe('POST');
    expect(JSON.parse(calls[0].init.body as string)).toEqual({ username: 'user-x', password: 'pw-y' });
    expect(isLoggedIn()).toBe(true);
    expect(authHeader()).toEqual({ Authorization: 'Bearer abc.def' });
    expect(JSON.parse(store.getItem(TOKEN_KEY)!)).toEqual({ token: 'abc.def', user: 'user-x', role: 'admin', expires_at_ms: FUTURE });
    expect(changes).toBe(1);
  });

  it('keeps the role from login; a session saved before roles is an admin', async () => {
    await login('user123', 'user123', async () => json(200, { token: 'u.t', user: 'user123', role: 'user', expires_at_ms: FUTURE }));
    expect(getSession()?.role).toBe('user');
    expect(isAdmin()).toBe(false);
    await login('admin123', 'admin123', async () => json(200, { token: 'a.t', user: 'admin123', role: 'admin', expires_at_ms: FUTURE }));
    expect(isAdmin()).toBe(true);
    store.setItem(TOKEN_KEY, JSON.stringify({ token: 'old.t', user: 'admin123', expires_at_ms: FUTURE }));
    expect(getSession()?.role).toBe('admin');
    expect(isAdmin()).toBe(true);
    logout();
    expect(isAdmin()).toBe(false);
  });

  it('401 -> error text, nothing stored', async () => {
    const r = await login('u', 'bad', async () => json(401, { error: 'invalid credentials' }));
    expect(r).toEqual({ ok: false, status: 401, error: 'Wrong username or password.' });
    expect(isLoggedIn()).toBe(false);
    expect(authHeader()).toEqual({});
  });

  it('network error and non-JSON 200 are reported, not stored', async () => {
    expect(await login('u', 'p', async () => { throw new TypeError('Failed to fetch'); })).toMatchObject({ ok: false, status: 0 });
    expect(await login('u', 'p', async () => new Response('<html>', { status: 200 }))).toMatchObject({ ok: false, error: 'the server answered without a token' });
    expect(await login('u', 'p', async () => json(500, { error: { code: 'x', message: 'boom' } }))).toMatchObject({ ok: false, status: 500, error: 'boom' });
    expect(isLoggedIn()).toBe(false);
  });

  it('an expired or corrupt session counts as logged out and is removed', () => {
    store.setItem(TOKEN_KEY, JSON.stringify({ token: 't', user: 'u', expires_at_ms: Date.now() - 1 }));
    expect(getSession()).toBeNull();
    expect(store.getItem(TOKEN_KEY)).toBeNull();
    store.setItem(TOKEN_KEY, '{not json');
    expect(isLoggedIn()).toBe(false);
    expect(store.getItem(TOKEN_KEY)).toBeNull();
  });

  it('logout and a 401 from an authed call clear the token; other statuses do not', () => {
    store.setItem(TOKEN_KEY, JSON.stringify({ token: 't', user: 'u', expires_at_ms: FUTURE }));
    handleAuthStatus(500);
    expect(isLoggedIn()).toBe(true);
    handleAuthStatus(401);
    expect(isLoggedIn()).toBe(false);
    store.setItem(TOKEN_KEY, JSON.stringify({ token: 't', user: 'u', expires_at_ms: FUTURE }));
    logout();
    expect(isLoggedIn()).toBe(false);
  });

  it('authUrl joins the base', () => {
    expect(authUrl('auth/login', '/v1')).toBe('/v1/auth/login');
    expect(authUrl('/drives?x=1', 'https://api.example.com/v1/')).toBe('https://api.example.com/v1/drives?x=1');
  });

  it('no localStorage (private mode): logged out, no throw', () => {
    vi.stubGlobal('localStorage', undefined);
    expect(isLoggedIn()).toBe(false);
    expect(() => logout()).not.toThrow();
  });
});
