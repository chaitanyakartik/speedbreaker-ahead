// Speak on/off toggle (all three drafts put it next to Hold to stop).
import { useTheme } from '../theme/theme';
import { THEMES, type ThemeId } from '../theme/themes';
import { UiIcon } from './icons';

export function SpeakToggle({ on, onToggle, theme }: { on: boolean; onToggle: () => void; theme?: ThemeId }) {
  const cur = useTheme();
  const t = theme ?? cur;
  const L = THEMES[t].labels;
  return (
    <button type="button" class={`sba-speak${on ? ' is-on' : ''}`} data-theme={t} aria-pressed={on} onClick={onToggle}>
      <UiIcon name={on ? 'speak' : 'mute'} theme={t} size={t === 'cockpit' ? 28 : 30} />
      {t === 'cockpit' ? <span>{L.speak}</span> : <span class="sba-speak__txt">{L.speak}<b>{on ? 'On' : 'Off'}</b></span>}
    </button>
  );
}
