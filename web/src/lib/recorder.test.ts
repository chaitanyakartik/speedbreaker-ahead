import { describe, expect, it } from 'vitest';
import {
  DeltaHist, appendColumns, buildChunk, chunkArraysEqual, chunkFileName, emptyColumns, gunzipChunk, gzipChunk,
  haversineM, platformFromUA, privacyTrim, pushGps, pushImu, rateFromTimes, type Columns,
} from './recorder';
import { computedSpeedMps } from './gps';

function synth(n: number, t0 = 1000, dt = 16.667): Columns {
  const c = emptyColumns();
  for (let i = 0; i < n; i++) {
    pushImu(c, { t: t0 + i * dt, ax: 0.1, ay: 9.8, az: 0.2, lax: i % 7 ? 0.01 : null, lay: 0, laz: 0,
      gx: i % 5 ? 1 : null, gy: 2, gz: 3, interval: 16 });
  }
  return c;
}

describe('chunk builder', () => {
  it('produces the CONTRACTS §1 shape with equal-length arrays', async () => {
    const c = synth(120);
    pushGps(c, { t_epoch_ms: 1797530000000, t_recv_mono_ms: 1100, lat: 12.97, lon: 77.59, acc_m: 5, speed_mps: -1, heading_deg: null });
    pushGps(c, { t_epoch_ms: 1797530001000, t_recv_mono_ms: 2100, lat: 12.9701, lon: 77.59, acc_m: 5, speed_mps: 4.2, heading_deg: 10 });
    const ch = buildChunk('01JF8Q0000000000000000000A', 3, 1000, 61000, c);
    expect(Object.keys(ch).sort()).toEqual(['drive_id', 'gps', 'imu', 'schema', 'seq', 't0_mono_ms', 't1_mono_ms']);
    expect(ch.schema).toBe('sba.chunk/1');
    expect(Object.keys(ch.imu).sort()).toEqual(['ax', 'ay', 'az', 'gx', 'gy', 'gz', 'interval_ms', 'lax', 'lay', 'laz', 't_mono_ms']);
    expect(Object.keys(ch.gps).sort()).toEqual(['acc_m', 'heading_deg', 'lat', 'lon', 'speed_mps', 't_epoch_ms', 't_recv_mono_ms']);
    expect(chunkArraysEqual(ch)).toBe(true);
    expect(ch.imu.ax.length).toBe(120);
    expect(ch.gps.speed_mps).toEqual([null, 4.2]); // negative speed -> null
    expect(ch.imu.lax[0]).toBeNull();
    const back = gunzipChunk(await gzipChunk(ch));
    expect(back).toEqual(ch);
    expect(chunkFileName(3)).toBe('chunk-00003.json.gz');
  });
  it('appendColumns concatenates blocks', () => {
    const a = synth(10), b = synth(5, 2000);
    appendColumns(a, b);
    expect(a.imu.t_mono_ms.length).toBe(15);
    expect(chunkArraysEqual(a)).toBe(true);
  });
  it('chunkArraysEqual catches a ragged column', () => {
    const c = synth(3);
    c.imu.gz.pop();
    expect(chunkArraysEqual(c)).toBe(false);
  });
});

describe('privacy trim', () => {
  // A straight line north from (12.9, 77.6): 1e-3 deg lat ~ 111 m.
  function line(n: number): Columns {
    const c = emptyColumns();
    for (let i = 0; i < n; i++) pushGps(c, { t_epoch_ms: i * 1000, t_recv_mono_ms: i * 1000, lat: 12.9 + i * 1e-3, lon: 77.6, acc_m: 5, speed_mps: 10, heading_deg: 0 });
    return c;
  }
  it('nulls fixes within 300 m of the first and last fix, keeps lengths', () => {
    const a = line(10), b = line(0);
    for (let i = 10; i < 20; i++) pushGps(b, { t_epoch_ms: i * 1000, t_recv_mono_ms: i * 1000, lat: 12.9 + i * 1e-3, lon: 77.6, acc_m: 5, speed_mps: 10, heading_deg: 0 });
    const r = privacyTrim([a, b], 300);
    expect(r.total).toBe(20);
    // 0,1,2 are within 300 m of the first (i*111 m <= 300 -> i <= 2); 17,18,19 within 300 m of the last.
    expect(a.gps.lat.slice(0, 4)).toEqual([null, null, null, 12.9 + 3e-3]);
    expect(b.gps.lat.slice(6)).toEqual([12.9 + 16e-3, null, null, null]);
    expect(r.trimmed).toBe(6);
    expect(a.gps.lat.length).toBe(10);
    expect(a.gps.lon.filter((v) => v == null).length).toBe(3);
    expect(chunkArraysEqual(a) && chunkArraysEqual(b)).toBe(true);
    expect(a.gps.speed_mps.every((v) => v === 10)).toBe(true); // only lat/lon are nulled
  });
  it('does nothing when start is on the test route (trim 0)', () => {
    const a = line(10);
    expect(privacyTrim([a], 0).trimmed).toBe(0);
    expect(a.gps.lat.every((v) => v != null)).toBe(true);
  });
  it('a short drive is trimmed entirely', () => {
    const a = line(3);
    expect(privacyTrim([a], 300).trimmed).toBe(3);
  });
  it('handles chunks with no fixes', () => {
    expect(privacyTrim([emptyColumns()], 300)).toEqual({ trimmed: 0, total: 0 });
  });
});

describe('rate', () => {
  it('median rate from timestamps ignores gaps', () => {
    const ts = [0, 16, 32, 48, 64, 5000, 5016, 5032];
    const r = rateFromTimes(ts);
    expect(r.intervalMs).toBe(16);
    expect(r.hz).toBeCloseTo(62.5);
  });
  it('DeltaHist median matches within 0.1 ms', () => {
    const h = new DeltaHist();
    for (let i = 0; i < 1000; i++) h.add(16.67);
    for (let i = 0; i < 10; i++) h.add(5000); // ignored
    for (let i = 0; i < 300; i++) h.add(33.3);
    expect(Math.abs(h.median()! - 16.67)).toBeLessThan(0.06);
  });
});

describe('helpers', () => {
  it('haversine ~111 m per 1e-3 deg latitude', () => {
    expect(haversineM(12.9, 77.6, 12.901, 77.6)).toBeCloseTo(111.2, 0);
  });
  it('computed speed for the lock when coords.speed is null (3-fix median)', () => {
    const fix = (k: number, lat: number, acc = 5) => ({ t_epoch_ms: k * 1000, t_recv_mono_ms: k * 1000, lat, lon: 77.6, acc_m: acc, speed_mps: null, heading_deg: null });
    const moving = [0, 1, 2, 3].map((k) => fix(k, 12.9 + k * 1e-4)); // ~11.1 m/s = 40 km/h
    expect(computedSpeedMps(moving)!).toBeCloseTo(11.1, 0);
    expect(computedSpeedMps([moving[0]])).toBeNull();
    expect(computedSpeedMps([fix(0, 12.9, 80), fix(1, 12.9001, 80)])).toBeNull();
    // Parked phone, GPS jitter of ~4 m per second with ±8 m accuracy: stays at 0, so controls stay unlocked.
    const jitter = [0, 1, 2, 3].map((k) => fix(k, 12.9 + (k % 2 ? 3.6e-5 : 0), 8));
    expect(computedSpeedMps(jitter)).toBe(0);
    // One wild jump among still fixes is outvoted by the median.
    const spike = [fix(0, 12.9), fix(1, 12.9), fix(2, 12.9003), fix(3, 12.9003)];
    expect(computedSpeedMps(spike)).toBe(0);
    // Parking after driving: two still steps outvote the last moving one.
    expect(computedSpeedMps([moving[2], moving[3], fix(4, moving[3].lat), fix(5, moving[3].lat)])).toBe(0);
  });
  it('platform from UA', () => {
    expect(platformFromUA('Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1')).toBe('ios-safari');
    expect(platformFromUA('Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36')).toBe('android-chrome');
    expect(platformFromUA('Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/131.0 Mobile/15E148 Safari/604.1')).toBe('ios-chrome');
  });
});

import { buildDriveJson, firstLastFix, makeLabel, trimLabelPositions } from './recorder';

describe('drive.json stage + device_name (CONTRACTS §1)', () => {
  const ids = { deviceId: 'd_0123456789abcdef', deviceName: 'Chai Pixel', platform: 'android-chrome' };
  it('defaults stage to survey and writes device_name', () => {
    const d = buildDriveJson({ vehicle: 'car', mount: 'seat', startOnRoute: false }, 1_797_000_000_000, 123, ids);
    expect(d.stage).toBe('survey');
    expect(d.device_name).toBe('Chai Pixel');
    expect(d.device_id).toBe(ids.deviceId);
    expect(d.privacy_trim_m).toBe(300);
    expect(d.clock_pairs).toEqual([[1_797_000_000_000, 123]]);
    // the two new keys sit right after device_id; every old key is still there in its order
    expect(Object.keys(d)).toEqual(['schema', 'drive_id', 'device_id', 'stage', 'device_name', 'source', 'provenance', 'platform',
      'app_version', 'accel_sign', 'vehicle', 'mount', 'started_at', 'ended_at', 'imu_rate_hz_measured', 'imu_interval_ms_median',
      'clock_pairs', 'n_chunks', 'markers', 'privacy_trim_m', 'start_on_route', 'passenger_labels', 'client_log', 'status']);
  });
  it('takes stage from StartOpts; null name stays null', () => {
    for (const stage of ['map', 'warn', 'survey'] as const) {
      const d = buildDriveJson({ vehicle: 'two_wheeler', mount: 'hand', startOnRoute: true, stage }, 1, 2, { ...ids, deviceName: null });
      expect(d.stage).toBe(stage);
      expect(d.device_name).toBeNull();
      expect(JSON.parse(JSON.stringify(d)).device_name).toBeNull();
    }
  });
});

describe('labels with a position', () => {
  it('old-style label is unchanged; position only when finite', () => {
    expect(makeLabel(5, 'breaker')).toEqual({ t_mono_ms: 5, type: 'breaker' });
    expect(Object.keys(makeLabel(5, 'rating', 2))).toEqual(['t_mono_ms', 'type', 'value']);
    expect(makeLabel(5, 'pothole', undefined, { lat: 12.9, lon: 77.6 })).toEqual({ t_mono_ms: 5, type: 'pothole', lat: 12.9, lon: 77.6 });
    expect(makeLabel(5, 'pothole', undefined, { lat: NaN, lon: 77.6 })).toEqual({ t_mono_ms: 5, type: 'pothole' });
    expect(makeLabel(5, 'pothole', undefined, null)).toEqual({ t_mono_ms: 5, type: 'pothole' });
  });
  it('privacy trim removes label positions near either end, keeps the label', () => {
    const c = emptyColumns();
    for (let i = 0; i <= 20; i++) pushGps(c, { t_epoch_ms: i, t_recv_mono_ms: i, lat: 12 + i * 1e-3, lon: 77, acc_m: 5, speed_mps: 10, heading_deg: 0 });
    const ends = firstLastFix([c]);
    expect(ends.first).toEqual([12, 77]);
    const labels = [makeLabel(1, 'breaker', undefined, { lat: 12.0005, lon: 77 }), makeLabel(2, 'breaker', undefined, { lat: 12.010, lon: 77 }),
      makeLabel(3, 'pothole', undefined, { lat: 12.0198, lon: 77 }), makeLabel(4, 'road_good')];
    expect(trimLabelPositions(labels, ends.first, ends.last, 300)).toBe(2);
    expect(labels.map((l) => l.lat ?? null)).toEqual([null, 12.010, null, null]);
    expect(labels).toHaveLength(4);
    expect(trimLabelPositions(labels, ends.first, ends.last, 0)).toBe(0);
  });
});
