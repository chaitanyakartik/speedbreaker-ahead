// /record (SPEC §5.1, §6.3). The passenger records a drive.
// One Start tap runs, synchronously inside the click handler: motion permission -> (audio unlock: the warner's) ->
// wake lock -> geolocation watch, then the recorder starts at once. IMU is recorded even with no GPS fix.
// Above 10 km/h (SPEC §3.1) only the label pad and the Stop long-press work.
import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import { controlsLocked, useStatus } from '../lib/status';
import { recorder, useRecorder, type LabelType } from '../lib/recorder';
import { listDrives, type DriveRec } from '../lib/idb';
import { motionNeedsPermission, motionSupported, peakAbsA, requestMotionPermission, useMotion, type MotionPermission } from '../lib/sensors';
import { gpsErrorText, gpsProblem, gpsState, gpsSupported, startGps, stopGps, useGps } from '../lib/gps';
import { NO_WAKELOCK_FIX, releaseWakeLock, requestWakeLock } from '../lib/wakelock';
import { ExportPanel, UploadPanel, fmtBytes, fmtDur } from './drives';
import { live, useLive } from '../lib/livesession';
import { CalibratePanel, LiveFeed, LiveLast } from './livefeed';
import { useTheme } from '../theme/theme';
import { LiveMap, type MapMark } from '../components/LiveMap';
import { SpeedReadout } from '../components/SpeedReadout';
import { HoldButton } from '../components/HoldButton';
import { HazardIcon, UiIcon } from '../components/icons';
import { hazardKindOf, labelKindOf } from '../lib/marks';
import { PageHead, StatusBar, VehiclePicker, usePrefs, useTick, type Prefs } from './ui';

const SYNC_AUTO_MS = 8000; // the sync prompt closes itself, so it can never block under the speed lock

type Prompt = null | 'dashcam' | 'tap-start' | 'tap-stop';

// Survives route changes (the recorder is a singleton; so is what the page asked about the dashcam).
const session = { dashcam: false, summary: null as DriveRec | null, permission: null as MotionPermission | null };

function SyncTapPrompt({ phase, onClose }: { phase: 'start' | 'stop'; onClose: (peak: number | null) => void }) {
  const [t0] = useState(() => performance.now());
  const [, tick] = useState(0);
  const closed = useRef(false);
  const close = () => {
    if (closed.current) return;
    closed.current = true;
    onClose(peakAbsA(60_000, t0));
  };
  useEffect(() => {
    const id = setInterval(() => tick((n) => n + 1), 200);
    const auto = setTimeout(close, SYNC_AUTO_MS);
    return () => { clearInterval(id); clearTimeout(auto); };
  }, []);
  const left = Math.max(0, Math.ceil((SYNC_AUTO_MS - (performance.now() - t0)) / 1000));
  const peak2 = peakAbsA(2000, t0);
  const peakAll = peakAbsA(60_000, t0);
  return (
    <div class="overlay" role="dialog" aria-label="Sync tap">
      <div class="card prompt">
        <p class="dim">{phase === 'start' ? 'Sync mark 1 of 2' : 'Sync mark 2 of 2'}</p>
        <h2>Tap the dashboard twice, firmly</h2>
        <p class="tapnow">Tap twice now</p>
        <p class="mono" style="font-size:22px" data-testid="peak">
          peak {peak2 != null ? peak2.toFixed(1) : '—'} m/s² <span class="dim small">(last 2 s)</span>
        </p>
        <p class="dim small">max since prompt {peakAll != null ? `${peakAll.toFixed(1)} m/s²` : '—'} · closes in {left} s</p>
        {/* A prompt, not a setting: always tappable so it never sticks under the speed lock. */}
        <button type="button" class="primary bigbtn" onClick={close} data-testid="sync-done">Done</button>
      </div>
    </div>
  );
}

function Summary({ rec, onNew }: { rec: DriveRec; onNew: () => void }) {
  const s = rec.summary;
  const locked = controlsLocked(useStatus());
  return (
    <div class="app-card" data-testid="summary">
      <h2 class="app-h2" style="margin-top:0">Drive saved on this phone</h2>
      {s ? (
        <div class="sumgrid">
          <div><b>{s.minutes.toFixed(1)}</b><span>minutes</span></div>
          <div><b>{s.km.toFixed(2)}</b><span>km</span></div>
          <div><b data-testid="sum-hz">{s.hz != null ? s.hz.toFixed(1) : '—'}</b><span>measured Hz</span></div>
          <div><b>{s.samples}</b><span>samples</span></div>
          <div><b>{s.gps_fixes}</b><span>GPS fixes</span></div>
          <div><b>{s.labels}</b><span>labels</span></div>
        </div>
      ) : <p>Summary unavailable.</p>}
      {s && (
        <p class="dim small">
          {s.chunks} chunks · {fmtBytes(rec.bytes)} ·{' '}
          {rec.drive.privacy_trim_m > 0
            ? `GPS trimmed near start and end: ${s.gps_trimmed} of ${s.gps_fixes} fixes`
            : 'Start on test route: no GPS trim'}
        </p>
      )}
      {s && s.samples === 0 && <p class="err">No motion samples were recorded. Use Sensor Logger for the next drive.</p>}
      <div class="mono dim small" style="word-break:break-all">{rec.drive_id}</div>
      <ExportPanel driveId={rec.drive_id} disabled={locked} />
      <UploadPanel driveId={rec.drive_id} disabled={locked} showState />
      <div class="row" style="margin-top:12px">
        <button type="button" class="app-btn app-btn--primary" disabled={locked} onClick={onNew}>New survey</button>
        <a class="app-btn" href={`/drives/${encodeURIComponent(rec.drive_id)}`}>Open the drive</a>
        <a class="app-btn" href="/">Home</a>
      </div>
    </div>
  );
}

export function Record() {
  const t = useTheme();
  const st = useStatus();
  const rec = useRecorder();
  const motion = useMotion();
  const gps = useGps();
  const lv = useLive();
  const locked = controlsLocked(st);
  const [prefs, setPrefs] = usePrefs();
  const [prompt, setPrompt] = useState<Prompt>(null);
  const [summary, setSummary] = useState<DriveRec | null>(session.summary);
  const [permission, setPermission] = useState<MotionPermission | null>(session.permission);
  const [interrupted, setInterrupted] = useState(0);
  const [flash, setFlash] = useState<string | null>(null);
  const [gapHidden, setGapHidden] = useState<number | null>(null);
  const flashTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (!recorder.active) listDrives().then((ds) => setInterrupted(ds.filter((d) => d.local_state === 'recording').length), () => {});
  }, [rec.active]);

  // Moving while the dashcam question is up: skip it (no controls above 10 km/h), and say so in the log.
  useEffect(() => {
    if (locked && prompt === 'dashcam') { recorder.log('dashcam_question_skipped', { reason: 'moving' }); setPrompt(null); }
  }, [locked, prompt]);

  const onStart = () => {
    if (recorder.active || controlsLocked()) return;
    // --- synchronous, inside the gesture, before any await (iOS) ---
    const pMotion = requestMotionPermission();          // 1. motion permission (iOS) / listener (Android)
    // 2. audio unlock belongs to the warner (/drive); /record plays no sound.
    const pWake = requestWakeLock();                    // 3. wake lock
    startGps();                                         // 4. geolocation watch
    recorder.start({ ...prefs, stage: 'survey' });      // the drive exists and samples are captured from now
    live.start(prefs.vehicle, prefs.mount);              // live feed (additive; never changes what is stored)
    if (live.calib) recorder.addMarker('calibration', { ...live.calib, reused: true });
    // --- after the gesture ---
    session.summary = null; setSummary(null);
    session.dashcam = false;
    recorder.log('start', { page: 'record', motion_supported: motionSupported(), motion_needs_permission: motionNeedsPermission(), gps_supported: gpsSupported(), ua: navigator.userAgent });
    pMotion.then((r) => { session.permission = r; setPermission(r); recorder.log('motion_permission', { result: r }); });
    pWake.then((r) => recorder.log('wake_lock_request', { result: r }));
    try { navigator.storage?.persist?.().then((r) => recorder.log('storage_persist', { granted: r }), () => {}); } catch { /* old browser */ }
    setPrompt('dashcam');
  };

  const onDashcam = (yes: boolean) => {
    session.dashcam = yes;
    recorder.log('dashcam', { rolling: yes });
    if (yes) { live.quiet = 'sync'; recorder.addMarker('sync_tap', { phase: 'start' }); setPrompt('tap-start'); } else setPrompt(null);
  };

  const finishStop = async () => {
    setPrompt(null);
    live.quiet = null;
    live.stop();
    const out = await recorder.stop();
    stopGps();
    await releaseWakeLock();
    if (out) { session.summary = out; setSummary(out); }
  };

  const onStop = () => {
    if (!recorder.active || recorder.stopping || prompt === 'tap-stop') return;
    const open = roadState(recorder.drive?.passenger_labels ?? []);
    if (open) recorder.addLabel('road_end');
    recorder.log('stop_pressed');
    if (session.dashcam) { live.quiet = 'sync'; recorder.addMarker('sync_tap', { phase: 'stop' }); setPrompt('tap-stop'); }
    else void finishStop();
  };

  const onSyncClose = (phase: 'start' | 'stop') => (peak: number | null) => {
    recorder.updateLastMarker({ peak_abs_a_mps2: peak != null ? Math.round(peak * 100) / 100 : null });
    if (phase === 'stop') void finishStop(); else { setTimeout(() => { if (live.quiet === 'sync') live.quiet = null; }, 1500); setPrompt(null); }
  };

  const showFlash = (txt: string) => {
    setFlash(txt);
    if (flashTimer.current) clearTimeout(flashTimer.current);
    flashTimer.current = setTimeout(() => setFlash(null), 1500);
  };
  const label = (type: LabelType, value?: number) => {
    // the tap's position: the last GPS fix if it is under 5 s old (else none; the server fills it from the track)
    const last = gpsState.last;
    const pos = last && performance.now() - last.t_recv_mono_ms < 5000 ? { lat: last.lat, lon: last.lon } : null;
    recorder.addLabel(type, value, pos);
    showFlash(`${labelText(type, value)} ✓`);
    try { navigator.vibrate?.(30); } catch { /* iOS has none */ }
  };
  const undo = () => {
    const l = recorder.undoLabel();
    showFlash(l ? `Undone: ${labelText(l.type, l.value)}` : 'Nothing to undo');
  };

  const labels = rec.drive?.passenger_labels ?? [];
  const driveT0 = rec.drive?.started_at ?? Date.now();
  const marks = useMemo<MapMark[]>(() => {
    const out: MapMark[] = [];
    labels.forEach((l, i) => {
      const kind = labelKindOf(l.type);
      if (kind && l.lat != null && l.lon != null) out.push({ id: `l${i}`, lat: l.lat, lon: l.lon, kind, source: 'label', t: Math.round(driveT0 + l.t_mono_ms - rec.startedMono) });
    });
    for (const ev of lv.events) {
      const kind = hazardKindOf(ev.kind);
      if (kind && ev.lat != null && ev.lon != null) out.push({ id: `v${ev.id}`, lat: ev.lat, lon: ev.lon, kind, grade: ev.grade, source: 'live', t: Math.round(driveT0 + ev.t_mono_ms - rec.startedMono) });
    }
    return out;
  }, [labels.length, labels[labels.length - 1], lv.events[0]?.id, lv.events.length]);

  // a live-map drive is recording: send the user back to /live instead of showing the survey pad on it
  if (rec.active && rec.drive?.stage === 'map') {
    return <main class="app record"><PageHead back="/" title="Survey" />
      <div class="app-card">A live-map drive is recording. Stop it on the <a href="/live">Live map</a> first.</div></main>;
  }

  // ---------- setup / summary ----------
  if (!rec.active) {
    return (
      <main class="app record" data-testid="record-setup">
        <PageHead back={rec.stopping ? undefined : '/'} title="Survey" sub="A passenger labels the road while the phone records motion and GPS." />
        {rec.stopping && <p class="app-card">Saving the drive… don't leave this page.</p>}
        {summary && <Summary rec={summary} onNew={() => { session.summary = null; setSummary(null); }} />}
        {rec.lastError && <p class="app-err">Storage problem: {rec.lastError}</p>}
        {!summary && !rec.stopping && (
          <>
            {interrupted > 0 && (
              <p class="app-card">{interrupted} interrupted drive{interrupted > 1 ? 's' : ''} on this phone. <a href="/drives">Finalise and export them</a>.</p>
            )}
            <VehiclePicker prefs={prefs} setPrefs={setPrefs} disabled={locked} />
            <div class="app-card">
              <label class="toggle" style="margin-top:0">
                <input type="checkbox" checked={prefs.trimGps} disabled={locked}
                  onChange={(e) => { const trimGps = (e.target as HTMLInputElement).checked; setPrefs({ trimGps, startOnRoute: !trimGps }); }} />
                <span>Hide GPS near start and end <span class="dim small">(privacy, off for testing)</span></span>
              </label>
              {prefs.trimGps && <p class="dim small">GPS within 300 m of where the drive starts and ends is removed at Stop.</p>}
            </div>
            <PreStartCalibrate prefs={prefs} />
            {!window.isSecureContext && <p class="app-err">Not a secure page: open the https:// link. Motion data needs HTTPS.</p>}
            {!motionSupported() && <p class="app-err">This browser has no motion sensors. Record with Sensor Logger instead.</p>}
            <button type="button" class="app-btn app-btn--primary app-btn--wide app-btn--big start" disabled={locked} onClick={onStart} data-testid="start">Start survey</button>
            <p class="app-note">One tap asks for motion, keeps the screen on and starts GPS. Check first on <a href="/check">Pre-flight</a>.</p>
          </>
        )}
      </main>
    );
  }

  // ---------- recording ----------
  const elapsed = performance.now() - rec.startedMono;
  const hz = motion.hz;
  const noMotion = rec.samples === 0 && elapsed > 3000;
  const motionDenied = (permission === 'denied' || permission === 'error' || permission === 'unsupported') && rec.samples === 0;
  const fixAge = gps.last ? (performance.now() - gps.last.t_recv_mono_ms) / 1000 : null;
  const gpsBad = gpsProblem(gps, performance.now());
  const gpsCls = st.gpsAccM == null || (fixAge != null && fixAge > 5) ? 'bad' : st.gpsAccM > 30 ? 'bad' : st.gpsAccM > 20 ? 'warn' : 'ok';
  const gapS = rec.lastGap ? Math.round(rec.lastGap.gap_ms / 1000) : 0;
  const showGap = rec.lastGap && gapHidden !== rec.lastGap.at_epoch_ms;
  return (
    <div class="record recording" data-theme={t}>
      {prompt === 'dashcam' && (
        <div class="overlay" role="dialog" aria-label="Dashcam">
          <div class="card prompt">
            <h2>Dashcam rolling?</h2>
            <p class="dim">Start the dashcam first, then tap Yes for the sync taps.</p>
            <div class="row">
              <button type="button" class="primary bigbtn" onClick={() => onDashcam(true)} data-testid="dashcam-yes">Yes</button>
              <button type="button" class="bigbtn" onClick={() => onDashcam(false)} data-testid="dashcam-no">No dashcam</button>
            </div>
            <p class="dim small">Recording has already started.</p>
          </div>
        </div>
      )}
      {prompt === 'tap-start' && <SyncTapPrompt phase="start" onClose={onSyncClose('start')} />}
      {prompt === 'tap-stop' && <SyncTapPrompt phase="stop" onClose={onSyncClose('stop')} />}

      <section class="svy" data-theme={t} data-testid="survey-screen">
        <StatusBar stage="survey" startedMono={rec.startedMono} />
        <div class="svy-map">
          <LiveMap marks={marks} headingUp={t !== 'sign'} pitch={0} zoom={16.4} padding={{ top: 110 }} />
          <div class="svy-speed"><SpeedReadout compact /></div>
          <div class="svy-legend">
            <span><HazardIcon kind="breaker" size={t === 'sign' ? 22 : 16} variant="hollow" />Your taps</span>
            <span><HazardIcon kind="breaker" size={t === 'sign' ? 22 : 16} variant="filled" />Detector</span>
          </div>
          <div class="svy-banners">
            {motionDenied && <p class="banner bad">Motion access is off for this site. Close the tab, reopen the link and allow.</p>}
            {!motionDenied && noMotion && permission === null && motionNeedsPermission() && <p class="banner warn">Waiting for motion permission… tap Allow.</p>}
            {!motionDenied && noMotion && !(permission === null && motionNeedsPermission()) && (
              <p class="banner bad" data-testid="no-motion">No motion data is arriving. Stop, reload and Start again.</p>
            )}
            {showGap && (
              <p class="banner bad" data-testid="gap" onClick={() => { if (!controlsLocked()) setGapHidden(rec.lastGap!.at_epoch_ms); }}>
                Recording paused {gapS} s (screen off or app switched). Keep this page open.
              </p>
            )}
            {gpsBad && <p class="banner bad" data-testid={gpsBad.kind === 'denied' ? 'gps-denied' : 'gps-problem'}>{gpsBad.text}</p>}
            {rec.lastError && <p class="banner bad">Saving problem: {rec.lastError}</p>}
            {(st.wakeLock === 'unsupported' || st.wakeLock === 'lost') && <p class="banner warn" title={NO_WAKELOCK_FIX}>Screen may sleep</p>}
          </div>
          {flash && <div class="svy-flash" aria-live="polite" data-testid="pad-flash">{flash}</div>}
        </div>
        <LabelPad labels={labels} onLabel={label} onUndo={undo} onStop={onStop} stopping={rec.stopping} />
      </section>

      <div class="svy-more">
        <div class="chips" data-testid="chips">
          <span class="chip dim">raw interval {motion.intervalRaw != null ? motion.intervalRaw : '—'}</span>
          <span class={`chip ${gpsCls}`}>{gps.error && !gps.last ? gpsErrorText(gps.error) : st.gpsAccM != null ? `GPS ±${st.gpsAccM} m` : 'Waiting for GPS'}</span>
          <span class="chip">{gps.last?.heading_deg != null ? `${gps.last.heading_deg.toFixed(0)}°` : 'heading —'}</span>
          <span class="chip" data-testid="chip-chunks">{rec.savedChunks} chunks saved</span>
          <span class="chip dim" data-testid="chip-samples">{rec.samples} samples · {rec.gpsFixes} fixes</span>
          {hz != null && hz < 25 && <span class="chip bad">Rate below 25 Hz</span>}
          {locked && <span class="chip warn">Moving: pad and Stop only</span>}
          {st.online ? null : <span class="chip">Saving on phone</span>}
        </div>
        <LiveLast />
        <LiveFeed />
        <CalibratePanel compact />
        <p class="dim small mono" style="word-break:break-all">{rec.drive?.drive_id}</p>
      </div>
    </div>
  );
}

/** Calibrate before Start: asks for motion + GPS inside the tap (iOS), then runs the flat-road window. */
function PreStartCalibrate({ prefs }: { prefs: Prefs }) {
  const [armed, setArmed] = useState(false);
  useEffect(() => { live.configure(prefs.vehicle, prefs.mount); }, [prefs.vehicle, prefs.mount]);
  if (!armed) {
    return (
      <div class="card">
        <h3 style="margin-top:0">Flat-road calibration <span class="dim small">(optional, can also be done while recording)</span></h3>
        <p class="dim small">Drive 10–20 s on a smooth flat stretch at 20–40 km/h. It learns this phone's mount angle and this vehicle's vibration, and sets the live bump trigger from it.</p>
        <button type="button" onClick={() => {
          void requestMotionPermission().then((r) => { session.permission = r; });  // inside the gesture (iOS)
          startGps();
          setArmed(true);
        }} data-testid="cal-arm">Set up calibration</button>
      </div>
    );
  }
  return <CalibratePanel />;
}

type Lbl = { t_mono_ms: number; type: LabelType; value?: number };
function labelText(t: LabelType, v?: number): string {
  return t === 'breaker' ? 'Speed breaker' : t === 'pothole' ? 'Pothole' : t === 'road_good' ? 'Good road started'
    : t === 'road_bad' ? 'Bad road started' : t === 'road_end' ? 'Road stretch ended' : `Rating ${v}`;
}
/** Short form for the Undo line (the full one is cut off on a phone). */
function shortLabel(t: LabelType, v?: number): string {
  return t === 'breaker' ? 'Breaker' : t === 'pothole' ? 'Pothole' : t === 'road_good' ? 'Good road'
    : t === 'road_bad' ? 'Bad road' : t === 'road_end' ? 'Stretch end' : `Rating ${v}`;
}
/** The open road stretch, from the last road_* label (so Undo just works). */
function roadState(labels: Lbl[]): { type: 'road_good' | 'road_bad'; since: number } | null {
  for (let i = labels.length - 1; i >= 0; i--) {
    const l = labels[i];
    if (l.type === 'road_good' || l.type === 'road_bad') return { type: l.type, since: l.t_mono_ms };
    if (l.type === 'road_end') return null;
  }
  return null;
}

/** Human labelling, the drafts' survey pad: Good/Bad road are stretches (tap to start, tap the other to switch, tap
 *  again to end); Speed breaker and Pothole are one tap at the spot; Undo; Hold 2 s to stop. All stay tappable while
 *  moving, and all fit one phone screen under the map. */
function LabelPad({ labels, onLabel, onUndo, onStop, stopping }:
  { labels: Lbl[]; onLabel: (t: LabelType) => void; onUndo: () => void; onStop: () => void; stopping: boolean }) {
  const t = useTheme();
  useTick(1000);
  const road = roadState(labels);
  const secs = road ? Math.floor((performance.now() - road.since) / 1000) : 0;
  const tapRoad = (k: 'road_good' | 'road_bad') => onLabel(road?.type === k ? 'road_end' : k);
  const n = (k: LabelType) => labels.filter((l) => l.type === k).length;
  const last = [...labels].reverse().find((l) => l.type !== 'road_end');
  const lastAgo = last ? Math.max(0, Math.round((performance.now() - last.t_mono_ms) / 1000)) : null;
  const hazIc = t === 'sign' ? 104 : t === 'vivid' ? 92 : 84;
  const RoadBtn = ({ k }: { k: 'road_good' | 'road_bad' }) => {
    const on = road?.type === k;
    const good = k === 'road_good';
    return (
      <button type="button" class={`svy-btn svy-road svy-road--${good ? 'good' : 'bad'}${on ? ' is-on' : ''}`} aria-pressed={on}
        onClick={() => tapRoad(k)} data-testid={good ? 'pad-good' : 'pad-bad'}>
        <HazardIcon kind={good ? 'good' : 'bad'} size={t === 'sign' ? 26 : 30} theme={t} />
        <span><b>{good ? 'Good road' : 'Bad road'}</b><small>{on ? fmtDur(secs * 1000) : 'Tap to start'}</small></span>
        <span class="svy-state">{on ? 'ON' : 'OFF'}</span>
      </button>
    );
  };
  return (
    <div class="svy-pad">
      <div class="svy-row">{RoadBtn({ k: "road_good" })}{RoadBtn({ k: "road_bad" })}</div>
      <div class="svy-row">
        <button type="button" class="svy-btn svy-haz svy-haz--breaker" onClick={() => onLabel('breaker')} data-testid="pad-breaker">
          <span class="svy-n" aria-label={`${n('breaker')} tapped`}>{n('breaker')}</span>
          <span class="svy-ic"><HazardIcon kind="breaker" size={hazIc} theme={t} /></span>
          <b>Speed breaker</b>
        </button>
        <button type="button" class="svy-btn svy-haz svy-haz--pothole" onClick={() => onLabel('pothole')} data-testid="pad-pothole">
          <span class="svy-n" aria-label={`${n('pothole')} tapped`}>{n('pothole')}</span>
          <span class="svy-ic"><HazardIcon kind="pothole" size={hazIc} theme={t} /></span>
          <b>Pothole</b>
        </button>
      </div>
      <div class="svy-foot">
        <button type="button" class="svy-btn svy-undo" onClick={onUndo} data-testid="pad-undo">
          <UiIcon name="undo" size={26} theme={t} />
          <span><b>Undo</b><small>{last ? `${shortLabel(last.type, last.value)} · ${lastAgo} s ago` : 'Nothing yet'}</small></span>
        </button>
        <div data-testid="stop" style="display:flex;min-height:0">
          <HoldButton onHold={onStop} disabled={stopping} compact label={stopping ? 'Saving…' : 'Hold 2 s to stop'} hint={null} />
        </div>
      </div>
    </div>
  );
}
