// Crash screen per theme (drafts' #crash), driven by lib/crashsession.ts.
//  <CrashOverlay/>   wires the real session (useCrash): renders nothing while idle; countdown / cancelled / alerted.
//  <CrashView .../>  the pure view (fake props in the gallery; it never touches the session, so no speech, vibration
//                    or POST /v1/alerts happens from a gallery render).
// No geocoder exists, so the location line is coordinates ± accuracy, never a place name. The POST may fail (the
// endpoint can 404): the alerted state says so plainly instead of claiming the alert went out.
import { useEffect, useState } from 'preact/hooks';
import { useTheme } from '../theme/theme';
import { THEMES, type ThemeId } from '../theme/themes';
import { COUNTDOWN_S, useCrash, type CrashState } from '../lib/crashsession';
import { gpsState } from '../lib/gps';
import { SignTriangle, UiIcon } from './icons';
import { withSeps } from './HazardToast';

export interface CrashViewProps {
  state: Exclude<CrashState, 'idle'>;
  secondsLeft: number;
  totalS?: number;                         // default COUNTDOWN_S (30)
  kind?: 'fall' | 'impact' | null;         // CrashEvent.kind
  position?: { lat: number; lon: number; acc_m?: number | null } | null;
  atEpochMs?: number | null;               // event time, shown as HH:MM
  sending?: boolean;
  alert?: { ok: boolean; status: number | null; error: string | null } | null;
  onOk: () => void;
  onSend: () => void;
  onDismiss: () => void;
  /** true = absolute inside its parent (gallery); default fixed full-screen. */
  contained?: boolean;
  theme?: ThemeId;
}

function hhmm(ms: number | null | undefined): string | null {
  if (ms == null || !Number.isFinite(ms)) return null;
  const d = new Date(ms);
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

function Ring({ t, frac }: { t: ThemeId; frac: number }) {
  if (t === 'cockpit') {
    const ticks = Array.from({ length: COUNTDOWN_S }, (_, i) => {
      const a = (i / COUNTDOWN_S) * Math.PI * 2, r1 = 124, r2 = i % 5 === 0 ? 114 : 119;
      return <line key={i} x1={150 + r1 * Math.cos(a)} y1={150 + r1 * Math.sin(a)} x2={150 + r2 * Math.cos(a)} y2={150 + r2 * Math.sin(a)} />;
    });
    return (
      <svg class="sba-crash__ring" viewBox="0 0 300 300" aria-hidden="true">
        <circle cx="150" cy="150" r="138" class="track" />
        <circle cx="150" cy="150" r="138" class="arc" pathLength={100} style={{ strokeDashoffset: 100 - frac * 100 }} />
        <g class="ticks">{ticks}</g>
      </svg>
    );
  }
  if (t === 'vivid') {
    return (
      <svg class="sba-crash__ring" viewBox="0 0 240 240" aria-hidden="true">
        <circle cx="120" cy="120" r="106" class="track" />
        <circle cx="120" cy="120" r="106" class="arc" pathLength={100} style={{ strokeDashoffset: 100 - frac * 100 }} />
      </svg>
    );
  }
  return (
    <svg class="sba-crash__ring" viewBox="0 0 260 260" aria-hidden="true">
      <circle cx="130" cy="130" r="116" class="disc" />
      <circle cx="130" cy="130" r="116" class="elapsed" />
      <circle cx="130" cy="130" r="116" class="arc" pathLength={100} style={{ strokeDashoffset: 100 - frac * 100 }} />
    </svg>
  );
}

export function CrashView(p: CrashViewProps) {
  const cur = useTheme();
  const t = p.theme ?? cur;
  const L = THEMES[t].labels;
  const total = p.totalS ?? COUNTDOWN_S;
  const frac = Math.max(0, Math.min(1, p.secondsLeft / total));
  const at = hhmm(p.atEpochMs);
  const pos = p.position;
  const coords = pos ? `${pos.lat.toFixed(5)}, ${pos.lon.toFixed(5)}` : 'No GPS fix';
  const accTxt = pos?.acc_m != null ? `±${Math.round(pos.acc_m)} m` : null;
  const metaParts = [accTxt, at].filter(Boolean) as string[];
  const kindTxt = p.kind === 'fall' ? 'Phone fell' : p.kind === 'impact' ? 'Hard impact' : null;

  let title = L.crashTitle;
  let sub: string = L.crashSub;
  if (p.state === 'cancelled') { title = "You're OK"; sub = 'No alert was sent.'; }
  if (p.state === 'alerted') {
    if (p.sending) { title = 'Sending alert'; sub = 'With your location.'; }
    else if (p.alert?.ok) { title = 'Alert sent'; sub = 'Your location went with it.'; }
    else { title = 'Alert not sent'; sub = p.alert?.error ? `The server answered: ${p.alert.error}.` : 'The alert could not be sent.'; }
  }

  const loc = (
    <div class="sba-crash__loc">
      <UiIcon name="pin" theme={t} size={t === 'vivid' ? 28 : 20} />
      <span><b>{coords}</b>{metaParts.length > 0 && <small>{withSeps(metaParts.join(' · '))}</small>}</span>
    </div>
  );

  return (
    <div class={`sba-crash sba-crash--${p.state}${p.contained ? ' is-contained' : ''}`} data-theme={t}
      role="alertdialog" aria-modal="true" aria-labelledby="sba-crash-title">
      <div class="sba-crash__bg" aria-hidden="true" />
      {t === 'vivid' && <div class="sba-crash__rings" aria-hidden="true"><i /><i /><i /></div>}
      {t === 'sign' && <><div class="sba-crash__chev top" aria-hidden="true" /><div class="sba-crash__chev bottom" aria-hidden="true" /></>}
      <header class="sba-crash__head">
        {t === 'vivid' && kindTxt && <span class="sba-crash__badge"><UiIcon name="crash" theme={t} size={18} />{kindTxt}</span>}
        {t === 'cockpit' && <UiIcon name={p.state === 'cancelled' ? 'check' : 'crash'} theme={t} size={46} class="sba-crash__ic" />}
        {t === 'sign' && <span class="sba-crash__ic">{p.state === 'cancelled' ? <UiIcon name="check" theme={t} size={84} /> : <SignTriangle picto="danger" size={110} />}</span>}
        {t === 'vivid' && p.state === 'cancelled' && <UiIcon name="check" theme={t} size={56} class="sba-crash__ic" />}
        <h1 id="sba-crash-title">{title}</h1>
        <p>{sub}</p>
      </header>
      {p.state === 'countdown' && (
        <div class="sba-crash__count">
          <Ring t={t} frac={frac} />
          <b class="sba-crash__num">{Math.max(0, Math.ceil(p.secondsLeft))}</b>
          <span class="sba-crash__unit">seconds</span>
        </div>
      )}
      {p.state !== 'countdown' && <div class="sba-crash__spacer" />}
      {t !== 'cockpit' && loc}
      <footer class="sba-crash__foot">
        {p.state === 'countdown' ? (
          <>
            <button type="button" class="sba-crash__ok" onClick={p.onOk}>
              {t === 'sign' && <UiIcon name="check" theme={t} size={40} />}{L.imOk}
            </button>
            {t === 'cockpit' && loc}
            <button type="button" class="sba-crash__send" onClick={p.onSend}>
              {t !== 'vivid' && <UiIcon name="send" theme={t} size={18} />}{L.sendNow}
            </button>
          </>
        ) : (
          <>
            {t === 'cockpit' && loc}
            <button type="button" class="sba-crash__ok" onClick={p.onDismiss} disabled={p.state === 'alerted' && p.sending}>
              {p.state === 'alerted' && p.sending ? 'Sending…' : 'Dismiss'}
            </button>
          </>
        )}
      </footer>
    </div>
  );
}

/** The real crash screen. Mount once on /drive (or app-wide); shows itself when the session leaves idle. */
export function CrashOverlay({ theme, contained }: { theme?: ThemeId; contained?: boolean }) {
  const c = useCrash();
  const [, tick] = useState(0);
  useEffect(() => { // the session emits every second during a countdown; this keeps the number fresh between emits too
    if (c.state !== 'countdown') return;
    const id = setInterval(() => tick((n) => n + 1), 250);
    return () => clearInterval(id);
  }, [c.state]);
  if (c.state === 'idle') return null;
  const l = gpsState.last;
  return (
    <CrashView state={c.state} secondsLeft={c.remainingS()} kind={c.event?.kind ?? null}
      position={l ? { lat: l.lat, lon: l.lon, acc_m: l.acc_m } : null} atEpochMs={c.eventEpochMs}
      sending={c.sending} alert={c.lastAlert ? { ok: c.lastAlert.ok, status: c.lastAlert.status, error: c.lastAlert.error } : null}
      onOk={() => c.imOk()} onSend={() => { void c.sendNow(); }} onDismiss={() => c.dismiss()} contained={contained} theme={theme} />
  );
}
