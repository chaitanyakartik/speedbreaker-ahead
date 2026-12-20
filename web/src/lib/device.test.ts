import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEVICE_NAME_KEY, getDeviceName, setDeviceName, shortDeviceId } from './device';

const mem = () => { const m = new Map<string, string>(); return { m, getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => { m.set(k, v); }, removeItem: (k: string) => { m.delete(k); } }; };
let s: ReturnType<typeof mem>;
beforeEach(() => { s = mem(); vi.stubGlobal('localStorage', s); });
afterEach(() => { vi.unstubAllGlobals(); });

describe('device name', () => {
  it('defaults to null', () => { expect(getDeviceName()).toBeNull(); });
  it('set trims and stores; empty clears', () => {
    expect(setDeviceName('  Chai Pixel  ')).toBe('Chai Pixel');
    expect(s.m.get(DEVICE_NAME_KEY)).toBe('Chai Pixel');
    expect(getDeviceName()).toBe('Chai Pixel');
    expect(setDeviceName('   ')).toBeNull();
    expect(s.m.has(DEVICE_NAME_KEY)).toBe(false);
    setDeviceName('x'); expect(setDeviceName(null)).toBeNull();
  });
  it('caps at 40 chars', () => { expect(setDeviceName('a'.repeat(60))).toHaveLength(40); });
  it('no storage: null, no throw', () => { vi.stubGlobal('localStorage', undefined); expect(getDeviceName()).toBeNull(); expect(setDeviceName('x')).toBeNull(); });
  it('short id', () => { expect(shortDeviceId('d_3f9a1c22aa00bb11')).toBe('3f9a1c'); });
});
