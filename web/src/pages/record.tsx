// /record (SPEC §5.1, §6.3). The passenger records a drive.
// One Start tap runs, synchronously inside the click handler: motion permission -> (audio unlock: the warner's) ->
// wake lock -> geolocation watch, then the recorder starts at once. IMU is recorded even with no GPS fix.
// Above 10 km/h (SPEC §3.1) only the label pad and the Stop long-press work.
import { useEffect, useRef, useState } from 'preact/hooks';
import { controlsLocked, useStatus } from '../lib/status';
import { recorder, useRecorder, type LabelType, type Mount, type VehicleClass } from '../lib/recorder';
import { listDrives, type DriveRec } from '../lib/idb';
import { motionNeedsPermission, motionSupported, peakAbsA, requestMotionPermission, useMotion, type MotionPermission } from '../lib/sensors';
import { gpsErrorText, gpsSupported, startGps, stopGps, useGps } from '../lib/gps';
import { NO_WAKELOCK_FIX, releaseWakeLock, requestWakeLock } from '../lib/wakelock';
import { ExportPanel, UploadPanel, fmtBytes, fmtDur } from './drives';
import { live } from '../lib/livesession';
import { CalibratePanel, LiveFeed, LiveLast } from './livefeed';

const PREFS_KEY = 'sba.record.prefs.v1';
// GPS privacy trim is OFF by default (owner, 2026-12-18): startOnRoute = !trimGps. Old saved startOnRoute is ignored.
interface Prefs { vehicle: VehicleClass; mount: Mount; trimGps: boolean; startOnRoute: boolean }
function loadPrefs(): Prefs {
  try {
    const p = JSON.parse(localStorage.getItem(PREFS_KEY) ?? 'null');
    if (p && p.vehicle && p.mount) { const trimGps = p.trimGps === true; return { vehicle: p.vehicle, mount: p.mount, trimGps, startOnRoute: !trimGps }; }
  } catch { /* none */ }
  return { vehicle: 'car', mount: 'rigid', trimGps: false, startOnRoute: true };
}
function savePrefs(p: Prefs) { try { localStorage.setItem(PREFS_KEY, JSON.stringify(p)); } catch { /* private mode */ } }

const SYNC_AUTO_MS = 8000; // the sync prompt closes itself, so it can never block under the speed lock

type Prompt = null | 'dashcam' | 'tap-start' | 'tap-stop';

// Survives route changes (the recorder is a singleton; so is what the page asked about the dashcam).
const session = { dashcam: false, summary: null as DriveRec | null, permission: null as MotionPermission | null };

function Seg<T extends string>({ value, options, onChange, disabled, label }:
  { value: T; options: [T, string][]; onChange: (v: T) => void; disabled?: boolean; label: string }) {
  return (
    <div class="seg" role="radiogroup" aria-label={label}>
      {options.map(([v, text]) => (
        <button type="button" role="radio" aria-checked={value === v} class={value === v ? 'on' : ''}
          disabled={disabled} onClick={() => onChange(v)}>{text}</button>
      ))}
    </div>
  );
}

/** 2 s long-press (pointer events; works with a gloved finger and with Playwright's mouse). */
function LongPress({ ms, onDone, children, disabled }: { ms: number; onDone: () => void; children: preact.ComponentChildren; disabled?: boolean }) {
  const [pressing, setPressing] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const cancel = () => { if (timer.current) clearTimeout(timer.current); timer.current = null; setPressing(false); };
  useEffect(() => cancel, []);
  return (
    <button
      type="button"
      class={`longpress ${pressing ? 'pressing' : ''}`}
      style={`--lp-ms:${ms}ms`}
      disabled={disabled}
      data-testid="stop"
      onPointerDown={(e) => {
        e.preventDefault();
        if (timer.current) return;
        setPressing(true);
        timer.current = setTimeout(() => { timer.current = null; setPressing(false); onDone(); }, ms);
      }}
      onPointerUp={cancel}
      onPointerCancel={cancel}
      onPointerLeave={cancel}
      onContextMenu={(e) => e.preventDefault()}
    >
      <span class="lpfill" aria-hidden="true" />
      <span class="lptext">{children}</span>
    </button>
  );
}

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
    <div class="card" data-testid="summary">
      <h2 style="margin-top:0">Drive saved on this phone</h2>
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
        <button type="button" disabled={locked} onClick={onNew}>New recording</button>
        <a href="/drives">My drives</a>
      </div>
    </div>
  );
}

function hzClass(hz: number | null): string {
  if (hz == null) return 'bad';
  return hz < 25 ? 'bad' : hz < 45 ? 'warn' : 'ok';
}

export function Record() {
  const st = useStatus();
  const rec = useRecorder();
  const motion = useMotion();
  const gps = useGps();
  const locked = controlsLocked(st);
  const [prefs, setPrefsState] = useState<Prefs>(loadPrefs);
  const [prompt, setPrompt] = useState<Prompt>(null);
  const [summary, setSummary] = useState<DriveRec | null>(session.summary);
  const [permission, setPermission] = useState<MotionPermission | null>(session.permission);
  const [interrupted, setInterrupted] = useState(0);
  const [flash, setFlash] = useState<string | null>(null);
  const [gapHidden, setGapHidden] = useState<number | null>(null);
  const flashTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const setPrefs = (p: Partial<Prefs>) => { const n = { ...prefs, ...p }; setPrefsState(n); savePrefs(n); };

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
    const drive = recorder.start(prefs);                // the drive exists and samples are captured from now
    live.start(prefs.vehicle, prefs.mount);              // live feed (additive; never changes what is stored)
    if (live.calib) recorder.addMarker('calibration', { ...live.calib, reused: true });
    // --- after the gesture ---
    session.summary = null; setSummary(null);
    session.dashcam = false;
    recorder.log('start', { motion_supported: motionSupported(), motion_needs_permission: motionNeedsPermission(), gps_supported: gpsSupported(), ua: navigator.userAgent });
    pMotion.then((r) => { session.permission = r; setPermission(r); recorder.log('motion_permission', { result: r }); });
    pWake.then((r) => recorder.log('wake_lock_request', { result: r }));
    try { navigator.storage?.persist?.().then((r) => recorder.log('storage_persist', { granted: r }), () => {}); } catch { /* old browser */ }
    setPrompt('dashcam');
    void drive;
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

  const label = (type: LabelType, value?: number) => {
    recorder.addLabel(type, value);
    const txt = labelText(type, value);
    setFlash(`${txt} ✓`);
    if (flashTimer.current) clearTimeout(flashTimer.current);
    flashTimer.current = setTimeout(() => setFlash(null), 1500);
    try { navigator.vibrate?.(30); } catch { /* iOS has none */ }
  };
  const undo = () => {
    const l = recorder.undoLabel();
    setFlash(l ? `Undone: ${labelText(l.type, l.value)}` : 'Nothing to undo');
    if (flashTimer.current) clearTimeout(flashTimer.current);
    flashTimer.current = setTimeout(() => setFlash(null), 1500);
  };

  // ---------- setup / summary ----------
  if (!rec.active) {
    return (
      <div class="page record">
        <div class="row" style="justify-content:space-between">
          <h2>Record a drive</h2>
          {rec.stopping ? <span style="color:var(--dim)">Home</span> : <a href="/">Home</a>}
        </div>
        {rec.stopping && <p class="card">Saving the drive… don't leave this page.</p>}
        {summary && <Summary rec={summary} onNew={() => { session.summary = null; setSummary(null); }} />}
        {rec.lastError && <p class="err">Storage problem: {rec.lastError}</p>}
        {!summary && !rec.stopping && (
          <>
            {interrupted > 0 && (
              <p class="card warnbox">{interrupted} interrupted drive{interrupted > 1 ? 's' : ''} on this phone. <a href="/drives">Finalise and export in My drives</a>.</p>
            )}
            <div class="card">
              <h3>Vehicle</h3>
              <Seg label="Vehicle" value={prefs.vehicle} disabled={locked} onChange={(v) => setPrefs({ vehicle: v })}
                options={[['car', 'Car'], ['auto', 'Auto'], ['two_wheeler', 'Two-wheeler']]} />
              <h3>Mount</h3>
              <Seg label="Mount" value={prefs.mount} disabled={locked} onChange={(v) => setPrefs({ mount: v })}
                options={[['rigid', 'Rigid mount'], ['seat', 'Seat'], ['hand', 'Hand'], ['unknown', 'Unknown']]} />
              <label class="toggle">
                <input type="checkbox" checked={prefs.trimGps} disabled={locked}
                  onChange={(e) => { const trimGps = (e.target as HTMLInputElement).checked; setPrefs({ trimGps, startOnRoute: !trimGps }); }} />
                <span>Hide GPS near start and end <span class="dim small">(privacy, off for testing)</span></span>
              </label>
              {prefs.trimGps && <p class="dim small">GPS within 300 m of where the drive starts and ends is removed at Stop.</p>}
            </div>
            <PreStartCalibrate prefs={prefs} />
            {!window.isSecureContext && <p class="err">Not a secure page: open the https:// link. Motion data needs HTTPS.</p>}
            {!motionSupported() && <p class="err">This browser has no motion sensors. Record with Sensor Logger instead.</p>}
            <button type="button" class="primary start" disabled={locked} onClick={onStart} data-testid="start">Start recording</button>
            <p class="dim small">One tap asks for motion, keeps the screen on and starts GPS. Check first on <a href="/check">Pre-flight</a>.</p>
          </>
        )}
      </div>
    );
  }

  // ---------- recording ----------
  const elapsed = performance.now() - rec.startedMono;
  const hz = motion.hz;
  const noMotion = rec.samples === 0 && elapsed > 3000;
  const motionDenied = (permission === 'denied' || permission === 'error' || permission === 'unsupported') && rec.samples === 0;
  const fixAge = gps.last ? (performance.now() - gps.last.t_recv_mono_ms) / 1000 : null;
  const gpsCls = st.gpsAccM == null || (fixAge != null && fixAge > 5) ? 'bad' : st.gpsAccM > 30 ? 'bad' : st.gpsAccM > 20 ? 'warn' : 'ok';
  const gapS = rec.lastGap ? Math.round(rec.lastGap.gap_ms / 1000) : 0;
  const showGap = rec.lastGap && gapHidden !== rec.lastGap.at_epoch_ms;
  const labels = rec.drive?.passenger_labels ?? [];
  return (
    <div class="page record recording">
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

      <div class="rechead">
        <span class="recdot" aria-hidden="true" />
        <span class="timer mono" data-testid="timer">{fmtDur(elapsed)}</span>
        {locked && <span class="chip warn">Moving: pad and Stop only</span>}
      </div>

      {motionDenied && (
        <p class="banner bad">Motion access is off for this site. Close the tab, reopen the link and allow. Or record with Sensor Logger instead.</p>
      )}
      {!motionDenied && noMotion && permission === null && motionNeedsPermission() && (
        <p class="banner warn">Waiting for motion permission… tap Allow.</p>
      )}
      {!motionDenied && noMotion && !(permission === null && motionNeedsPermission()) && (
        <p class="banner bad" data-testid="no-motion">No motion data is arriving. Stop, reload the page and tap Start again, or use Sensor Logger.</p>
      )}
      {showGap && (
        <p class="banner bad" data-testid="gap" onClick={() => { if (!controlsLocked()) setGapHidden(rec.lastGap!.at_epoch_ms); }}>
          Recording paused {gapS} s (screen off or app switched). Keep this page open.
        </p>
      )}
      {rec.lastError && <p class="banner bad">Saving problem: {rec.lastError}</p>}
      {st.wakeLock === 'unsupported' && <p class="banner warn">Screen may sleep: {NO_WAKELOCK_FIX}</p>}
      {st.wakeLock === 'lost' && <p class="banner warn">Screen wake lock lost. {NO_WAKELOCK_FIX}</p>}

      <div class="chips" data-testid="chips">
        <span class={`chip ${hzClass(hz)}`} data-testid="chip-hz">{hz != null ? `${hz.toFixed(0)} Hz` : '— Hz'}</span>
        <span class="chip dim">raw interval {motion.intervalRaw != null ? motion.intervalRaw : '—'}</span>
        <span class={`chip ${gpsCls}`}>{gps.error && !gps.last ? gpsErrorText(gps.error) : st.gpsAccM != null ? `GPS ±${st.gpsAccM} m` : 'Waiting for GPS'}</span>
        <span class="chip">{st.speedKmh != null ? `${st.speedKmh.toFixed(0)} km/h` : '— km/h'}</span>
        <span class="chip">{gps.last?.heading_deg != null ? `${gps.last.heading_deg.toFixed(0)}°` : 'heading —'}</span>
        <span class="chip" data-testid="chip-chunks">{rec.savedChunks} chunks saved</span>
        <span class="chip dim" data-testid="chip-samples">{rec.samples} samples · {rec.gpsFixes} fixes</span>
        {hz != null && hz < 25 && <span class="chip bad">Rate below 25 Hz</span>}
        {st.online ? null : <span class="chip">Saving on phone</span>}
      </div>

      <LiveLast />

      <LabelPad labels={labels} onLabel={label} onUndo={undo} flash={flash} />

      <LongPress ms={2000} onDone={onStop} disabled={rec.stopping}>
        {rec.stopping ? 'Saving…' : 'Hold 2 s to Stop'}
      </LongPress>
      <LiveFeed />
      <CalibratePanel compact />
      <p class="dim small mono" style="word-break:break-all">{rec.drive?.drive_id}</p>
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
/** The open road stretch, from the last road_* label (so Undo just works). */
function roadState(labels: Lbl[]): { type: 'road_good' | 'road_bad'; since: number } | null {
  for (let i = labels.length - 1; i >= 0; i--) {
    const l = labels[i];
    if (l.type === 'road_good' || l.type === 'road_bad') return { type: l.type, since: l.t_mono_ms };
    if (l.type === 'road_end') return null;
  }
  return null;
}

/** Human labelling: Good/Bad road are stretches (tap to start, tap the other to switch, tap again to end);
 *  Speed breaker and Pothole are one tap at the spot. All stay tappable while moving. */
function LabelPad({ labels, onLabel, onUndo, flash }: { labels: Lbl[]; onLabel: (t: LabelType) => void; onUndo: () => void; flash: string | null }) {
  const [, tick] = useState(0);
  useEffect(() => { const id = setInterval(() => tick((n) => n + 1), 1000); return () => clearInterval(id); }, []);
  const road = roadState(labels);
  const secs = road ? Math.floor((performance.now() - road.since) / 1000) : 0;
  const tapRoad = (t: 'road_good' | 'road_bad') => onLabel(road?.type === t ? 'road_end' : t);
  const n = (t: LabelType) => labels.filter((l) => l.type === t).length;
  return (
    <div class="pad lpad">
      <div class="padrow2">
        <button type="button" class={`padbtn road good ${road?.type === 'road_good' ? 'on' : ''}`} onClick={() => tapRoad('road_good')} data-testid="pad-good">
          Good road{road?.type === 'road_good' ? <span class="rtime mono">● {fmtDur(secs * 1000)}</span> : null}
        </button>
        <button type="button" class={`padbtn road bad ${road?.type === 'road_bad' ? 'on' : ''}`} onClick={() => tapRoad('road_bad')} data-testid="pad-bad">
          Bad road{road?.type === 'road_bad' ? <span class="rtime mono">● {fmtDur(secs * 1000)}</span> : null}
        </button>
      </div>
      <p class="dim small" style="margin:0;text-align:center">{road ? `Tap ${road.type === 'road_good' ? 'Good' : 'Bad'} road again to end the stretch` : 'No road stretch running'}</p>
      <div class="padrow2">
        <button type="button" class="padbtn breaker" onClick={() => onLabel('breaker')} data-testid="pad-breaker">Speed breaker<span class="rcount">{n('breaker')}</span></button>
        <button type="button" class="padbtn pothole" onClick={() => onLabel('pothole')} data-testid="pad-pothole">Pothole<span class="rcount">{n('pothole')}</span></button>
      </div>
      <button type="button" class="padbtn undo" onClick={onUndo} data-testid="pad-undo">Undo last</button>
      <p class="flash" aria-live="polite">{flash ?? `${labels.length} label${labels.length === 1 ? '' : 's'}`}</p>
    </div>
  );
}
