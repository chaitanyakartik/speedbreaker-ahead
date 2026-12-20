// /check: Pre-flight (SPEC §6.2). One Start tap runs the permission rows in order inside one user gesture:
// motion permission -> wake lock -> geolocation. Every row shows pass/fail and the fix text.
import { useEffect, useState } from 'preact/hooks';
import { controlsLocked, useStatus } from '../lib/status';
import { measureHz, motionNeedsPermission, motionSupported, requestMotionPermission, ring, useMotion, type MotionPermission } from '../lib/sensors';
import { gpsErrorText, gpsSupported, startGps, useGps } from '../lib/gps';
import { NO_WAKELOCK_FIX, requestWakeLock, wakeLockSupported } from '../lib/wakelock';
import { median } from '../lib/recorder';
import { navigate } from '../app';

type Mark = 'ok' | 'warn' | 'bad' | 'pending' | 'info';
const SYMBOL: Record<Mark, string> = { ok: '✓', warn: '!', bad: '✗', pending: '…', info: 'i' };

// Mount stillness: DEFAULT, untuned (SPEC §6.2 says only "a small threshold"). Shown with the measured values so the
// owner can see what it measured; the override is always offered.
const STILL_WINDOW_MS = 3000;
const STILL_STD_MPS2 = 0.3;
const STILL_ROT_DPS = 5; // same number as params orient.still_yaw_dps

const GPS_TIMEOUT_S = 20;

function Row({ mark, title, detail, fix }: { mark: Mark; title: string; detail?: string; fix?: string | null }) {
  return (
    <div class="checkrow" data-testid={`check-${title}`}>
      <div class={`mark ${mark}`} aria-label={mark}>{SYMBOL[mark]}</div>
      <div>
        <div><strong>{title}</strong>{detail ? <span class="dim"> · {detail}</span> : null}</div>
        {fix && <div class="fix">{fix}</div>}
      </div>
    </div>
  );
}

/** std of |a| and max |rotation| over the last windowMs of the motion ring. */
function stillness(windowMs: number): { std: number; rot: number; n: number } | null {
  if (ring.length < 10) return null;
  const tEnd = ring[ring.length - 1].t;
  if (performance.now() - tEnd > 1000) return null; // events stopped
  const mags: number[] = [];
  let rot = 0;
  for (let i = ring.length - 1; i >= 0 && ring[i].t >= tEnd - windowMs; i--) {
    const s = ring[i];
    mags.push(Math.hypot(s.ax, s.ay, s.az));
    for (const r of [s.gx, s.gy, s.gz]) if (r != null) rot = Math.max(rot, Math.abs(r));
  }
  if (mags.length < 10 || ring[ring.length - 1].t - ring[ring.length - mags.length].t < windowMs * 0.9) return null;
  const m = mags.reduce((a, b) => a + b, 0) / mags.length;
  const std = Math.sqrt(mags.reduce((a, b) => a + (b - m) ** 2, 0) / mags.length);
  return { std, rot, n: mags.length };
}

export function Check() {
  const st = useStatus();
  const motion = useMotion();
  const gps = useGps();
  const locked = controlsLocked(st);
  const [started, setStarted] = useState<number | null>(null); // performance.now() at the tap
  const [perm, setPerm] = useState<MotionPermission | null>(null);
  const [countAtStart, setCountAtStart] = useState(0);
  const [overrideMount, setOverrideMount] = useState(false);
  const [, tick] = useState(0);
  useEffect(() => { const id = setInterval(() => tick((n) => n + 1), 500); return () => clearInterval(id); }, []);

  const run = () => {
    if (controlsLocked()) return;
    // Synchronous, inside the gesture, in this order (STACK-LOCAL §3.1). Audio unlock is the warner's (/drive).
    const pm = requestMotionPermission();
    requestWakeLock();
    startGps();
    setCountAtStart(motion.count);
    setStarted(performance.now());
    pm.then(setPerm);
  };

  const since = started != null ? (performance.now() - started) / 1000 : 0;

  // Secure page
  const secure = typeof window !== 'undefined' && window.isSecureContext;

  // Motion
  const arriving = motion.count > countAtStart && motion.lastAt != null && performance.now() - motion.lastAt < 1000;
  let mMark: Mark = 'pending', mDetail = 'tap Run checks', mFix: string | null = null;
  if (!motionSupported()) { mMark = 'bad'; mDetail = 'no motion sensors in this browser'; mFix = 'Record with Sensor Logger instead.'; }
  else if (started != null) {
    // Events arriving is what counts; a permission answer alone decides nothing (Chromium can answer 'prompt').
    if (arriving) { mMark = 'ok'; mDetail = `${perm === 'granted' ? 'granted, ' : ''}events arriving`; }
    else if (perm === 'denied' || perm === 'error') {
      mMark = 'bad'; mDetail = 'denied';
      mFix = 'Motion access is off for this site. Close the tab, reopen the link and allow. Or record with Sensor Logger instead.';
    }
    else if (since > 3) {
      mMark = 'bad'; mDetail = 'no events';
      mFix = motionNeedsPermission()
        ? 'No motion events. Close the tab, reopen the link and allow motion. Or record with Sensor Logger instead.'
        : 'No motion events from this browser. Try Chrome, or record with Sensor Logger instead.';
    } else mDetail = 'waiting for events…';
  }

  // Sample rate (median 1000/Δ event.timeStamp over 3 s)
  const hz = arriving ? measureHz(3000) : null;
  let rMark: Mark = 'pending', rDetail = 'needs 3 s of motion', rFix: string | null = null;
  if (hz != null && since >= 3) {
    rDetail = `${hz.toFixed(1)} Hz (raw interval ${motion.intervalRaw ?? '—'})`;
    if (hz >= 45) rMark = 'ok';
    else if (hz >= 25) { rMark = 'warn'; rFix = `Low rate ${hz.toFixed(0)} Hz: breakers only.`; }
    else { rMark = 'bad'; rFix = 'Rate below 25 Hz: Record blocked (warnings still work). Record with Sensor Logger instead.'; }
  } else if (started != null && mMark === 'bad') { rMark = 'bad'; rDetail = 'no motion'; }

  // Location
  const acc = gps.last?.acc_m ?? null;
  let lMark: Mark = 'pending', lDetail = 'tap Run checks', lFix: string | null = null;
  if (!gpsSupported()) { lMark = 'bad'; lDetail = 'no geolocation'; }
  else if (gps.error?.code === 1) { lMark = 'bad'; lDetail = 'denied'; lFix = gpsErrorText(gps.error); }
  else if (gps.last) {
    lDetail = `±${acc != null ? Math.round(acc) : '?'} m`;
    if (acc != null && acc <= 20) lMark = 'ok';
    else { lMark = 'warn'; lFix = acc != null && acc > 30 ? 'Accuracy over 30 m: move to open sky and wait.' : 'Waiting for accuracy ≤ 20 m.'; }
  } else if (started != null) {
    lDetail = `no fix yet (${Math.floor(since)} s)`;
    if (since > GPS_TIMEOUT_S) { lMark = 'warn'; lFix = 'Waiting for GPS. Recording works without a fix; GPS joins when it arrives.'; }
  }

  // Speed field (info, never a fail)
  let sDetail = 'needs a fix', sFix: string | null = null;
  if (gps.last) {
    if (gps.last.speed_mps != null) sDetail = 'GPS reports speed';
    else { sDetail = 'no speed in GPS'; sFix = 'Speed computed from position.'; }
  }

  // Screen stays on
  let wMark: Mark = 'pending', wDetail = 'tap Run checks', wFix: string | null = null;
  if (!wakeLockSupported()) { wMark = 'warn'; wDetail = 'not supported'; wFix = NO_WAKELOCK_FIX; }
  else if (st.wakeLock === 'held') { wMark = 'ok'; wDetail = 'held'; }
  else if (st.wakeLock === 'lost') { wMark = 'warn'; wDetail = 'refused or lost'; wFix = NO_WAKELOCK_FIX; }

  // Mount
  const still = arriving ? stillness(STILL_WINDOW_MS) : null;
  let kMark: Mark = 'pending', kDetail = 'needs 3 s of motion', kFix: string | null = null;
  if (still) {
    kDetail = `|a| std ${still.std.toFixed(2)} m/s², rotation ≤ ${still.rot.toFixed(1)} °/s`;
    if (still.std <= STILL_STD_MPS2 && still.rot <= STILL_ROT_DPS) kMark = 'ok';
    else if (overrideMount) { kMark = 'warn'; kFix = 'Overridden: recording anyway.'; }
    else { kMark = 'bad'; kFix = 'Mount the phone. Hand-held recordings are noisy.'; }
  }

  const recordBlocked = rMark === 'bad' || mMark === 'bad';
  return (
    <div class="page record">
      <div class="row" style="justify-content:space-between">
        <h2>Pre-flight</h2>
        <a href="/">Home</a>
      </div>
      <button type="button" class="primary start" disabled={locked} onClick={run} data-testid="run-checks">
        {started == null ? 'Run checks' : 'Run again'}
      </button>
      <p class="dim small">One tap asks for motion, keeps the screen on and starts GPS. Keep the phone in its mount.</p>
      <div class="card">
        <Row mark={secure ? 'ok' : 'bad'} title="Secure page" detail={secure ? 'HTTPS' : location.protocol}
          fix={secure ? null : 'Open the https:// link. Motion data needs HTTPS.'} />
        <Row mark={mMark} title="Motion" detail={mDetail} fix={mFix} />
        <Row mark={rMark} title="Sample rate" detail={rDetail} fix={rFix} />
        <Row mark={lMark} title="Location" detail={lDetail} fix={lFix} />
        <Row mark="info" title="Speed field" detail={sDetail} fix={sFix} />
        <Row mark={wMark} title="Screen stays on" detail={wDetail} fix={wFix} />
        <Row mark={kMark} title="Mount" detail={kDetail} fix={kFix} />
        <Row mark="info" title="Sound" detail="optional here; checked on Drive with warnings" />
      </div>
      {kMark === 'bad' && (
        <label class="toggle">
          <input type="checkbox" checked={overrideMount} disabled={locked}
            onChange={(e) => setOverrideMount((e.target as HTMLInputElement).checked)} />
          <span>Record anyway (override the mount check)</span>
        </label>
      )}
      <button type="button" class="primary bigbtn" style="width:100%;margin-top:12px" disabled={locked || recordBlocked}
        onClick={() => navigate('/record')} data-testid="to-record">
        {recordBlocked ? 'Record blocked: see the red rows' : 'Continue to Record'}
      </button>
      {recordBlocked && <p class="dim small">Backup: record with Sensor Logger and import the zip on the laptop.</p>}
    </div>
  );
}
