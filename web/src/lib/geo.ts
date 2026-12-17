// Geometry helpers shared by the warner, the map and the desk demo.
// Pure: no DOM, no I/O. Mirrors sba/core/ahead.py (docs/CONTRACTS.md §7): local equirectangular projection around
// the car, R = 6371008.8 m, exact enough within 350 m.

export const R_EARTH_M = 6371008.8;
const DEG = Math.PI / 180;

/** Smallest absolute difference between two bearings, 0..180. Same as circ_diff_deg in ahead.py. */
export function circDiffDeg(a: number, b: number): number {
  const d = ((a - b) % 360 + 360) % 360;
  return d > 180 ? 360 - d : d;
}

/** Normalise a bearing to [0, 360). */
export function normDeg(a: number): number {
  return ((a % 360) + 360) % 360;
}

/** East, north metres of (lat, lon) from (lat0, lon0). Same as enu_offset_m in ahead.py. */
export function enuOffsetM(lat0: number, lon0: number, lat: number, lon: number): [number, number] {
  const k = DEG * R_EARTH_M;
  return [(lon - lon0) * k * Math.cos(lat0 * DEG), (lat - lat0) * k];
}

/** Inverse of enuOffsetM: the point east/north metres from (lat0, lon0). */
export function offsetLatLon(lat0: number, lon0: number, eastM: number, northM: number): [number, number] {
  const k = DEG * R_EARTH_M;
  return [lat0 + northM / k, lon0 + eastM / (k * Math.cos(lat0 * DEG))];
}

/** The point `distM` from (lat, lon) along `bearingDeg`, in the same local projection. */
export function destination(lat: number, lon: number, bearingDeg: number, distM: number): [number, number] {
  const b = bearingDeg * DEG;
  return offsetLatLon(lat, lon, distM * Math.sin(b), distM * Math.cos(b));
}

/** Along-track (positive ahead) and signed cross-track (positive right) metres of a point from the car. */
export function alongCross(carLat: number, carLon: number, courseDeg: number, lat: number, lon: number): [number, number] {
  const [e, n] = enuOffsetM(carLat, carLon, lat, lon);
  const c = courseDeg * DEG;
  const ue = Math.sin(c), un = Math.cos(c);
  return [e * ue + n * un, e * un - n * ue];
}

/** Bearing (deg, 0 = north, clockwise) from point 1 to point 2, in the local projection around point 1. */
export function bearingDeg(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const [e, n] = enuOffsetM(lat1, lon1, lat2, lon2);
  return normDeg(Math.atan2(e, n) / DEG);
}

/** Planar distance (m) in the local projection around point 1. Use for short hops (< a few km). */
export function localDistM(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const [e, n] = enuOffsetM(lat1, lon1, lat2, lon2);
  return Math.hypot(e, n);
}

/** Great-circle distance (m). */
export function haversineM(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const dLat = (lat2 - lat1) * DEG, dLon = (lon2 - lon1) * DEG;
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(lat1 * DEG) * Math.cos(lat2 * DEG) * Math.sin(dLon / 2) ** 2;
  return 2 * R_EARTH_M * Math.asin(Math.min(1, Math.sqrt(a)));
}

/** A finite number, or null (geolocation reports heading as NaN when unknown). */
export function finiteOrNull(x: number | null | undefined): number | null {
  return typeof x === 'number' && Number.isFinite(x) ? x : null;
}
