// Replay of a labelled real drive through the LIVE detector (default: the first one, bus, 20.6 min,
// 01MA4MR9ZJW8WVYA7GN37P348P). Reads the raw drive from the data folder (skipped when it is absent) and prints a table:
// every passenger breaker / pothole tap, the live event matched to it, and totals. Loose sanity asserts only: this is a
// measurement, not a tuned target.
// Env (all optional):
//   SBA_DATA_DIR       the .sba-data folder, absolute (default: .sba-data at this repo's root)
//   SBA_REPLAY_DRIVE   drive id (default the bus drive)
//   SBA_REPLAY_VEHICLE vehicle for the second replay (default bus; the first replay always uses 'car', as recorded)
//   SBA_REPLAY_OUT     also write {taps, events, totals} as JSON to <OUT minus .json>.<vehicle>.json (for scorers)
import { existsSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { LiveDetector, type LiveEvent } from './live';
import type { ImuSample } from './recorder';

const DRIVE = process.env.SBA_REPLAY_DRIVE || '01MA4MR9ZJW8WVYA7GN37P348P';
const DATA = process.env.SBA_DATA_DIR || fileURLToPath(new URL('../../../.sba-data', import.meta.url));
const DIR = `${DATA}/raw-store/raw/${DRIVE}`;
const VEHICLE2 = process.env.SBA_REPLAY_VEHICLE || 'bus';
const OUT = process.env.SBA_REPLAY_OUT || '';
const PRE_MS = 4000, POST_MS = 1500; // a tap comes after the jolt is felt (tools/label_match.py uses the same window)

interface Tap { t: number; type: 'breaker' | 'pothole' }

function load(): { samples: ImuSample[]; speedAt: (t: number) => number | null; taps: Tap[] } {
  const drive = JSON.parse(readFileSync(`${DIR}/drive.json`, 'utf8'));
  const samples: ImuSample[] = [];
  const gps: { t: number; v: number }[] = [];
  const files = readdirSync(DIR).filter((f) => /^chunk-\d+\.json\.gz$/.test(f)).sort();
  for (const f of files) {
    const c = JSON.parse(gunzipSync(readFileSync(`${DIR}/${f}`)).toString('utf8'));
    const m = c.imu;
    const col = (k: string, i: number): number | null => (m[k] ? (m[k][i] ?? null) : null);
    for (let i = 0; i < m.t_mono_ms.length; i++) {
      samples.push({
        t: m.t_mono_ms[i], ax: m.ax[i], ay: m.ay[i], az: m.az[i],
        lax: col('lax', i), lay: col('lay', i), laz: col('laz', i),
        gx: col('gx', i), gy: col('gy', i), gz: col('gz', i), interval: col('interval_ms', i),
      });
    }
    const g = c.gps;
    for (let i = 0; i < g.t_recv_mono_ms.length; i++) {
      if (g.speed_mps[i] != null && g.speed_mps[i] >= 0) gps.push({ t: g.t_recv_mono_ms[i], v: g.speed_mps[i] * 3.6 });
    }
  }
  samples.sort((a, b) => a.t - b.t);
  gps.sort((a, b) => a.t - b.t);
  let gi = -1;
  // monotone cursor: samples are fed in time order; the latest fix received at or before t
  const speedAt = (t: number) => {
    while (gi + 1 < gps.length && gps[gi + 1].t <= t) gi++;
    return gi >= 0 ? gps[gi].v : null;
  };
  const taps: Tap[] = (drive.passenger_labels ?? [])
    .filter((l: { type: string }) => l.type === 'breaker' || l.type === 'pothole')
    .map((l: { t_mono_ms: number; type: 'breaker' | 'pothole' }) => ({ t: l.t_mono_ms, type: l.type }))
    .sort((a: Tap, b: Tap) => a.t - b.t);
  return { samples, speedAt, taps };
}

/** Greedy one-to-one in tap order: each tap takes the unused event nearest to tap - 1 s inside its window. */
function match(taps: Tap[], evs: LiveEvent[]): Map<number, number> {
  const used = new Set<number>();
  const out = new Map<number, number>();
  taps.forEach((tap, i) => {
    let best = -1, bd = Infinity;
    evs.forEach((e, j) => {
      if (used.has(j) || e.t_mono_ms < tap.t - PRE_MS || e.t_mono_ms > tap.t + POST_MS) return;
      const d = Math.abs(e.t_mono_ms - (tap.t - 1000));
      if (d < bd) { bd = d; best = j; }
    });
    if (best >= 0) { used.add(best); out.set(i, best); }
  });
  return out;
}

const isNotable = (e: LiveEvent): boolean => {
  const n = (e as { notable?: boolean }).notable;
  return n === undefined ? true : n; // a detector without the flag pops every event
};

// vehicle: the drive was recorded as 'car' (the app had no bus class then); 'bus' replays it with the bus wheelbase.
export function replay(Det: typeof LiveDetector, label: string, vehicle = 'car') {
  const { samples, speedAt, taps } = load();
  const det = new Det({ vehicle, calib: null });
  const evs: LiveEvent[] = [];
  for (const s of samples) {
    const e = det.push(s, { speedKmh: speedAt(s.t), lat: null, lon: null, quiet: null });
    if (e) evs.push(e);
  }
  const last = det.flush();
  if (last) evs.push(last);

  const all = match(taps, evs);
  const notableEvs = evs.filter(isNotable);
  const notableMatch = match(taps, notableEvs);
  const onTap = (e: LiveEvent) => taps.some((tap) => e.t_mono_ms >= tap.t - PRE_MS && e.t_mono_ms <= tap.t + POST_MS);

  const t0 = samples[0].t;
  const f = (x: number | null | undefined, k = 2) => (x == null ? '-' : x.toFixed(k));
  const lines = [`--- replay ${DRIVE} (${label}, vehicle ${vehicle}) ---`, 'tap_s    type     | event kind      notable len_m  hf    dur_s first spd   | notable-match'];
  taps.forEach((tap, i) => {
    const j = all.get(i);
    const e = j != null ? evs[j] : null;
    const nj = notableMatch.get(i);
    const ne = nj != null ? notableEvs[nj] : null;
    lines.push(
      `${((tap.t - t0) / 1000).toFixed(1).padStart(7)}  ${tap.type.padEnd(8)} | ` +
      (e ? `${e.kind.padEnd(9)} ${String(isNotable(e)).padEnd(7)} ${f(e.hit_len_m).padStart(5)} ${f(e.hf_frac).padStart(5)} ${f(e.dur_s).padStart(5)} ${e.first.padEnd(5)} ${f(e.speed_kmh, 0).padStart(3)}`
        : '(none)'.padEnd(52)) +
      ` | ${ne ? ne.kind : '-'}`,
    );
  });
  const bTaps = taps.map((t, i) => [t, i] as const).filter(([t]) => t.type === 'breaker');
  const pTaps = taps.map((t, i) => [t, i] as const).filter(([t]) => t.type === 'pothole');
  const kinds = evs.reduce((m, e) => { m[e.kind] = (m[e.kind] ?? 0) + 1; return m; }, {} as Record<string, number>);
  const totals = {
    events: evs.length,
    kinds,
    events_on_no_tap: evs.filter((e) => !onTap(e)).length,
    notable: notableEvs.length,
    notable_on_a_tap: notableEvs.filter(onTap).length,
    breaker_taps: bTaps.length,
    breaker_taps_any_event: bTaps.filter(([, i]) => all.has(i)).length,
    breaker_taps_as_breaker: bTaps.filter(([, i]) => all.has(i) && evs[all.get(i)!].kind === 'breaker').length,
    breaker_taps_notable_breaker: bTaps.filter(([, i]) => notableMatch.has(i) && notableEvs[notableMatch.get(i)!].kind === 'breaker').length,
    pothole_taps: pTaps.length,
    pothole_taps_any_event: pTaps.filter(([, i]) => all.has(i)).length,
    pothole_taps_as_pothole: pTaps.filter(([, i]) => all.has(i) && evs[all.get(i)!].kind === 'pothole?').length,
    pothole_taps_notable: pTaps.filter(([, i]) => notableMatch.has(i)).length,
  };
  lines.push(`TOTALS ${JSON.stringify(totals)}`);
  // eslint-disable-next-line no-console
  console.log(lines.join('\n'));
  if (OUT) writeFileSync(OUT.replace(/\.json$/, `.${vehicle}.json`), JSON.stringify({ drive: DRIVE, vehicle, label, t0, taps, evs, totals }));
  return { evs, taps, totals };
}

describe.skipIf(!existsSync(DIR))(`live detector replay on labelled drive ${DRIVE}`, () => {
  it('runs, prints the table, and stays sane', () => {
    const { totals, taps } = replay(LiveDetector, 'current live.ts');
    expect(taps.length).toBeGreaterThan(0);
    expect(totals.events).toBeGreaterThan(0);
    expect(totals.notable).toBeLessThanOrEqual(totals.events);
    expect(totals.notable_on_a_tap).toBeLessThanOrEqual(totals.notable);
    // loose: the bus drive has 7 breaker taps and the offline detector found 6; the live one should find at least a few
    if (DRIVE === '01MA4MR9ZJW8WVYA7GN37P348P') expect(totals.breaker_taps_as_breaker).toBeGreaterThanOrEqual(2);
  }, 120_000);
  it(`as vehicle ${VEHICLE2}: prints the table, stays sane`, () => {
    const { totals } = replay(LiveDetector, 'current live.ts', VEHICLE2);
    expect(totals.events).toBeGreaterThan(0);
    expect(totals.notable).toBeLessThanOrEqual(totals.events);
  }, 120_000);
});
