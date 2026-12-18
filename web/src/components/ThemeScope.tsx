// Render a subtree in a theme other than the current one (the picker's previews): sets that theme's --sba-* vars and
// fonts inline. Components inside must get the same `theme` prop, since they key their rules on data-theme.
import type { ComponentChildren } from 'preact';
import { THEMES, type ThemeId } from '../theme/themes';

export function themeVars(id: ThemeId): Record<string, string> {
  const t = THEMES[id];
  return { ...t.vars, '--sba-font-ui': t.fontUi, '--sba-font-num': t.fontNum };
}

export function ThemeScope({ theme, children, class: cls = '', style }: { theme: ThemeId; children: ComponentChildren; class?: string; style?: Record<string, string> }) {
  return <div class={`sba-scope ${cls}`} data-theme={theme} style={{ ...themeVars(theme), ...(style ?? {}) }}>{children}</div>;
}
