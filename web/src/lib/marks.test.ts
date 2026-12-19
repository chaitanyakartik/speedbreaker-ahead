import { describe, expect, it } from 'vitest';
import { boundsOf, detailMarks, gradeOf, hazardKindOf, labelKindOf, offlineBreaker, trackLonLat } from './marks';
import type { DriveDetail } from './drivesapi';

describe('marks', () => {
  it('maps every source name to one hazard kind', () => {
    expect(hazardKindOf('pothole?')).toBe('pothole');
    expect(hazardKindOf('bump_unknown')).toBe('bump');
    expect(hazardKindOf('rough_stretch')).toBe('rough');
    expect(hazardKindOf('rumble')).toBe('rough');
    expect(hazardKindOf('breaker')).toBe('breaker');
    expect(hazardKindOf('nonsense')).toBeNull();
    expect(labelKindOf('road_good')).toBeNull();
    expect(labelKindOf('pothole')).toBe('pothole');
  });
  it('parses grades', () => {
    expect(gradeOf(2)).toBe(2);
    expect(gradeOf('3')).toBe(3);
    expect(gradeOf(4)).toBeUndefined();
    expect(gradeOf(null)).toBeUndefined();
  });
  it('builds marks only where a position is known', () => {
    const d: DriveDetail = {
      drive: { started_at: 1000 } as DriveDetail['drive'],
      track: [[0, 12.9, 77.5, 20], [1, null, null, null], [2, 12.91, 77.51, 21]],
      labels: [{ t_s: 2, type: 'breaker', lat: 12.9, lon: 77.5 }, { t_s: 3, type: 'road_good', lat: 12.9, lon: 77.5 }, { t_s: 4, type: 'pothole', lat: null, lon: null }],
      live_events: [{ t_s: 1, kind: 'pothole?', grade: 2, notable: true, lat: 12.9, lon: 77.5 }],
      detections: [{ t_s: 5, class: 'bump_unknown', lat: 12.9, lon: 77.5, jolt_peak: 3 }],
    };
    const m = detailMarks(d);
    expect(m.map((x) => `${x.source}:${x.kind}`)).toEqual(['label:breaker', 'live:pothole', 'detection:bump']);
    expect(m[0].t).toBe(3000);
    expect(m[1].grade).toBe(2);
    const tr = trackLonLat(d.track);
    expect(tr).toEqual([[77.5, 12.9], [77.51, 12.91]]);
    expect(boundsOf(tr)).toEqual([[77.5, 12.9], [77.51, 12.91]]);
    expect(boundsOf([])).toBeNull();
  });
  it('flags what the drive page shows by default: pop-ups and offline events passing the breaker rule', () => {
    const det = (cls: string, hit_len_m?: number | null, hf_frac?: number | null) => ({ t_s: 1, class: cls, lat: 12.9, lon: 77.5, jolt_peak: 2, hit_len_m, hf_frac });
    expect(offlineBreaker(det('rough_stretch', 2.2, 0.03))).toBe(true);   // long + smooth: a breaker whatever the class
    expect(offlineBreaker(det('breaker', 1.0, 0.25))).toBe(false);        // hf at the cut is out
    expect(offlineBreaker(det('bump_unknown', 0.3, 0.1))).toBe(false);    // short
    expect(offlineBreaker(det('breaker'))).toBe(true);                    // old server, no features: the class decides
    expect(offlineBreaker(det('bump_unknown', null, null))).toBe(false);
    const d: DriveDetail = {
      drive: { started_at: 0 } as DriveDetail['drive'], track: [], labels: [],
      live_events: [{ t_s: 1, kind: 'breaker', grade: 2, notable: true, lat: 12.9, lon: 77.5 }, { t_s: 2, kind: 'bump', grade: 1, notable: false, lat: 12.9, lon: 77.5 }],
      detections: [det('rough_stretch', 2.2, 0.03), det('bump_unknown', 0.3, 0.7)],
    };
    const m = detailMarks(d);
    expect(m.map((x) => `${x.source}:${x.kind}:${x.confident}`)).toEqual(['live:breaker:true', 'live:bump:false', 'detection:breaker:true', 'detection:bump:false']);
    // a drive recorded before the phone set `notable`: today's rule on the event's own features, drawn as a breaker
    const old = (kind: string, hit_len_m: number | null, hf_frac: number | null) => ({ t_s: 1, kind, grade: 1, notable: null, lat: 12.9, lon: 77.5, hit_len_m, hf_frac });
    const m2 = detailMarks({ ...d, detections: [], live_events: [old('rough', 1.81, 0.057), old('pothole?', 0.04, 0.51), old('bump', null, null)] });
    expect(m2.map((x) => `${x.kind}:${x.confident}`)).toEqual(['breaker:true', 'pothole:false', 'bump:false']);
  });
});
