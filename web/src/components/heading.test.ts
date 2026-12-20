import { describe, expect, it } from 'vitest';
import { HeadingTracker, circleRing } from './heading';
import { destination, haversineM } from '../lib/geo';

const fix = (lat: number, lon: number, speed_mps: number | null = null, heading_deg: number | null = null) => ({ lat, lon, speed_mps, heading_deg });

describe('HeadingTracker', () => {
  it('uses the GPS course above 2 m/s', () => {
    const h = new HeadingTracker();
    expect(h.push(fix(12.97, 77.59, 5, 123))).toBe(123);
    expect(h.push(fix(12.97, 77.59, 2.5, 370))).toBe(10);
  });
  it('ignores the GPS course when slow and uses the bearing of fixes >= 5 m apart', () => {
    const h = new HeadingTracker();
    expect(h.push(fix(12.97, 77.59, 1, 200))).toBeNull();
    const [la1, lo1] = destination(12.97, 77.59, 90, 3); // 3 m east: too short
    expect(h.push(fix(la1, lo1, 1, 200))).toBeNull();
    const [la2, lo2] = destination(12.97, 77.59, 90, 6); // 6 m east of the anchor
    expect(h.push(fix(la2, lo2, 1, 200))!).toBeCloseTo(90, 0);
    const [la3, lo3] = destination(la2, lo2, 0, 2); // a 2 m wobble keeps the last heading
    expect(h.push(fix(la3, lo3, 0, null))!).toBeCloseTo(90, 0);
  });
  it('falls back to bearing when the course is missing even if fast', () => {
    const h = new HeadingTracker();
    h.push(fix(12.97, 77.59, 10, null));
    const [la, lo] = destination(12.97, 77.59, 180, 20);
    expect(h.push(fix(la, lo, 10, null))!).toBeCloseTo(180, 0);
  });
});

describe('circleRing', () => {
  it('is closed and at the radius', () => {
    const ring = circleRing(12.97, 77.59, 9, 16);
    expect(ring).toHaveLength(17);
    expect(ring[0]).toEqual(ring[16]);
    for (const [lo, la] of ring) expect(haversineM(12.97, 77.59, la, lo)).toBeCloseTo(9, 1);
  });
});
