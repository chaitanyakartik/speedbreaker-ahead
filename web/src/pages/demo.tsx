// /demo (SPEC §5.6, F9): the desk demo. The SAME warner as /drive, fed by a recorded GPS track at 1×/2×/4×, with the
// same screen side by side with a small map. REPLAY is always on screen. A laptop visitor hears a warning within 2
// clicks: the page opens on the built-in SIMULATED track and pack, so "Hear it" is the only click needed.
import { useEffect, useRef, useState } from 'preact/hooks';
import { gunzipSync, strFromU8, unzipSync } from 'fflate';
import type { Map as MlMap, Marker as MlMarker } from 'maplibre-gl';
import { Marker } from 'maplibre-gl';
import { loadClips, stopAll, unlockAudio, voiceLabel } from '../lib/audio';
import { isSimulated, loadPack, type Pack, type PackHazard } from '../lib/pack';
import { createWarner, type Fix, type Screen, type Utterance } from '../lib/warner';
import { destination, finiteOrNull } from '../lib/geo';
import { TIMING } from '../lib/timing';
import { playUtterances, WarnScreen } from './drive';
import { addPins, fitPoints, Legend, newMap, packToPoints } from './map';

// ---------------------------------------------------------------------------------------------------------------
// Built-in SIMULATED demo: a straight 1.3 km road north from a fixed point, then back south. Every value below is
// made up for the demo and labelled SIMULATED on screen; none of it is a measurement.
const SIM_ORIGIN: [number, number] = [12.9716, 77.5946];
const SIM_LEN_M = 1300;
const SIM_CRUISE_KMH = 40;

interface SimBreaker { id: string; atM: number; dir: 'N' | 'S'; sev: number; v: number | null; s: number; ec: boolean; obey: boolean }
// atM = distance north of the origin. dir = the direction of travel it applies to. obey = the simulated driver slows in time.
const SIM_BREAKERS: SimBreaker[] = [
  { id: 'hz_sim_n1', atM: 200, dir: 'N', sev: 2, v: 15, s: 3, ec: true, obey: true },
  { id: 'hz_sim_n2', atM: 720, dir: 'N', sev: 3, v: 10, s: 4, ec: true, obey: false },
  { id: 'hz_sim_s1', atM: 1000, dir: 'S', sev: 1, v: 25, s: 2, ec: true, obey: true },
  { id: 'hz_sim_s2', atM: 430, dir: 'S', sev: 2, v: 15, s: 1, ec: false, obey: true }, // unconfirmed: chime only
];

export function simPack(tLast: number): Pack {
  return {
    schema: 'sba.pack/1', version: 'SIMULATED-demo', params_version: 'p1-default',
    generated_at: new Date(tLast).toISOString(), provenance: 'SIMULATED',
    thresholds: { speak: 1.5, chime: 0.5 },
    hazards: SIM_BREAKERS.map((b): PackHazard => {
      const [lat, lon] = destination(SIM_ORIGIN[0], SIM_ORIGIN[1], 0, b.atM);
      return { id: b.id, t: 'breaker', lat, lon, hd: b.dir === 'N' ? 0 : 180, sev: b.sev, v: b.v, s: b.s, tl: tLast, H: 120, ec: b.ec, n: Math.round(b.s) };
    }),
    coverage: [],
  };
}

/** 1 Hz fixes along the simulated route. The driver cruises at 40 km/h and slows for the breakers ("obey" ones in
 *  good time; the other one late, so the 50 m reminder fires), and crawls through the U-turn at the far end. */
export function simTrack(t0: number): Fix[] {
  const lerp = (a: number, b: number, f: number) => a + (b - a) * Math.min(1, Math.max(0, f));
  const total = 2 * SIM_LEN_M;
  // each slowdown: reach `v` at `endM` before the point, ramping linearly from `startM` before it; speed back up over 60 m
  const targets: { routeM: number; v: number; startM: number; endM: number }[] = [];
  for (const b of SIM_BREAKERS) {
    const routeM = b.dir === 'N' ? b.atM : total - b.atM;
    targets.push({ routeM, v: b.v ?? 15, startM: b.obey ? 150 : 40, endM: b.obey ? 50 : 5 });
  }
  targets.push({ routeM: SIM_LEN_M, v: 8, startM: 60, endM: 0 }); // the U-turn
  const speedAt = (d: number) => {
    let v = SIM_CRUISE_KMH;
    for (const t of targets) {
      const a = t.routeM - t.startM, b = t.routeM - t.endM;
      if (d >= a && d <= t.routeM) v = Math.min(v, lerp(SIM_CRUISE_KMH, t.v, (d - a) / Math.max(1, b - a)));
      else if (d > t.routeM && d <= t.routeM + 60) v = Math.min(v, lerp(t.v, SIM_CRUISE_KMH, (d - t.routeM) / 60));
    }
    return Math.max(8, v);
  };
  const out: Fix[] = [];
  let d = 0, t = t0;
  while (d <= total) {
    const north = d <= SIM_LEN_M ? d : total - d;
    const [lat, lon] = destination(SIM_ORIGIN[0], SIM_ORIGIN[1], 0, north);
    const v = speedAt(d) / 3.6;
    out.push({ lat, lon, speed_mps: v, heading_deg: d < SIM_LEN_M ? 0 : 180, acc_m: 5, t_ms: t });
    d += v; t += 1000;
  }
  return out;
}

// ---------------------------------------------------------------------------------------------------------------
// A recorded drive: `<drive_id>.sba.zip` (CONTRACTS §2): drive.json + chunk-NNNNN.json.gz at the zip root.
interface Track { fixes: Fix[]; title: string; simulated: boolean }

export function trackFromZip(bytes: Uint8Array): Track {
  const files = unzipSync(bytes);
  const names = Object.keys(files);
  const djName = names.find((n) => n === 'drive.json' || n.endsWith('/drive.json'));
  if (!djName) throw new Error('no drive.json in the zip');
  const drive = JSON.parse(strFromU8(files[djName])) as Record<string, any>;
  const chunks = names.filter((n) => /chunk-\d+\.json\.gz$/.test(n))
    .sort((a, b) => Number(a.match(/chunk-(\d+)/)![1]) - Number(b.match(/chunk-(\d+)/)![1]));
  const fixes: Fix[] = [];
  for (const n of chunks) {
    const c = JSON.parse(strFromU8(gunzipSync(files[n]))) as { gps?: Record<string, (number | null)[]> };
    const g = c.gps;
    if (!g || !Array.isArray(g.lat)) continue;
    for (let i = 0; i < g.lat.length; i++) {
      const lat = g.lat[i], lon = g.lon?.[i], t = g.t_epoch_ms?.[i];
      if (lat == null || lon == null || t == null) continue; // privacy-trimmed or missing
      const sp = finiteOrNull(g.speed_mps?.[i] ?? null);
      fixes.push({
        lat, lon, t_ms: t, speed_mps: sp != null && sp >= 0 ? sp : null,
        heading_deg: finiteOrNull(g.heading_deg?.[i] ?? null), acc_m: finiteOrNull(g.acc_m?.[i] ?? null),
      });
    }
  }
  fixes.sort((a, b) => a.t_ms - b.t_ms);
  if (!fixes.length) throw new Error('the drive has no GPS fixes');
  const simulated = drive.simulated === true || String(drive.provenance ?? '').toUpperCase() === 'SIMULATED';
  const date = new Date(drive.started_at ?? fixes[0].t_ms);
  const vehicle = drive.vehicle?.label || drive.vehicle?.class || 'vehicle not recorded';
  const title = `${date.toLocaleString()} · ${vehicle} · ${drive.source ?? 'pwa'} · ${String(drive.drive_id ?? '').slice(0, 10)}`;
  return { fixes, title, simulated };
}

// ---------------------------------------------------------------------------------------------------------------
const SPEEDS = [1, 2, 4] as const;
const TICK_MS = 100;

export function Demo() {
  const [track, setTrack] = useState<Track>(() => {
    const t0 = Date.now();
    return { fixes: simTrack(t0), title: 'built-in demo route', simulated: true };
  });
  const [pack, setPack] = useState<Pack>(() => simPack(track.fixes[0].t_ms));
  const [packChoice, setPackChoice] = useState<'sim' | 'server'>('sim');
  const [rate, setRate] = useState<number>(1);
  const [playing, setPlaying] = useState(false);
  const [idx, setIdx] = useState(0);
  const [screen, setScreen] = useState<Screen | null>(null);
  const [log, setLog] = useState<Utterance[]>([]);
  const [msg, setMsg] = useState('');
  const [, tick] = useState(0);

  const engine = useRef(createWarner(pack));
  const clock = useRef<{ simT: number; i: number }>({ simT: track.fixes[0].t_ms, i: 0 });
  const clipsLoaded = useRef(false);
  const tClip = useRef(TIMING.t_clip_default_s);
  const mapBox = useRef<HTMLDivElement>(null);
  const map = useRef<MlMap | null>(null);
  const pins = useRef<MlMarker[]>([]);
  const car = useRef<MlMarker | null>(null);
  const mapReady = useRef(false); // set on 'load'; isStyleLoaded() is false while tiles load and would skip redraws

  function rewind(p: Pack = pack, tr: Track = track) {
    engine.current = createWarner(p, { tClipS: tClip.current });
    clock.current = { simT: tr.fixes[0].t_ms, i: 0 };
    setIdx(0); setScreen(null); setLog([]);
    stopAll();
  }

  // the replay loop: advance a simulated clock at `rate`, feed every fix whose time has come to the warner
  useEffect(() => {
    if (!playing) return;
    const iv = window.setInterval(() => {
      const c = clock.current;
      c.simT += TICK_MS * rate;
      const fx = track.fixes;
      let last: { screen: Screen } | null = null;
      const said: Utterance[] = [];
      while (c.i < fx.length && fx[c.i].t_ms <= c.simT) {
        const r = engine.current.onFix(fx[c.i]);
        last = r; said.push(...r.utterances);
        c.i += 1;
      }
      if (last) { setScreen(last.screen); setIdx(c.i); }
      if (said.length) { playUtterances(said); setLog((l) => [...said, ...l].slice(0, 30)); }
      if (c.i >= fx.length) setPlaying(false);
    }, TICK_MS);
    return () => clearInterval(iv);
  }, [playing, rate, track]);

  // the small map: route line, pins, the car
  useEffect(() => {
    const m = newMap(mapBox.current!, [SIM_ORIGIN[1], SIM_ORIGIN[0]], 14);
    map.current = m;
    m.on('load', () => { mapReady.current = true; drawMap(); });
    return () => { m.remove(); map.current = null; mapReady.current = false; car.current = null; };
  }, []);
  useEffect(() => { drawMap(); }, [track, pack]);
  useEffect(() => {
    const m = map.current;
    const f = track.fixes[Math.max(0, idx - 1)];
    if (!m || !f) return;
    if (!car.current) {
      const el = document.createElement('div');
      el.style.cssText = 'width:14px;height:14px;border-radius:50%;background:#0A84FF;border:3px solid #fff';
      car.current = new Marker({ element: el }).setLngLat([f.lon, f.lat]).addTo(m);
    } else car.current.setLngLat([f.lon, f.lat]);
  }, [idx, track]);

  function drawMap() {
    const m = map.current;
    if (!m || !mapReady.current) return;
    const line = { type: 'Feature' as const, properties: {}, geometry: { type: 'LineString' as const, coordinates: track.fixes.map((f) => [f.lon, f.lat]) } };
    const src = m.getSource('track') as { setData?: (d: unknown) => void } | undefined;
    if (src?.setData) src.setData(line);
    else {
      m.addSource('track', { type: 'geojson', data: line });
      m.addLayer({ id: 'track', type: 'line', source: 'track', paint: { 'line-color': '#0A84FF', 'line-width': 3, 'line-opacity': 0.8 } });
    }
    pins.current.forEach((p) => p.remove());
    pins.current = addPins(m, packToPoints(pack, track.fixes[0].t_ms), false);
    fitPoints(m, track.fixes.filter((_, i) => i % 10 === 0));
  }

  // Click 1 (or 2): "Hear it". Unlock audio synchronously, then play. Clips load in the background (placeholder voice
  // until they do).
  function hearIt() {
    unlockAudio();
    if (!clipsLoaded.current) {
      clipsLoaded.current = true;
      void loadClips().then((cl) => { tClip.current = cl.tClipS; tick((n) => n + 1); });
    }
    if (clock.current.i >= track.fixes.length) rewind();
    setPlaying(true);
  }

  async function usePack(choice: 'sim' | 'server') {
    setPlaying(false);
    if (choice === 'sim') {
      const p = simPack(track.fixes[0].t_ms);
      setPack(p); setPackChoice('sim'); rewind(p); setMsg('');
      return;
    }
    const lp = await loadPack();
    if (!lp) { setMsg('No server pack: the API is unreachable and none is cached. Using the SIMULATED pack.'); return; }
    setPack(lp.pack); setPackChoice('server'); rewind(lp.pack);
    setMsg(`Server pack ${lp.pack.version} (${lp.source}) · ${lp.pack.hazards.length} hazards`);
  }

  async function openZip(file: File) {
    setPlaying(false);
    try {
      const tr = trackFromZip(new Uint8Array(await file.arrayBuffer()));
      setTrack(tr);
      let p = pack;
      if (packChoice === 'sim') {
        const lp = await loadPack();
        if (lp) { p = lp.pack; setPack(p); setPackChoice('server'); }
      }
      rewind(p, tr);
      setMsg(`Loaded ${tr.fixes.length} GPS fixes from ${file.name}`);
    } catch (e) { setMsg(`Could not read ${file.name}: ${(e as Error).message}`); }
  }

  function useSimTrack() {
    setPlaying(false);
    const tr: Track = { fixes: simTrack(Date.now()), title: 'built-in demo route', simulated: true };
    const p = simPack(tr.fixes[0].t_ms);
    setTrack(tr); setPack(p); setPackChoice('sim'); rewind(p, tr); setMsg('');
  }

  const fx = track.fixes;
  const elapsed = idx > 0 ? (fx[idx - 1].t_ms - fx[0].t_ms) / 1000 : 0;
  const dur = (fx[fx.length - 1].t_ms - fx[0].t_ms) / 1000;
  const simPackOn = isSimulated(pack);
  return (
    <div class="page" style="max-width:1200px"
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => { e.preventDefault(); const f = e.dataTransfer?.files?.[0]; if (f) void openZip(f); }}>
      <div class="row" style="justify-content:space-between">
        <div class="row">
          <span style="font-size:28px;font-weight:900;letter-spacing:.12em;color:#000;background:var(--amber);padding:2px 12px;border-radius:6px">REPLAY</span>
          <span style="color:var(--dim)">{track.title}</span>
          {track.simulated && <span class="label-sim">SIMULATED track</span>}
          {simPackOn && <span class="label-sim">SIMULATED pack</span>}
        </div>
        <a href="/">Home</a>
      </div>
      <p style="color:var(--dim);margin:6px 0 10px">The same warning engine as <a href="/drive">/drive</a>, fed by a recorded GPS track instead of the live one. Voice: {voiceLabel()}.</p>

      <div class="row" style="margin-bottom:12px">
        <button class="primary" style="font-size:20px;padding:14px 26px" onClick={hearIt} disabled={playing}>▶ Hear it</button>
        <button onClick={() => setPlaying(false)} disabled={!playing}>Pause</button>
        <button onClick={() => { setPlaying(false); rewind(); }}>Restart</button>
        {SPEEDS.map((s) => (
          <button style={rate === s ? 'border-color:var(--amber);color:var(--amber)' : ''} onClick={() => setRate(s)}>{s}×</button>
        ))}
        <span class="mono" style="color:var(--dim)">{fmtT(elapsed)} / {fmtT(dur)}</span>
      </div>

      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px">
        <div style="position:relative;height:min(70vh,560px);border-radius:14px;overflow:hidden;border:1px solid #333">
          <WarnScreen screen={screen} fill="box" />
          <div style="position:absolute;top:8px;left:8px;font-weight:900;letter-spacing:.12em;color:var(--amber);font-size:14px">REPLAY{track.simulated ? ' · SIMULATED' : ''}</div>
        </div>
        <div style="position:relative;height:min(70vh,560px);border-radius:14px;overflow:hidden;border:1px solid #333">
          <div ref={mapBox} style="position:absolute;inset:0" />
          <div style="position:absolute;top:8px;left:8px;transform:scale(.85);transform-origin:top left"><Legend /></div>
        </div>
      </div>

      <div class="card">
        <b>Spoken so far</b>
        {log.length === 0 && <div style="color:var(--dim)">Nothing yet. Press "Hear it".</div>}
        {log.map((u) => (
          <div class="mono" style="font-size:13px">
            +{fmtT((u.t_ms - fx[0].t_ms) / 1000)} · {u.kind === 'chime' ? 'chime (possible / fading: no voice)' : `"${u.text}"`} · {u.reason} · real distance {Math.round(u.alongM)} m
          </div>
        ))}
      </div>

      <div class="card">
        <div class="row">
          <label>Track: <input type="file" accept=".zip,.sba.zip,application/zip" onChange={(e) => { const f = (e.target as HTMLInputElement).files?.[0]; if (f) void openZip(f); }} /></label>
          <button onClick={useSimTrack}>Built-in SIMULATED track</button>
        </div>
        <div class="row" style="margin-top:8px">
          Pack:
          <button style={packChoice === 'sim' ? 'border-color:var(--amber)' : ''} onClick={() => void usePack('sim')}>SIMULATED demo pack</button>
          <button style={packChoice === 'server' ? 'border-color:var(--amber)' : ''} onClick={() => void usePack('server')}>Current server pack</button>
        </div>
        <div style="color:var(--dim);margin-top:6px;font-size:13px">Drop a <span class="mono">.sba.zip</span> drive export anywhere on this page. Trust decays to each fix's own time.</div>
        {msg && <div style="margin-top:6px">{msg}</div>}
      </div>
    </div>
  );
}

function fmtT(s: number): string {
  const m = Math.floor(s / 60), r = Math.floor(s % 60);
  return `${m}:${String(r).padStart(2, '0')}`;
}
