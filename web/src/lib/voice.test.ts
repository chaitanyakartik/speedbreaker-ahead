import { describe, expect, it } from 'vitest';
import { advisedScreen, aheadClip, allClips, clipText, firstCallClip, isFirstCallClip, reminderClip, spokenSpeed } from './voice';

describe('spoken speed (SPEC §7.6)', () => {
  it('largest of {10,15,20,25,30,40} at or below the advised speed', () => {
    expect(spokenSpeed(10)).toBe(10);
    expect(spokenSpeed(15)).toBe(15);
    expect(spokenSpeed(18)).toBe(15);
    expect(spokenSpeed(25)).toBe(25);
    expect(spokenSpeed(35)).toBe(30);
    expect(spokenSpeed(40)).toBe(40);
  });
  it('"slow down" for no number, below 10 (5 → crawl) and above 40', () => {
    expect(spokenSpeed(null)).toBeNull();
    expect(spokenSpeed(5)).toBeNull();
    expect(spokenSpeed(45)).toBeNull();
    expect(advisedScreen(5)).toEqual({ big: '5', unit: 'crawl' });
    expect(advisedScreen(15)).toEqual({ big: '15', unit: 'km/h' });
    expect(advisedScreen(null).big).toBe('SLOW');
  });
});

describe('clip ids (CONTRACTS §6)', () => {
  it('53 English Tier 1 clips', () => expect(Object.keys(allClips()).length).toBe(53));
  it('first call', () => {
    expect(firstCallClip('breaker', 15, 100)).toEqual({ id: 'a_100_15', text: 'Speed breaker in 100 metres. Slow to 15.' });
    expect(firstCallClip('breaker', null, 150)).toEqual({ id: 'e_150', text: 'Speed breaker in 150 metres. Slow down.' });
    expect(firstCallClip('breaker', 5, 200).id).toBe('e_200');
    expect(firstCallClip('bump_unknown', 15, 100)).toEqual({ id: 'g_100', text: 'Bump in 100 metres. Slow down.' });
  });
  it('late sight and reminder', () => {
    expect(aheadClip('breaker', 25)).toEqual({ id: 'f_25', text: 'Speed breaker ahead. Slow to 25.' });
    expect(aheadClip('breaker', null).id).toBe('f_slow');
    expect(aheadClip('bump', null).id).toBe('g_ahead');
    expect(reminderClip('breaker', 10)).toEqual({ id: 'b_10', text: 'Slow to 10.' });
    expect(reminderClip('breaker', null)).toBeNull();
  });
  it('system and first-call flags', () => {
    expect(clipText('d_warnings_on')).toBe('Warnings on. Offline pack ready.');
    expect(isFirstCallClip('a_300_40')).toBe(true);
    expect(isFirstCallClip('e_100')).toBe(true);
    expect(isFirstCallClip('g_ahead')).toBe(false);
    expect(isFirstCallClip('b_15')).toBe(false);
  });
});
