// ULID made on the phone at Start (STACK-LOCAL §3.1): 48-bit ms time + 80 random bits, Crockford base32, 26 chars.
const B32 = '0123456789ABCDEFGHJKMNPQRSTVWXYZ';

function randomBytes(n: number): Uint8Array {
  const b = new Uint8Array(n);
  globalThis.crypto.getRandomValues(b);
  return b;
}

/** Encode the 48-bit time as 10 Crockford chars. */
export function encodeTime(ms: number): string {
  if (!Number.isFinite(ms) || ms < 0 || ms > 2 ** 48 - 1) throw new Error(`ulid time out of range: ${ms}`);
  let t = Math.floor(ms);
  let s = '';
  for (let i = 0; i < 10; i++) {
    s = B32[t % 32] + s;
    t = Math.floor(t / 32);
  }
  return s;
}

/** Encode 10 random bytes (80 bits) as 16 Crockford chars. */
export function encodeRandom(bytes: Uint8Array): string {
  if (bytes.length !== 10) throw new Error('ulid needs 10 random bytes');
  let s = '';
  let acc = 0;
  let bits = 0;
  for (const byte of bytes) {
    acc = (acc << 8) | byte;
    bits += 8;
    while (bits >= 5) {
      bits -= 5;
      s += B32[(acc >> bits) & 31];
    }
    acc &= (1 << bits) - 1;
  }
  return s; // 80 bits = 16 chars exactly, no remainder
}

export function ulid(nowMs: number = Date.now(), rand: Uint8Array = randomBytes(10)): string {
  return encodeTime(nowMs) + encodeRandom(rand);
}

export const ULID_RE = /^[0-9A-HJKMNP-TV-Z]{26}$/;

/** Decode the time prefix back to epoch ms (for tests and sorting). */
export function ulidTime(id: string): number {
  let t = 0;
  for (const c of id.slice(0, 10)) t = t * 32 + B32.indexOf(c);
  return t;
}
