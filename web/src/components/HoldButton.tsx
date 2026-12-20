// Hold-to-stop (2 s): pointer events, progress fills while held, releasing early cancels. Keyboard: hold Space/Enter.
// cockpit = dark panel, red hairline border, red fill + dashed rail; vivid = coral chunky button with a ring that fills;
// sign = red plate with inset white border and the Stop octagon, fill sweeps left to right.
import { useEffect, useRef, useState } from 'preact/hooks';
import { useTheme } from '../theme/theme';
import { THEMES, type ThemeId } from '../theme/themes';
import { Octagon, UiIcon } from './icons';
import { withSeps } from './HazardToast';

export interface HoldButtonProps {
  onHold: () => void;
  label?: string;          // default: theme's "Hold to stop"
  hint?: string | null;    // second line (vivid/sign); null hides it
  holdMs?: number;         // default 2000
  compact?: boolean;       // shorter, for the survey footer
  disabled?: boolean;
  theme?: ThemeId;
  /** Gallery only: freeze the fill at this fraction (0..1). */
  previewProgress?: number;
}

export function HoldButton({ onHold, label, hint, holdMs = 2000, compact = false, disabled = false, theme, previewProgress }: HoldButtonProps) {
  const cur = useTheme();
  const t = theme ?? cur;
  const L = THEMES[t].labels;
  const [p, setP] = useState(0);
  const start = useRef<number | null>(null);
  const raf = useRef<number | null>(null);
  const fired = useRef(false);
  const cb = useRef(onHold);
  cb.current = onHold;

  const stop = () => {
    if (raf.current != null) cancelAnimationFrame(raf.current);
    raf.current = null;
    start.current = null;
    if (!fired.current) setP(0);
  };
  const tick = () => {
    if (start.current == null) return;
    const f = Math.min(1, (performance.now() - start.current) / holdMs);
    setP(f);
    if (f >= 1) {
      fired.current = true;
      stop();
      try { navigator.vibrate?.(40); } catch { /* iOS has none */ }
      cb.current();
      setTimeout(() => { fired.current = false; setP(0); }, 400);
      return;
    }
    raf.current = requestAnimationFrame(tick);
  };
  const begin = () => {
    if (disabled || start.current != null) return;
    fired.current = false;
    start.current = performance.now();
    raf.current = requestAnimationFrame(tick);
  };
  useEffect(() => stop, []);

  const shown = previewProgress ?? p;
  const text = label ?? L.holdToStop;
  const sub = hint === null ? null : (hint ?? L.holdHint);
  const R = 19, CIRC = 2 * Math.PI * R;
  return (
    <button type="button" class={`sba-hold${compact ? ' sba-hold--compact' : ''}${shown > 0 ? ' is-holding' : ''}`} data-theme={t}
      disabled={disabled} aria-label={`${text}: press and hold ${holdMs / 1000} seconds`}
      style={{ '--p': String(shown) }}
      onPointerDown={(e) => { try { (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId); } catch { /* ok */ } begin(); }}
      onPointerUp={stop} onPointerCancel={stop} onLostPointerCapture={stop} onContextMenu={(e) => e.preventDefault()}
      onKeyDown={(e) => { if ((e.key === ' ' || e.key === 'Enter') && !e.repeat) { e.preventDefault(); begin(); } }}
      onKeyUp={(e) => { if (e.key === ' ' || e.key === 'Enter') stop(); }}
      onBlur={stop}>
      <span class="sba-hold__fill" aria-hidden="true" />
      {t === 'cockpit' && <UiIcon name="stop" theme={t} size={24} class="sba-hold__ic" />}
      {t === 'vivid' && (
        <span class="sba-hold__ring" aria-hidden="true">
          <svg viewBox="0 0 44 44"><circle cx="22" cy="22" r={R} class="track" />
            <circle cx="22" cy="22" r={R} class="fill" style={{ strokeDasharray: CIRC, strokeDashoffset: CIRC * (1 - shown) }} />
            <rect x="15" y="15" width="14" height="14" rx="4" class="sq" /></svg>
        </span>
      )}
      {t === 'sign' && <span class="sba-hold__oct" aria-hidden="true"><Octagon size={compact ? 40 : 46} /><em>STOP</em></span>}
      <span class="sba-hold__text">
        <b>{text}</b>
        {t !== 'cockpit' && sub && !compact && <small>{withSeps(sub)}</small>}
      </span>
    </button>
  );
}
