// Puck heading + accuracy halo geometry for LiveMap (pure; tested in heading.test.ts).
// Heading = the GPS course (fix.heading_deg) while moving faster than 2 m/s; otherwise the bearing between the last
// two fixes that are at least 5 m apart (GPS course is noise when slow or stopped). Null until one of those exists.
import { bearingDeg, destination, haversineM } from '../lib/geo';
import type { GpsFix } from '../lib/recorder';

export const HEADING_MIN_SPEED_MPS = 2;
export const HEADING_MIN_STEP_M = 5;

export class HeadingTracker {
  heading: number | null = null;
  private anchor: { lat: number; lon: number } | null = null;

  push(fix: Pick<GpsFix, 'lat' | 'lon' | 'speed_mps' | 'heading_deg'>): number | null {
    if (!Number.isFinite(fix.lat) || !Number.isFinite(fix.lon)) return this.heading;
    const moving = fix.speed_mps != null && fix.speed_mps > HEADING_MIN_SPEED_MPS;
    if (moving && fix.heading_deg != null && Number.isFinite(fix.heading_deg)) {
      this.heading = ((fix.heading_deg % 360) + 360) % 360;
      this.anchor = { lat: fix.lat, lon: fix.lon };
      return this.heading;
    }
    if (!this.anchor) { this.anchor = { lat: fix.lat, lon: fix.lon }; return this.heading; }
    if (haversineM(this.anchor.lat, this.anchor.lon, fix.lat, fix.lon) >= HEADING_MIN_STEP_M) {
      this.heading = bearingDeg(this.anchor.lat, this.anchor.lon, fix.lat, fix.lon);
      this.anchor = { lat: fix.lat, lon: fix.lon };
    }
    return this.heading;
  }

  reset() { this.heading = null; this.anchor = null; }
}

/** A closed ring of [lon, lat] approximating a circle of radius `r` metres (the accuracy halo). */
export function circleRing(lat: number, lon: number, r: number, n = 48): [number, number][] {
  const ring: [number, number][] = [];
  for (let k = 0; k <= n; k++) {
    const [la, lo] = destination(lat, lon, (k * 360) / n, r);
    ring.push([lo, la]);
  }
  return ring;
}
