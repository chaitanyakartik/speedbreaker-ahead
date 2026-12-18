// Survey / Map / Warn chip (cockpit: outlined small caps; vivid: blue pill; sign: yellow plate).
import { useTheme } from '../theme/theme';
import { THEMES, type ThemeId } from '../theme/themes';

export type Stage = 'survey' | 'map' | 'warn';

export function StageTag({ stage, theme }: { stage: Stage; theme?: ThemeId }) {
  const cur = useTheme();
  const t = theme ?? cur;
  return <span class={`sba-stage sba-stage--${stage}`} data-theme={t}>{THEMES[t].labels.stage[stage]}</span>;
}
