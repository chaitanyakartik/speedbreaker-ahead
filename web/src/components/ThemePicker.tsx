// Compact picker: the three themes as radio cards, each with a mini preview drawn in that theme (ground, a hazard mark,
// the theme's speed treatment). Calls setTheme(); the choice persists (localStorage 'sba.theme').
import { setTheme, useTheme } from '../theme/theme';
import { THEMES, THEME_IDS, type ThemeId } from '../theme/themes';
import { HazardIcon } from './icons';
import { ThemeScope } from './ThemeScope';

function Preview({ id }: { id: ThemeId }) {
  const sw = THEMES[id].swatch;
  return (
    <ThemeScope theme={id} class="sba-picker__preview" style={{ background: sw[0] }}>
      <span class="sba-picker__road" aria-hidden="true" />
      <span class="sba-picker__mark"><HazardIcon kind="breaker" theme={id} size={id === 'sign' ? 30 : 26} variant={id === 'cockpit' ? 'filled' : 'plain'} /></span>
      <span class="sba-picker__mark2"><HazardIcon kind="pothole" theme={id} size={id === 'sign' ? 24 : 20} variant={id === 'cockpit' ? 'filled' : 'plain'} /></span>
      <span class={`sba-picker__speed sba-picker__speed--${id}`} aria-hidden="true">27</span>
    </ThemeScope>
  );
}

export function ThemePicker({ class: cls = '', onPick }: { class?: string; onPick?: (id: ThemeId) => void }) {
  const cur = useTheme();
  return (
    <div class={`sba-picker ${cls}`} data-theme={cur} role="radiogroup" aria-label="Look">
      {THEME_IDS.map((id) => (
        <button key={id} type="button" role="radio" aria-checked={cur === id} class={`sba-picker__opt${cur === id ? ' is-on' : ''}`}
          onClick={() => { setTheme(id); onPick?.(id); }}>
          <Preview id={id} />
          <span class="sba-picker__name">{THEMES[id].name}</span>
        </button>
      ))}
    </div>
  );
}
