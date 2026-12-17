import { describe, expect, it } from 'vitest';
import { unzipSync, strFromU8 } from 'fflate';
import { zipDrive, zipName } from './exportzip';
import { buildChunk, chunkArraysEqual, emptyColumns, gunzipChunk, gzipChunk, pushImu, type DriveJson } from './recorder';
import { ULID_RE, ulid } from './ulid';

function drive(id: string, n: number): DriveJson {
  return {
    schema: 'sba.drive/1', drive_id: id, device_id: 'd_00ff', source: 'pwa', provenance: 'real', platform: 'linux-chrome',
    app_version: '0.1.0', accel_sign: 1, vehicle: { class: 'car', wheelbase_m: null, label: null }, mount: 'rigid',
    started_at: 1797530000000, ended_at: 1797530120000, imu_rate_hz_measured: 60, imu_interval_ms_median: 16.7,
    clock_pairs: [[1797530000000, 1000]], n_chunks: n, markers: [{ t_mono_ms: 2000, type: 'sync_tap' }],
    privacy_trim_m: 300, start_on_route: false, passenger_labels: [], client_log: [], status: 'on_phone',
  };
}

describe('export zip', () => {
  it('round-trips with the CONTRACTS §2 layout', async () => {
    const id = ulid(1797530000000);
    const chunks = [];
    for (let seq = 0; seq < 3; seq++) {
      const c = emptyColumns();
      for (let i = 0; i < 50; i++) pushImu(c, { t: seq * 60000 + i * 20, ax: 0, ay: 9.8, az: 0, lax: null, lay: null, laz: null, gx: null, gy: null, gz: null, interval: 20 });
      chunks.push({ seq, gz: await gzipChunk(buildChunk(id, seq, seq * 60000, (seq + 1) * 60000, c)) });
    }
    const z = zipDrive(drive(id, 3), [chunks[2], chunks[0], chunks[1]]);
    const files = unzipSync(z);
    expect(Object.keys(files).sort()).toEqual(['chunk-00000.json.gz', 'chunk-00001.json.gz', 'chunk-00002.json.gz', 'drive.json']);
    const dj = JSON.parse(strFromU8(files['drive.json']));
    expect(dj.schema).toBe('sba.drive/1');
    expect(dj.drive_id).toMatch(ULID_RE);
    expect(dj.n_chunks).toBe(3);
    for (let seq = 0; seq < 3; seq++) {
      const name = `chunk-0000${seq}.json.gz`;
      expect(files[name]).toEqual(chunks[seq].gz); // stored byte-for-byte
      const ch = gunzipChunk(files[name]);
      expect(ch.seq).toBe(seq);
      expect(ch.drive_id).toBe(id);
      expect(chunkArraysEqual(ch)).toBe(true);
    }
    expect(zipName(id)).toBe(`${id}.sba.zip`);
  });
});
