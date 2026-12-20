import { describe, expect, it } from 'vitest';
import { alignOffset, CLASS_KEYS, driveToVideo, fmtT, isTypingTarget, sortRows, traceRange, videoToDrive, type LabelRow } from './labelsync';

describe('labelsync (CONTRACTS §10 clock)', () => {
  it('maps video to drive time and back, with drift', () => {
    const s = { offset_s: -37.25, drift_ppm: 500 };
    expect(videoToDrive(47.25, { offset_s: -37.25, drift_ppm: 0 })).toBeCloseTo(10.0, 9);
    const tv = driveToVideo(282.0, s);
    expect(videoToDrive(tv, s)).toBeCloseTo(282.0, 9);
    expect(tv).toBeCloseTo((282.0 + 37.25) / 1.0005, 9);
  });
  it('align: the offset that puts the clicked spike under the video time', () => {
    const off = alignOffset(10.36, 47.6, 0);
    expect(videoToDrive(47.6, { offset_s: off, drift_ppm: 0 })).toBeCloseTo(10.36, 3);
    const off2 = alignOffset(100, 50, 200);
    expect(videoToDrive(50, { offset_s: off2, drift_ppm: 200 })).toBeCloseTo(100, 3);
  });
  it('has the SPEC §13.2 class keys', () => {
    expect(CLASS_KEYS).toEqual({ b: 'breaker', p: 'pothole', r: 'rumble', o: 'other', s: 'seen_not_crossed' });
  });
  it('formats, sorts and slices', () => {
    expect(fmtT(75.25)).toBe('1:15.3');
    expect(fmtT(-3)).toBe('-0:03.0');
    expect(fmtT(59.96)).toBe('1:00.0');
    expect(fmtT(null)).toBe('—');
    const r = (t: number): LabelRow => ({ t_video_s: t, class: 'breaker', rating: '', catalog_id: '', labeller: '', note: '' });
    expect(sortRows([r(5), r(1), r(3)]).map((x) => x.t_video_s)).toEqual([1, 3, 5]);
    expect(traceRange(1000, 25, 10, 12)).toEqual([250, 301]);
    expect(traceRange(100, 25, -5, 2)).toEqual([0, 51]);
    expect(traceRange(100, 25, 50, 60)).toEqual([100, 100]);
  });
  it('ignores keys typed into fields', () => {
    expect(isTypingTarget({ tagName: 'input', type: 'text' } as unknown as EventTarget)).toBe(true);
    expect(isTypingTarget({ tagName: 'INPUT', type: 'password' } as unknown as EventTarget)).toBe(true);
    expect(isTypingTarget({ tagName: 'TEXTAREA' } as unknown as EventTarget)).toBe(true);
    // a scrub bar, a dropdown or a button keeps the label keys working
    expect(isTypingTarget({ tagName: 'INPUT', type: 'range' } as unknown as EventTarget)).toBe(false);
    expect(isTypingTarget({ tagName: 'SELECT' } as unknown as EventTarget)).toBe(false);
    expect(isTypingTarget({ tagName: 'DIV' } as unknown as EventTarget)).toBe(false);
    expect(isTypingTarget(null)).toBe(false);
  });
});
