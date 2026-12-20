import { describe, expect, it } from 'vitest';
import { ULID_RE, encodeRandom, encodeTime, ulid, ulidTime } from './ulid';

describe('ulid', () => {
  it('is 26 Crockford base32 chars', () => {
    for (let i = 0; i < 50; i++) expect(ulid()).toMatch(ULID_RE);
  });
  it('encodes the time prefix and decodes it back', () => {
    const t = 1797530000000;
    const id = ulid(t);
    expect(ulidTime(id)).toBe(t);
    expect(id.slice(0, 10)).toBe(encodeTime(t));
  });
  it('time prefix sorts with time', () => {
    const a = ulid(1797530000000), b = ulid(1797530000001), c = ulid(1797530060000);
    expect(a.slice(0, 10) < b.slice(0, 10)).toBe(true);
    expect(b.slice(0, 10) < c.slice(0, 10)).toBe(true);
    expect([c, a, b].sort()).toEqual([a, b, c]);
  });
  it('known vectors', () => {
    expect(encodeTime(0)).toBe('0000000000');
    expect(encodeTime(2 ** 48 - 1)).toBe('7ZZZZZZZZZ');
    expect(encodeRandom(new Uint8Array(10))).toBe('0000000000000000');
    expect(encodeRandom(new Uint8Array(10).fill(255))).toBe('ZZZZZZZZZZZZZZZZ');
  });
  it('random part differs between calls', () => {
    const t = 1797530000000;
    expect(ulid(t)).not.toBe(ulid(t));
  });
});
