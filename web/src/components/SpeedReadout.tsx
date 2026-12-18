// Per-theme speed: cockpit = huge thin numeral + KM/H + tick rail; vivid = the bottom-sheet number; sign = the
// speed-limit disc. Reads status.speedKmh unless `kmh` is passed. `compact` = the survey-screen size.
import { useStatus } from '../lib/status';
import { useTheme } from '../theme/theme';
import { THEMES, type ThemeId } from '../theme/themes';

export interface SpeedReadoutProps {
  kmh?: number | null;     // override (gallery/replay); default status.speedKmh
  compact?: boolean;
  scaleMax?: number;       // cockpit rail full scale, km/h (a display choice; default 80)
  theme?: ThemeId;
}

export function SpeedReadout({ kmh, compact = false, scaleMax = 80, theme }: SpeedReadoutProps) {
  const cur = useTheme();
  const st = useStatus();
  const t = theme ?? cur;
  const L = THEMES[t].labels;
  const v = kmh !== undefined ? kmh : st.speedKmh;
  const ok = v != null && Number.isFinite(v);
  const txt = ok ? String(Math.max(0, Math.round(v as number))) : '–';
  const label = ok ? `Speed ${txt} kilometres per hour` : 'Speed unknown';
  // No position fix at all yet (live status, not an override): say so in words, not a dash.
  const noGps = kmh === undefined && !ok && st.gpsAccM == null;
  const cls = `sba-speed${compact ? ' sba-speed--compact' : ''}${noGps ? ' sba-speed--nogps' : ''}`;
  if (noGps) {
    return (
      <div class={cls} data-theme={t} role="status" aria-label="No GPS fix yet" data-testid="speed-nogps">
        <b class="sba-speed__num">No GPS</b>
        {!compact && <span class="sba-speed__unit">{t === 'sign' ? 'Waiting' : 'Waiting for location…'}</span>}
      </div>
    );
  }
  if (t === 'cockpit' && !compact) {
    const frac = ok ? Math.max(0, Math.min(1, (v as number) / scaleMax)) : 0;
    return (
      <div class={cls} data-theme={t} role="img" aria-label={label}>
        <span class="sba-speed__num">{txt}</span>
        <span class="sba-speed__unit">{L.kmh}</span>
        <span class="sba-speed__rail" style={{ '--v': String(frac) }} aria-hidden="true"><i /></span>
      </div>
    );
  }
  return (
    <div class={cls} data-theme={t} role="img" aria-label={label}>
      <b class="sba-speed__num">{txt}</b>
      <span class="sba-speed__unit">{L.kmh}</span>
    </div>
  );
}
