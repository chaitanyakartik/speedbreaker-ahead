import { describe, expect, it } from 'vitest';
import { boundsOf, detailMarks, gradeOf, hazardKindOf, labelKindOf, trackLonLat } from './marks';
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
});
