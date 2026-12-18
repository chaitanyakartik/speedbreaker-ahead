// /gallery: every component in the current theme with fake data (for screenshots and design review). The integrator
// routes it; nothing here touches GPS, sensors, the crash session or the network (except base-map tiles).
// All values are made up (marked FAKE in the UI); the road geometry is OSM (galleryData.ts).
import { Fragment } from 'preact';
import { useMemo, useState } from 'preact/hooks';
import './gallery.css';
import { useTheme } from '../theme/theme';
import { THEMES, type HazardKind } from '../theme/themes';
import { bearingDeg, haversineM } from '../lib/geo';
import type { GpsFix } from '../lib/recorder';
import { GALLERY_ROAD } from './galleryData';
import { HazardIcon, Severity, UiIcon, type IconKind, type UiIconName } from './icons';
import { LiveMap, type MapMark } from './LiveMap';
import { HazardToast, type HazardPop } from './HazardToast';
import { SpeedReadout } from './SpeedReadout';
import { CrashView } from './CrashOverlay';
import { ThemePicker } from './ThemePicker';
import { HoldButton } from './HoldButton';
import { SpeakToggle } from './SpeakToggle';
import { StageTag } from './StageTag';

// ---- fake geometry along the road
const cum = [0];
for (let i = 1; i < GALLERY_ROAD.length; i++) {
  const a = GALLERY_ROAD[i - 1], b = GALLERY_ROAD[i];
  cum.push(cum[i - 1] + haversineM(a[1], a[0], b[1], b[0]));
}
function at(m: number): [number, number] {
  let i = 1;
  while (i < GALLERY_ROAD.length - 1 && cum[i] < m) i++;
  const a = GALLERY_ROAD[i - 1], b = GALLERY_ROAD[i];
  const f = Math.max(0, Math.min(1, (m - cum[i - 1]) / (cum[i] - cum[i - 1] || 1)));
  return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f];
}
function headingAt(m: number) { const a = at(m - 15), b = at(m + 15); return bearingDeg(a[1], a[0], b[1], b[0]); }
const slice = (m0: number, m1: number) => { const out: [number, number][] = []; for (let m = m0; m <= m1; m += 5) out.push(at(m)); return out; };

const PUCK_M = 900;
const T0 = Date.UTC(2026, 11, 18, 7, 18);

function fakeFix(): GpsFix {
  const [lon, lat] = at(PUCK_M);
  return { t_epoch_ms: T0, t_recv_mono_ms: 0, lat, lon, acc_m: 9, speed_mps: 7.5, heading_deg: headingAt(PUCK_M) };
}
function fakeMarks(now: number, survey: boolean): MapMark[] {
  const mk = (id: string, d: number, kind: HazardKind, source: MapMark['source'], grade?: 1 | 2 | 3, fresh = false): MapMark => {
    const [lon, lat] = at(PUCK_M + d);
    return { id, lat, lon, kind, source, grade, t: fresh ? now : T0 };
  };
  if (survey) {
    return [
      mk('d1', 60, 'breaker', 'detection', 2), mk('l1', 66, 'breaker', 'label'),
      mk('l2', 110, 'pothole', 'label'), mk('d2', 140, 'pothole', 'detection', 2), mk('l3', 146, 'pothole', 'label'),
      mk('b1', 95, 'bump', 'detection'),
    ];
  }
  return [
    mk('a', 34, 'breaker', 'live', 2, true), mk('b', 72, 'bump', 'live'), mk('c', 118, 'pothole', 'detection', 2),
    mk('d', 170, 'breaker', 'detection', 3), mk('e', 212, 'rough', 'live', 1), mk('f', -40, 'pothole', 'detection', 1),
  ];
}

const KINDS: IconKind[] = ['breaker', 'pothole', 'bump', 'rough', 'good', 'bad'];
const UI: UiIconName[] = ['speak', 'mute', 'stop', 'undo', 'crash', 'gps', 'sensor', 'pin', 'send', 'check', 'recenter'];

function StatusRow({ stage }: { stage: 'survey' | 'map' | 'warn' }) {
  const t = useTheme();
  return (
    <header class="gal-status" data-theme={t}>
      <span class="gal-status__rec"><i />{t === 'sign' && 'REC '}<b>12:48</b></span>
      <StageTag stage={stage} />
      <span class="gal-status__cell"><UiIcon name="gps" size={15} />±9 m</span>
      <span class="gal-status__cell"><UiIcon name="sensor" size={15} />100 Hz</span>
    </header>
  );
}

function LiveFrame() {
  const t = useTheme();
  const [speak, setSpeak] = useState(true);
  const now = useMemo(() => Date.now(), []);
  const fix = useMemo(fakeFix, []);
  const marks = useMemo(() => fakeMarks(now, false), [now]);
  const track = useMemo(() => slice(250, PUCK_M), []);
  const pop: HazardPop = { id: 'g1', kind: 'breaker', title: 'Speed breaker', detail: 'severity 2 · 18 km/h', grade: 2 };
  // puck height per draft: padding.top = 2 * puckY - frameHeight (draft 3's formula); cockpit ~430, vivid centred, sign 600
  const pad = t === 'cockpit' ? { top: 40, bottom: 0 } : t === 'vivid' ? { top: 250, bottom: 250 } : { top: 356, bottom: 0 };
  return (
    <section class="gal-phone gal-live" data-theme={t} aria-label="Live map (fake data)">
      <LiveMap fix={fix} marks={marks} track={track} interactive padding={pad} />
      {t === 'cockpit' && <><div class="gal-vig-top" /><div class="gal-vig-bottom" /></>}
      <StatusRow stage="map" />
      <div class="gal-toast"><HazardToast pop={pop} durationMs={0} /></div>
      {t === 'cockpit' && (
        <div class="gal-cluster">
          <div class="gal-flank">
            <span class="gal-flank__label">Logged</span>
            <span class="gal-count"><HazardIcon kind="breaker" size={26} /><b>4</b></span>
            <span class="gal-count"><HazardIcon kind="pothole" size={26} /><b>3</b></span>
          </div>
          <SpeedReadout kmh={27} />
          <div class="gal-flank right">
            <span class="gal-flank__label">Ahead</span>
            <span class="gal-count"><HazardIcon kind="pothole" size={26} /><b>70</b><small>m</small></span>
          </div>
        </div>
      )}
      {t === 'sign' && <div class="gal-disc"><SpeedReadout kmh={27} /></div>}
      <div class="gal-controls">
        {t === 'vivid' && (
          <div class="gal-sheet-top">
            <SpeedReadout kmh={27} />
            <ul class="gal-tally">
              <li><HazardIcon kind="breaker" size={28} /><b>3</b>breakers</li>
              <li><HazardIcon kind="pothole" size={28} /><b>2</b>potholes</li>
              <li><HazardIcon kind="bump" size={28} /><b>4</b>bumps</li>
            </ul>
          </div>
        )}
        <div class="gal-controls__row">
          {t !== 'vivid' && <SpeakToggle on={speak} onToggle={() => setSpeak(!speak)} />}
          <HoldButton onHold={() => {}} />
          {t === 'vivid' && <SpeakToggle on={speak} onToggle={() => setSpeak(!speak)} />}
        </div>
      </div>
    </section>
  );
}

function SurveyFrame() {
  const t = useTheme();
  const now = useMemo(() => Date.now(), []);
  const fix = useMemo(fakeFix, []);
  const marks = useMemo(() => fakeMarks(now, true), [now]);
  const track = useMemo(() => slice(500, PUCK_M), []);
  return (
    <section class="gal-survey" data-theme={t} aria-label="Survey map (fake data)">
      <LiveMap fix={fix} marks={marks} track={track} headingUp={t !== 'sign'} pitch={0} zoom={16.4} padding={{ top: 150 }} />
      <div class="gal-survey__speed"><SpeedReadout kmh={24} compact /></div>
      <div class="gal-survey__legend">
        <span><HazardIcon kind="breaker" size={t === 'sign' ? 22 : 16} variant="hollow" />Your taps</span>
        <span><HazardIcon kind="breaker" size={t === 'sign' ? 22 : 16} variant="filled" />Detector</span>
      </div>
    </section>
  );
}

function CrashFrame() {
  const t = useTheme();
  return (
    <section class="gal-phone gal-crash" data-theme={t} aria-label="Crash countdown (fake data)">
      <CrashView contained state="countdown" secondsLeft={26} kind="impact" position={{ lat: 12.97288, lon: 77.59457, acc_m: 9 }}
        atEpochMs={T0} onOk={() => {}} onSend={() => {}} onDismiss={() => {}} />
    </section>
  );
}

export function ThemeGallery() {
  const t = useTheme();
  const def = THEMES[t];
  const [hold, setHold] = useState(0);
  return (
    <main class="gal" data-theme={t}>
      <LiveFrame />
      <div class="gal-body">
        <h1 class="gal-h1">{def.name}</h1>
        <p class="gal-sub">{def.blurb}. All data on this page is fake.</p>

        <h2 class="gal-h2">Look</h2>
        <ThemePicker />

        <h2 class="gal-h2">Hazard icons</h2>
        <div class="gal-icons">
          <span class="gal-icons__head" />
          <span class="gal-icons__head">plain</span><span class="gal-icons__head">detector</span><span class="gal-icons__head">your tap</span>
          {KINDS.map((k) => (
            <Fragment key={k}>
              <span class="gal-icons__name">{def.hazardNames[k]}</span>
              <span class="gal-icons__cell"><HazardIcon kind={k} size={36} /></span>
              <span class="gal-icons__cell"><HazardIcon kind={k} size={36} variant="filled" /></span>
              <span class="gal-icons__cell"><HazardIcon kind={k} size={36} variant="hollow" /></span>
            </Fragment>
          ))}
        </div>
        <div class="gal-row gal-sev">
          {([1, 2, 3] as const).map((g) => <span key={g} style={{ color: 'var(--sba-breaker)' }}><Severity grade={g} size={1.4} /><small>severity {g}</small></span>)}
        </div>
        <div class="gal-ui">{UI.map((n) => <span key={n} title={n}><UiIcon name={n} size={26} /><small>{n}</small></span>)}</div>

        <h2 class="gal-h2">Pop-ups</h2>
        <div class="gal-stack">
          <HazardToast pop={{ id: 'p', kind: 'pothole', title: 'Pothole', detail: 'severity 3 · 22 km/h', grade: 3 }} durationMs={0} age="2 s" />
          <HazardToast pop={{ id: 'r', kind: 'rough', title: 'Rough road', detail: '56 m stretch', grade: 1 }} durationMs={0} />
        </div>

        <h2 class="gal-h2">Survey map</h2>
        <SurveyFrame />

        <h2 class="gal-h2">Speed</h2>
        <div class="gal-row gal-speeds">
          <SpeedReadout kmh={42} compact />
          <SpeedReadout kmh={null} compact />
          <SpeedReadout kmh={8} compact />
        </div>

        <h2 class="gal-h2">Controls</h2>
        <div class="gal-stack">
          <div class="gal-row gal-stages"><StageTag stage="survey" /><StageTag stage="map" /><StageTag stage="warn" /></div>
          <HoldButton onHold={() => setHold((n) => n + 1)} compact label="Hold 2 s to stop" />
          <HoldButton onHold={() => {}} previewProgress={0.45} hint="held: 45% (preview)" />
          <p class="gal-note">Held to the end {hold} time{hold === 1 ? '' : 's'}.</p>
        </div>

        <h2 class="gal-h2">Crash</h2>
      </div>
      <CrashFrame />
      <div class="gal-body">
        <div class="gal-crash-mini">
          <section class="gal-phone gal-phone--mini" data-theme={t}>
            <CrashView contained state="alerted" secondsLeft={0} sending={false} alert={{ ok: false, status: 404, error: 'HTTP 404' }}
              position={{ lat: 12.97288, lon: 77.59457, acc_m: 9 }} atEpochMs={T0} onOk={() => {}} onSend={() => {}} onDismiss={() => {}} />
          </section>
          <section class="gal-phone gal-phone--mini" data-theme={t}>
            <CrashView contained state="cancelled" secondsLeft={0} position={null} onOk={() => {}} onSend={() => {}} onDismiss={() => {}} />
          </section>
        </div>
        <p class="gal-note">Map data © OpenStreetMap contributors. Fonts: Sofia Sans, Baloo 2, Overpass (SIL OFL 1.1).</p>
      </div>
    </main>
  );
}
