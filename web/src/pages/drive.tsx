// /drive: the Tier 1 warning screen (SPEC §5.2, §7.1 Tier 1 plain screen, §3.1 safety gestures).
// Start = one tap: unlock audio (synchronously, before any await) → wake lock → GPS watch → pack + clips into memory
// → "Warnings on. Offline pack ready." After Start nothing needs the network (F7): the pack and clips are in memory.
// Tier 1 only: no ring, no beeps, no Night/Fog modes, no exception states.
import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import type { CSSProperties } from 'preact';
import { controlsLocked, setStatus, useStatus } from '../lib/status';
import { chime, loadClips, mutedFor, play, resumeAudio, setMutedUntil, stopAll, unlockAudio, voiceLabel } from '../lib/audio';
import { LiveMap, type MapMark } from '../components/LiveMap';
import { cachedPack, fmtAge, isSimulated, loadPack, packAgeMs, type Pack } from '../lib/pack';
import { createWarner, fmtDistance, type Fix, type Screen, type Utterance, type Warner } from '../lib/warner';
import { gpsProblem, onGpsFix, startGps, stopGps, useGps } from '../lib/gps';
import { requestMotionPermission } from '../lib/sensors';
import { crash } from '../lib/crashsession';
import { recorder, useRecorder, type GpsFix } from '../lib/recorder';
import { StageTag } from '../components/StageTag';
import { PageHead, loadPrefs } from './ui';

const MUTE_MS = 60_000;     // SPEC §3.1: tap anywhere mutes for 60 s
const STOP_HOLD_MS = 2000;  // SPEC §3.1: 2 s long-press in a corner stops
const CORNER_PX = 96;

// Theme tokens (theme/themes.ts): the warning colour is the theme's breaker colour, quiet text its tertiary text.
const AMBER = 'var(--sba-breaker)';
const DIM = 'var(--sba-text-3)';

/** Play what the warner asked for. Shared by /drive and /demo. */
export function playUtterances(us: Utterance[]) {
  for (const u of us) {
    if (u.kind === 'chime') chime();
    else if (u.clipId) play(u.clipId, u.text);
  }
}

/** The plain Tier 1 screen. `fill` = full viewport (drive) or the parent box (demo). */
export function WarnScreen({ screen, fill = 'viewport' }: { screen: Screen | null; fill?: 'viewport' | 'box' }) {
  const H = fill === 'viewport' ? 'vh' : 'cqh';
  const W = fill === 'viewport' ? 'vw' : 'cqw';
  const wrap: CSSProperties = {
    background: 'var(--sba-bg)', color: AMBER, fontFamily: 'var(--sba-font-ui)', display: 'flex', flexDirection: 'column', alignItems: 'center',
    justifyContent: 'center', textAlign: 'center', width: '100%', height: '100%', overflow: 'hidden',
    fontFeatureSettings: '"tnum"', containerType: fill === 'box' ? 'size' : undefined,
  } as CSSProperties;
  if (!screen || screen.mode === 'nocourse') {
    return <div style={wrap}><div style={{ color: DIM, fontSize: `4${H}` }}>
      {screen ? 'Waiting for a GPS course (drive a few metres)' : 'Waiting for GPS'}
    </div></div>;
  }
  if (screen.mode === 'cruise') {
    return <div style={wrap}>
      <div style={{ color: DIM, fontSize: `14${H}`, fontWeight: 700, lineHeight: 1 }}>
        {screen.speedKmh == null ? '–' : Math.round(screen.speedKmh)}
      </div>
      <div style={{ color: DIM, fontSize: `3${H}` }}>km/h</div>
      <div style={{ color: DIM, fontSize: `4${H}`, marginTop: `4${H}` }}>
        {screen.next ? `Next: ${screen.next.label} ${fmtDistance(screen.next.distanceM)}` : 'No mapped breakers ahead'}
      </div>
    </div>;
  }
  if (screen.mode === 'passed') {
    return <div style={wrap}>
      <div style={{ color: DIM, fontSize: `5${H}` }}>Passed · scored after upload</div>
    </div>;
  }
  const slow = screen.advisedBig === 'SLOW';
  return <div style={wrap}>
    <div style={{ fontSize: slow ? `min(30${H}, 24${W})` : `30${H}`, fontWeight: 800, lineHeight: 1 }}>{screen.advisedBig}</div>
    <div style={{ fontSize: `4${H}`, opacity: 0.9 }}>{screen.advisedUnit === 'crawl' ? `${screen.advisedBig} · crawl` : screen.advisedUnit}</div>
    <div style={{ fontSize: `9${H}`, fontWeight: 700, marginTop: `2${H}` }}>
      {screen.mode === 'at' ? 'NOW' : `${screen.distanceM} m`}
    </div>
    <div style={{ fontSize: `min(5${H}, 7${W})`, fontWeight: 700, letterSpacing: '0.06em', marginTop: `1${H}`, whiteSpace: 'nowrap' }}>⌒ {screen.label}</div>
    {screen.stateWord && <div style={{ fontSize: `3.5${H}`, color: DIM }}>{screen.stateWord}</div>}
    <div style={{ fontSize: `3${H}`, color: DIM, marginTop: `2${H}` }}>
      you {screen.speedKmh == null ? '–' : Math.round(screen.speedKmh)} km/h
    </div>
  </div>;
}

type Phase = 'idle' | 'starting' | 'on' | 'nopack';


export function Drive() {
  const st = useStatus();
  const gpsBad = gpsProblem(useGps(), performance.now());
  const rec = useRecorder();
  const [phase, setPhase] = useState<Phase>('idle');
  const [screen, setScreen] = useState<Screen | null>(null);
  const [pack, setPack] = useState<Pack | null>(() => cachedPack());
  const warnMarks = useMemo<MapMark[]>(() => (pack?.hazards ?? []).filter((h) => h.t === 'breaker')
    .map((h) => ({ id: h.id, lat: h.lat, lon: h.lon, kind: 'breaker' as const, grade: h.sev === 1 || h.sev === 2 || h.sev === 3 ? h.sev : undefined, source: 'live' as const, t: 0 })), [pack]);
  const [note, setNote] = useState<string>('');
  const [, tick] = useState(0);
  const warner = useRef<Warner | null>(null);
  const gpsUnsub = useRef<(() => void) | null>(null);
  const started = useRef(false); // this page turned GPS + crash detection on (never touch a recording's)
  const lock = useRef<WakeLockSentinel | null>(null);
  const holdTimer = useRef<number | null>(null);
  const held = useRef(false);
  const phaseRef = useRef<Phase>('idle');
  const startGen = useRef(0); // bumped by stop(): a Start still loading after a stop must not switch warnings on
  phaseRef.current = phase;

  // re-acquire the wake lock when the page comes back; tick the mute countdown
  useEffect(() => {
    const onVis = () => { if (document.visibilityState === 'visible' && phaseRef.current !== 'idle') requestWakeLock(); };
    document.addEventListener('visibilitychange', onVis);
    const iv = window.setInterval(() => tick((n) => n + 1), 1000);
    return () => { document.removeEventListener('visibilitychange', onVis); clearInterval(iv); stop(); };
  }, []);

  function requestWakeLock() {
    const wl = (navigator as Navigator & { wakeLock?: WakeLock }).wakeLock;
    if (!wl) { setStatus({ wakeLock: 'unsupported' }); return; }
    wl.request('screen').then((s) => {
      lock.current = s;
      setStatus({ wakeLock: 'held' });
      s.addEventListener('release', () => setStatus({ wakeLock: 'lost' }));
    }).catch(() => setStatus({ wakeLock: 'lost' }));
  }

  function onGps(g: GpsFix) {
    // gps.ts already published speed + accuracy to the status store (and drops negative iOS speed/heading)
    const fix: Fix = { lat: g.lat, lon: g.lon, speed_mps: g.speed_mps, heading_deg: g.heading_deg, acc_m: g.acc_m, t_ms: g.t_epoch_ms || Date.now() };
    setNote((n) => (n.startsWith('GPS:') ? '' : n)); // a fix arrived: clear a transient GPS error
    const w = warner.current;
    if (!w) return;
    const r = w.onFix(fix);
    setScreen(r.screen);
    playUtterances(r.utterances);
  }

  function start() {
    unlockAudio(); // 1. synchronously, inside the tap, before any await (iOS)
    requestWakeLock(); // 2. no await before it
    started.current = true;
    void requestMotionPermission(); // 3. motion (iOS asks inside the tap) for crash detection
    if ('geolocation' in navigator) { // 4. the shared GPS watch (gps.ts), so the crash alert has a position too
      if (!gpsUnsub.current) gpsUnsub.current = onGpsFix(onGps);
      startGps();
    } else setNote('This browser has no GPS (geolocation).');
    crash.enable(loadPrefs().vehicle); // 5. crash detection while warnings run (CrashOverlay is mounted in App)
    setPhase('starting');
    const gen = ++startGen.current;
    void (async () => { // 4. pack + every clip into memory
      const lp = await loadPack();
      if (gen !== startGen.current) return; // stopped while loading
      if (!lp) { setPhase('nopack'); return; }
      setPack(lp.pack);
      const cl = await loadClips();
      if (gen !== startGen.current) return;
      warner.current = createWarner(lp.pack, { tClipS: cl.tClipS });
      if (lp.source === 'cache') setNote(`Using the cached pack (${lp.error ?? 'offline'}).`);
      setPhase('on');
      play('d_warnings_on');
    })();
  }

  function stop() {
    startGen.current++;
    gpsUnsub.current?.(); gpsUnsub.current = null;
    // Only undo what Start did, and never under a drive that /record or /live is recording (shared GPS watch + crash).
    const mine = started.current && !recorder.active;
    if (mine) { stopGps(); if (crash.enabled) crash.disable(); }
    started.current = false;
    warner.current = null;
    stopAll();
    lock.current?.release().catch(() => {});
    lock.current = null;
    setScreen(null);
    if (mine) setStatus({ speedKmh: null, gpsAccM: null }); // no GPS watch while idle: a stale speed would keep the F10 lock on
    setPhase('idle');
  }

  // Passenger gestures, the only ones left while moving (SPEC §3.1): tap = mute 60 s; 2 s hold in a corner = stop.
  function onDown(e: { clientX: number; clientY: number }) {
    held.current = false;
    const x = e.clientX, y = e.clientY, w = window.innerWidth, h = window.innerHeight;
    const corner = (x < CORNER_PX || x > w - CORNER_PX) && (y < CORNER_PX || y > h - CORNER_PX);
    if (corner) holdTimer.current = window.setTimeout(() => { held.current = true; stop(); }, STOP_HOLD_MS);
  }
  function onUp() {
    resumeAudio(); // a user gesture: re-arm audio if iOS suspended it
    if (holdTimer.current != null) { clearTimeout(holdTimer.current); holdTimer.current = null; }
    if (held.current) return;
    setMutedUntil(Date.now() + MUTE_MS);
    tick((n) => n + 1);
  }

  const locked = controlsLocked(st);
  const muted = mutedFor();
  const strip = [
    st.online ? 'ONLINE' : 'OFFLINE',
    st.gpsAccM == null ? 'GPS –' : `GPS ±${Math.round(st.gpsAccM)}m`,
    pack ? `pack ${pack.hazards.length} hazards` : 'no pack',
    voiceLabel(),
    ...(pack && isSimulated(pack) ? ['SIMULATED pack'] : []),
    ...(muted > 0 ? [`MUTED ${Math.ceil(muted / 1000)} s`] : []),
  ].join(' · ');

  if ((phase === 'idle' || phase === 'nopack') && rec.active) {
    return (
      <main class="app" data-testid="warn-busy"><PageHead back="/" title="Warn" />
        <div class="app-card">A drive is recording. Stop it on its own screen first: <a href={rec.drive?.stage === 'map' ? '/live' : '/record'}>back to the drive</a>.</div></main>
    );
  }
  if (phase === 'idle' || phase === 'nopack') {
    return (
      <main class="app" data-testid="warn-setup">
        <PageHead back={locked ? undefined : '/'} title="Warn" sub={<><StageTag stage="warn" /><span>Spoken warnings before each mapped breaker</span></>} />
        <div class="app-card">
          <p style="margin-top:0">Set this up before you drive. While moving, it only talks. A passenger handles muting:
            tap anywhere to mute for 60 s; hold a corner for 2 s to stop. Crash detection is on while warnings run.</p>
          <p class="app-note" style="margin-bottom:0">Advice from past passes, not a safety limit. Obey road signs and conditions.</p>
        </div>
        <div class="app-card" data-testid="warn-pack">
          {pack
            ? <>Cached hazard pack: <b>{pack.hazards.length}</b> hazards · {fmtAge(packAgeMs(pack))}{isSimulated(pack) && <> · <span class="label-sim">SIMULATED</span></>}</>
            : 'No pack on this phone yet: Start fetches it (needs the network once).'}
        </div>
        {phase === 'nopack' && <div class="app-card app-err">No hazard pack: the server is not reachable and none is cached. Connect once and try again.</div>}
        {note && <p class="app-note">{note}</p>}
        <button type="button" class="app-btn app-btn--primary app-btn--wide app-btn--big" disabled={locked} onClick={start} data-testid="warn-start">Start warnings</button>
        {locked && <p class="app-note">Controls are locked above 10 km/h.</p>}
      </main>
    );
  }

  return (
    <div
      style="position:fixed;inset:0;background:var(--sba-bg);font-family:var(--sba-font-ui);touch-action:none;user-select:none;-webkit-user-select:none"
      onPointerDown={onDown}
      onPointerUp={onUp}
      onPointerCancel={() => { if (holdTimer.current != null) clearTimeout(holdTimer.current); }}
      onContextMenu={(e) => e.preventDefault()}
    >
      <div style={`position:absolute;top:0;left:0;right:0;padding:6px 10px;font-size:13px;color:${DIM};text-align:center;z-index:1`}>
        {strip}
      </div>
      {gpsBad && phase !== 'starting' && (
        <div data-testid="gps-problem" style="position:absolute;top:30px;left:10px;right:10px;z-index:2;padding:10px 12px;border-radius:10px;background:#b3261e;color:#fff;font-size:15px;font-weight:600;line-height:1.3">
          {gpsBad.text}
        </div>
      )}
      {phase === 'starting'
        ? <div style={`display:flex;height:100%;align-items:center;justify-content:center;color:${DIM};font-size:4vh`}>
            Loading the pack and clips…
          </div>
        : <div style="position:absolute;inset:0;display:flex;flex-direction:column">
            {/* owner 2026-12-19: the map with the recorded breakers on top, the warning below */}
            <div style="flex:1 1 50%;min-height:0;position:relative" data-testid="warn-map">
              <LiveMap marks={warnMarks} showRecenter={false} freshMs={0} />
            </div>
            <div style="flex:1 1 50%;min-height:0;position:relative"><WarnScreen screen={screen} fill="box" /></div>
          </div>}
      {note && <div style={`position:absolute;bottom:28px;left:0;right:0;text-align:center;color:${DIM};font-size:12px`}>{note}</div>}
      <div style={`position:absolute;bottom:6px;left:0;right:0;text-align:center;color:var(--sba-text-3);font-size:11px`}>
        tap = mute 60 s · hold a corner 2 s = stop
      </div>
    </div>
  );
}
