import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TOKEN_KEY, isLoggedIn } from './auth';
import { ApiError, AuthRequiredError, deviceLabel, getDrive, listDrives, listQuery } from './drivesapi';

const json = (status: number, o: unknown) => new Response(JSON.stringify(o), { status, headers: { 'content-type': 'application/json' } });
const mem = () => { const m = new Map<string, string>(); return { m, getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => { m.set(k, v); }, removeItem: (k: string) => { m.delete(k); } }; };
beforeEach(() => {
  const s = mem();
  s.setItem(TOKEN_KEY, JSON.stringify({ token: 'tok', user: 'u', expires_at_ms: Date.now() + 86400_000 }));
  vi.stubGlobal('localStorage', s);
});
afterEach(() => { vi.unstubAllGlobals(); });

const ITEM = {
  drive_id: 'D1', device_id: 'd_aa', device_name: null, stage: 'survey', vehicle: { class: 'car' }, mount: 'seat', started_at: 1, ended_at: 2,
  minutes: 1, km: 0.5, n_labels: { breaker: 1, pothole: 0, road_good: 0, road_bad: 0 }, n_live_events: 0, n_detections: null, status: 'processed', simulated: false,
};

describe('drivesapi', () => {
  it('listQuery sends only the filters that are set', () => {
    expect(listQuery()).toBe('');
    expect(listQuery({ device_id: 'd_aa', stage: 'warn', limit: 100 })).toBe('?device_id=d_aa&stage=warn&limit=100');
    expect(listQuery({ device_id: null, stage: 'map' })).toBe('?stage=map');
  });

  it('listDrives: GET with Bearer and filters, returns drives + devices', async () => {
    const seen: { url: string; init: RequestInit }[] = [];
    const r = await listDrives({ device_id: 'd_aa', stage: 'survey' }, async (url, init) => { seen.push({ url, init }); return json(200, { drives: [ITEM], devices: [{ device_id: 'd_aa', device_name: null, n_drives: 1 }] }); });
    expect(seen[0].url).toBe('/v1/drives?device_id=d_aa&stage=survey');
    expect(seen[0].init.method).toBe('GET');
    expect((seen[0].init.headers as Record<string, string>).Authorization).toBe('Bearer tok');
    expect(r.drives[0].drive_id).toBe('D1');
    expect(r.devices).toHaveLength(1);
  });

  it('missing arrays become empty', async () => {
    expect(await listDrives({}, async () => json(200, {}))).toEqual({ drives: [], devices: [] });
  });

  it('a 401 clears the token and throws AuthRequiredError', async () => {
    await expect(listDrives({}, async () => json(401, { error: 'expired' }))).rejects.toBeInstanceOf(AuthRequiredError);
    expect(isLoggedIn()).toBe(false);
  });

  it('other errors throw ApiError with the message; an HTML page is an error', async () => {
    await expect(getDrive('X', async () => json(404, { error: { code: 'not_found', message: 'no such drive' } }))).rejects.toMatchObject({ status: 404, message: 'no such drive' });
    await expect(listDrives({}, async () => new Response('<html>', { status: 200 }))).rejects.toBeInstanceOf(ApiError);
  });

  it('getDrive fills missing arrays and escapes the id', async () => {
    let url = '';
    const d = await getDrive('A/B', async (u) => { url = u; return json(200, { drive: ITEM, track: [[0, 12.9, 77.6, 30]] }); });
    expect(url).toBe('/v1/drives/A%2FB?track=raw'); // the detail page asks for the raw-chunk track of an unprocessed drive
    expect(d.track).toEqual([[0, 12.9, 77.6, 30]]);
    expect(d.labels).toEqual([]);
    expect(d.detections).toEqual([]);
  });

  it('deviceLabel', () => {
    expect(deviceLabel({ device_id: 'd_3f9a1c22', device_name: null })).toBe('phone 3f9a1c');
    expect(deviceLabel({ device_id: 'd_3f9a1c22', device_name: 'Chai' })).toBe('Chai');
  });
});
