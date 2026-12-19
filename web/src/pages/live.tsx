// /live: the MAP stage. The live detector on a full-screen themed map while the drive records (stage "map").
// Start = one tap, synchronously inside the click like /record: motion permission -> wake lock -> GPS watch ->
// recorder.start -> live feed -> crash detection. Notable live events (breakers) pop a toast and are spoken when Speak
// is on (livesession speaks them); every other event is a silent mark. Hold 2 s to stop; after Stop the summary and the
// auto-upload state (uploader.autoUploadOnStop runs from recorder.stop()).
import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import { useTheme } from '../theme/theme';
import { THEMES } from '../theme/themes';
import { LiveMap, type MapMark } from '../components/LiveMap';
import { HazardToast, type HazardPop } from '../components/HazardToast';
import { SpeedReadout } from '../components/SpeedReadout';
import { HoldButton } from '../components/HoldButton';
import { SpeakToggle } from '../components/SpeakToggle';
import { HazardIcon } from '../components/icons';
import { controlsLocked, useStatus } from '../lib/status';
import { recorder, useRecorder } from '../lib/recorder';
import { motionNeedsPermission, motionSupported, requestMotionPermission, type MotionPermission } from '../lib/sensors';
import { gpsProblem, gpsState, gpsSupported, startGps, stopGps, useGps } from '../lib/gps';
import { NO_WAKELOCK_FIX, releaseWakeLock, requestWakeLock } from '../lib/wakelock';
import { live, useLive } from '../lib/livesession';
import { crash } from '../lib/crashsession';
import { hazardKindOf } from '../lib/marks';
import { stateLabel, useUploadState } from '../lib/uploader';
import type { DriveRec } from '../lib/idb';
import type { LiveEvent } from '../lib/live';
import { PageHead, StatusBar, VehiclePicker, usePrefs } from './ui';
import { useAuth } from '../lib/auth';

// Survives route changes (the recorder is a singleton).
const session = { summary: null as DriveRec | null, epoch: new Map<number, number>() };

/** Epoch ms of a live event (t_mono_ms is performance.now() time), fixed the first time it is seen. */
function evEpoch(ev: LiveEvent): number {
  let e = session.epoch.get(ev.id);
  if (e == null) { e = Math.round(Date.now() - (performance.now() - ev.t_mono_ms)); session.epoch.set(ev.id, e); }
  return e;
}

function UploadLine({ id }: { id: string }) {
  const rec = useUploadState(id);
  const s = rec?.phase === 'processed' ? 'processed' : rec?.phase === 'failed' ? 'failed' : 'busy';
  return (
    <div class="app-upload" data-s={s} data-testid="upload-state">
      <i aria-hidden="true" />{rec ? stateLabel(rec) : 'Saved on this phone. Upload starts when you are logged in and online.'}
    </div>
  );
}

function Summary({ rec, onNew }: { rec: DriveRec; onNew: () => void }) {
  const { admin } = useAuth();
  const s = rec.summary;
  const n = rec.drive.client_log?.filter((l) => l.type === 'live_event').length ?? 0;
  return (
    <main class="app" data-testid="summary">
      <PageHead back="/" title="Drive saved" sub={<span class="mono" style="font-size:13px">{rec.drive_id}</span>} />
      <div class="app-sumgrid">
        <div><b>{s ? s.minutes.toFixed(1) : '—'}</b><span>minutes</span></div>
        <div><b>{s ? s.km.toFixed(2) : '—'}</b><span>km</span></div>
        <div><b>{n}</b><span>live events</span></div>
      </div>
      <UploadLine id={rec.drive_id} />
      <div class="app-links">
        <button type="button" class="app-btn app-btn--primary" onClick={onNew} data-testid="live-new">New live drive</button>
        {admin && <a class="app-btn" href={`/drives/${encodeURIComponent(rec.drive_id)}`}>Open the drive</a>}
        <a class="app-btn" href="/">Home</a>
      </div>
    </main>
  );
}

export function LivePage() {
  const t = useTheme();
  const def = THEMES[t];
  const st = useStatus();
  const gpsBad = gpsProblem(useGps(), performance.now());
  const rec = useRecorder();
  const lv = useLive();
  const locked = controlsLocked(st);
  const [prefs, setPrefs] = usePrefs();
  const [summary, setSummary] = useState<DriveRec | null>(session.summary);
  const [permission, setPermission] = useState<MotionPermission | null>(null);
  const [pop, setPop] = useState<HazardPop | null>(null);
  const [speak, setSpeak] = useState(live.speak);
  const lastPopped = useRef<number>(-1);

  // a drive started on /record (survey) is not ours: send the user back there instead of stopping it from here
  const foreign = rec.active && rec.drive?.stage !== 'map';

  // newest notable event -> toast (speech comes from livesession when Speak is on)
  const newest = lv.events[0];
  useEffect(() => {
    if (!newest || !rec.active || newest.id === lastPopped.current) return;
    lastPopped.current = newest.id;
    const kind = hazardKindOf(newest.kind);
    if (!newest.notable || !kind) return;
    const parts = [`severity ${newest.grade}`, newest.speed_kmh != null ? `${Math.round(newest.speed_kmh)} km/h` : null].filter(Boolean);
    setPop({ id: newest.id, kind, title: def.hazardNames[kind], detail: parts.join(' · '), grade: newest.grade });
  }, [newest?.id]);

  const marks = useMemo<MapMark[]>(() => lv.events.flatMap((ev) => {
    const kind = hazardKindOf(ev.kind);
    // owner 2026-12-19: the map marks only breakers and potholes; small bumps and rough patches (~9 a minute on a car
    // drive) buried them. They still count in the totals and are recorded in the drive.
    if (!kind || (kind !== 'breaker' && kind !== 'pothole') || ev.lat == null || ev.lon == null) return [];
    return [{ id: `v${ev.id}`, lat: ev.lat, lon: ev.lon, kind, grade: ev.grade, source: 'live' as const, t: evEpoch(ev) }];
  }), [lv.events.length, newest?.id]);

  const counts = { breaker: 0, pothole: 0, bump: 0, rough: 0 };
  for (const ev of lv.events) { const k = hazardKindOf(ev.kind); if (k) counts[k]++; }

  const onStart = () => {
    if (recorder.active || controlsLocked()) return;
    // --- synchronous, inside the gesture, before any await (iOS) ---
    const pMotion = requestMotionPermission();
    const pWake = requestWakeLock();
    startGps();
    recorder.start({ ...prefs, stage: 'map' });
    live.start(prefs.vehicle, prefs.mount);
    if (live.calib) recorder.addMarker('calibration', { ...live.calib, reused: true });
    crash.enable(prefs.vehicle);
    if (live.speak) live.setSpeak(true); // re-prime speech inside this tap
    // --- after the gesture ---
    session.summary = null; setSummary(null);
    session.epoch.clear(); lastPopped.current = -1;
    recorder.log('start', { page: 'live', motion_supported: motionSupported(), motion_needs_permission: motionNeedsPermission(), gps_supported: gpsSupported(), ua: navigator.userAgent });
    pMotion.then((r) => { setPermission(r); recorder.log('motion_permission', { result: r }); });
    pWake.then((r) => recorder.log('wake_lock_request', { result: r }));
    try { navigator.storage?.persist?.().then((r) => recorder.log('storage_persist', { granted: r }), () => {}); } catch { /* old browser */ }
  };

  const onStop = async () => {
    if (!recorder.active || recorder.stopping) return;
    live.stop();
    crash.disable();
    const out = await recorder.stop();
    stopGps();
    await releaseWakeLock();
    setPop(null);
    if (out) { session.summary = out; setSummary(out); }
  };

  const toggleSpeak = () => { const on = !speak; setSpeak(on); live.setSpeak(on); };

  if (foreign) {
    return (
      <main class="app"><PageHead back="/" title="Live map" />
        <div class="app-card">A survey drive is recording. Stop it on the <a href="/record">Survey screen</a> first.</div></main>
    );
  }

  // ---------- setup / summary ----------
  if (!rec.active) {
    if (rec.stopping) return <main class="app"><PageHead title="Saving the drive…" /><p class="app-note">Don't leave this page.</p></main>;
    if (summary) return <Summary rec={summary} onNew={() => { session.summary = null; setSummary(null); }} />;
    return (
      <main class="app" data-testid="live-setup">
        <PageHead back="/" title="Live map" sub="The detector marks speed breakers and potholes on the map as you drive. Breakers pop up and can be spoken." />
        <VehiclePicker prefs={prefs} setPrefs={setPrefs} disabled={locked} />
        {!window.isSecureContext && <p class="app-err">Not a secure page: open the https:// link. Motion data needs HTTPS.</p>}
        {!motionSupported() && <p class="app-err">This browser has no motion sensors.</p>}
        <button type="button" class="app-btn app-btn--primary app-btn--wide app-btn--big" disabled={locked} onClick={onStart} data-testid="start">Start live map</button>
        <p class="app-note">One tap asks for motion, keeps the screen on, starts GPS, records the drive and turns on crash detection.
          {locked && ' Controls are locked above 10 km/h.'}</p>
      </main>
    );
  }

  // ---------- running ----------
  const noMotion = rec.samples === 0 && performance.now() - rec.startedMono > 3000;
  const denied = (permission === 'denied' || permission === 'error' || permission === 'unsupported') && rec.samples === 0;
  const pad = t === 'cockpit' ? { top: 40, bottom: 0 } : t === 'vivid' ? { top: 250, bottom: 250 } : { top: 356, bottom: 0 };
  return (
    <div class="scr" data-theme={t} data-testid="live-running">
      <LiveMap marks={marks} padding={pad} />
      {t === 'cockpit' && <><div class="scr-vig-top" /><div class="scr-vig-bottom" /></>}
      <StatusBar stage="map" startedMono={rec.startedMono} />
      <div class="scr-top">
      <div class="scr-banners">
        {denied && <div class="scr-banner">Motion access is off for this site. Reopen the link and allow it.</div>}
        {!denied && noMotion && <div class="scr-banner" data-testid="no-motion">No motion data is arriving.</div>}
        {gpsBad && <div class="scr-banner" data-testid={gpsBad.kind === 'denied' ? 'gps-denied' : 'gps-problem'}>{gpsBad.text}</div>}
        {rec.lastError && <div class="scr-banner">Saving problem: {rec.lastError}</div>}
        {(st.wakeLock === 'unsupported' || st.wakeLock === 'lost') && <div class="scr-banner warn" title={NO_WAKELOCK_FIX}>Screen may sleep</div>}
      </div>
      <div data-testid="live-toast"><HazardToast pop={pop} /></div>
      </div>
      {t === 'cockpit' && (
        <div class="scr-cluster">
          <div class="scr-flank">
            <span class="scr-flank__label">Breakers</span>
            <span class="scr-count"><HazardIcon kind="breaker" size={26} /><b data-testid="live-n-breaker">{counts.breaker}</b></span>
          </div>
          <SpeedReadout />
          <div class="scr-flank right">
            <span class="scr-flank__label">Other</span>
            {/* draft 1: the second class is violet, never the breaker amber */}
            <span class="scr-count scr-count--other"><HazardIcon kind="pothole" size={26} /><b>{counts.bump + counts.pothole + counts.rough}</b></span>
          </div>
        </div>
      )}
      {t === 'sign' && (
        <>
          <div class="scr-disc"><SpeedReadout /></div>
          <div class="scr-signcount">
            <span><HazardIcon kind="breaker" size={34} variant="filled" /><b data-testid="live-n-breaker">{counts.breaker}</b></span>
            <span><HazardIcon kind="bump" size={34} variant="filled" />{counts.bump + counts.pothole + counts.rough}</span>
          </div>
        </>
      )}
      <div class="scr-controls">
        {t === 'vivid' && (
          <div class="scr-sheet-top">
            <SpeedReadout />
            <ul class="scr-tally">
              <li><HazardIcon kind="breaker" size={28} /><b data-testid="live-n-breaker">{counts.breaker}</b>breakers</li>
              <li><HazardIcon kind="pothole" size={28} /><b>{counts.pothole}</b>potholes</li>
              <li><HazardIcon kind="bump" size={28} /><b>{counts.bump + counts.rough}</b>bumps</li>
            </ul>
          </div>
        )}
        <div class="scr-controls__row">
          {t !== 'vivid' && <SpeakToggle on={speak} onToggle={toggleSpeak} />}
          <div data-testid="stop" style="flex:1;display:flex"><HoldButton onHold={() => void onStop()} disabled={rec.stopping} /></div>
          {t === 'vivid' && <SpeakToggle on={speak} onToggle={toggleSpeak} />}
        </div>
      </div>
    </div>
  );
}
