// The drafts' hazard pop-up: icon + title + detail + severity. Springy in (vivid's spring, cockpit's blur-in, sign's
// drop from the status bar), auto-dismiss after ~2.5 s, never a modal (role=status, no focus steal, no backdrop).
// Position it yourself (it is a block; the slot is pointer-events: none so taps reach the map below).
import { useEffect, useState } from 'preact/hooks';
import { useTheme } from '../theme/theme';
import type { HazardKind, ThemeId } from '../theme/themes';
import { HazardIcon, Severity } from './icons';

export interface HazardPop { id: string | number; kind: HazardKind; title: string; detail?: string; grade?: 1 | 2 | 3 | null }

/** "a · b" -> a<dot>b with a drawn separator dot (draft 3's .sep; font middots sit unevenly in Overpass). */
export function withSeps(text: string) {
  const parts = text.split(/\s*[·\u2022]\s*/);
  return parts.map((p, i) => (i === 0 ? p : <><i class="sba-sep" aria-hidden="true" />{p}</>));
}

export interface HazardToastProps {
  pop: HazardPop | null;
  durationMs?: number;     // default 2500; 0 = stay until pop changes (gallery)
  onDone?: () => void;
  theme?: ThemeId;
  age?: string;            // the right-hand chip (vivid/sign); default "now"
}

export function HazardToast({ pop, durationMs = 2500, onDone, theme, age = 'now' }: HazardToastProps) {
  const cur = useTheme();
  const t = theme ?? cur;
  const [shown, setShown] = useState<HazardPop | null>(pop);
  const [leaving, setLeaving] = useState(false);

  useEffect(() => {
    if (!pop) { setShown(null); return; }
    setShown(pop);
    setLeaving(false);
    if (!durationMs) return;
    const a = setTimeout(() => setLeaving(true), durationMs);
    const b = setTimeout(() => { setShown(null); onDone?.(); }, durationMs + 260);
    return () => { clearTimeout(a); clearTimeout(b); };
  }, [pop?.id, durationMs]);

  return (
    <div class="sba-toast-slot" role="status" aria-live="polite">
      {shown && (
        <div key={shown.id} class={`sba-toast sba-toast--${shown.kind}${leaving ? ' is-leaving' : ''}`} data-theme={t}
          style={{ '--k': `var(--sba-${shown.kind})` }}>
          <span class="sba-toast__icon">
            <HazardIcon kind={shown.kind} theme={t} size={t === 'cockpit' ? 30 : t === 'vivid' ? 50 : 56} />
          </span>
          <span class="sba-toast__text">
            <b>{shown.title}</b>
            <span class="sba-toast__meta">
              {t !== 'cockpit' && shown.grade ? <Severity grade={shown.grade} theme={t} size={t === 'sign' ? 1.15 : 1.1} /> : null}
              {shown.detail && <span aria-label={shown.detail}>{withSeps(shown.detail)}</span>}
            </span>
          </span>
          {t === 'cockpit'
            ? (shown.grade ? <Severity grade={shown.grade} theme={t} size={1.5} class="sba-toast__sev" /> : null)
            : <span class="sba-toast__age">{age}</span>}
        </div>
      )}
    </div>
  );
}
