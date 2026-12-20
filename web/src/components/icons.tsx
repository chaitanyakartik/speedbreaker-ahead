// Per-theme icon sets, authored SVG only (no emoji, no unicode stand-ins), drawn from the drafts:
//  cockpit (draft 1 icons.js): road-PROFILE line glyphs, one 1.75 stroke on a 24 grid, round caps. Hump = breaker, dip = pothole.
//  vivid   (draft 2 sprite):   chunky solid tokens on a 40 grid, ink on a bright squircle/circle.
//  sign    (draft 3 icons.js): IRC warning triangles (white field, red border, black pictogram), octagon Stop.
// Variants: 'plain' (UI use), 'filled' (a detector / live mark on the map), 'hollow' (a passenger tap: dashed ring,
// outlined token, yellow hollow triangle, per each draft's survey legend).
// Extrapolated (no glyph in the draft, authored in the draft's language): cockpit check; vivid rough/good/bad tokens;
// sign good-road plate and bad-road (= the uneven-road triangle).
import type { JSX } from 'preact';
import type { HazardKind, RoadKind, ThemeId } from '../theme/themes';
import { useTheme } from '../theme/theme';
import '../theme/theme.css';

export type IconKind = HazardKind | RoadKind;
export type IconVariant = 'plain' | 'filled' | 'hollow';
export type UiIconName = 'speak' | 'mute' | 'stop' | 'undo' | 'crash' | 'gps' | 'sensor' | 'pin' | 'send' | 'check' | 'recenter';

const colourVar = (k: IconKind) => `var(--sba-${k})`;

// ---------------------------------------------------------------- cockpit: line glyphs
function CkPath({ name }: { name: IconKind | UiIconName }) {
  switch (name) {
    case 'breaker': return <><path d="M2.5 16.5h3.2c2.2 0 2.9-7.5 6.3-7.5s4.1 7.5 6.3 7.5h3.2" /><path d="M8.5 19.5h7" opacity=".45" /></>;
    case 'pothole': return <><path d="M2.5 8.5h3.2c2.2 0 2.9 7.5 6.3 7.5s4.1-7.5 6.3-7.5h3.2" /><path d="M10 19.5h4" opacity=".45" /></>;
    case 'bump': return <path d="M4 15.5h4.5c1.4 0 1.9-3.5 3.5-3.5s2.1 3.5 3.5 3.5H20" />;
    case 'rough':
    case 'bad': return <path d="M2.5 13l2.2-3 2.3 5 2.2-5 2.3 5 2.2-5 2.3 5 2.2-5 2.3 3" />;
    case 'good': return <><path d="M2.5 12h19" /><path d="M2.5 16.5h19" opacity=".35" /></>;
    case 'speak': return <><path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z" /><path d="M15.5 9a4.2 4.2 0 0 1 0 6" /><path d="M18 6.5a7.8 7.8 0 0 1 0 11" /></>;
    case 'mute': return <><path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z" /><path d="M16 9.5l5 5M21 9.5l-5 5" /></>;
    case 'stop': return <rect x="6.5" y="6.5" width="11" height="11" rx="1.5" />;
    case 'undo': return <><path d="M9 7.5 5 11.5l4 4" /><path d="M5 11.5h9.5a4.5 4.5 0 0 1 0 9H12" /></>;
    case 'gps': return <><circle cx="12" cy="12" r="4" /><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3" /></>;
    case 'sensor': return <path d="M2.5 12h3l2-5 3 10 3-12 3 9 1.5-2h3.5" />;
    case 'pin': return <><path d="M12 21s-6.5-6.2-6.5-11a6.5 6.5 0 0 1 13 0c0 4.8-6.5 11-6.5 11z" /><circle cx="12" cy="10" r="2.3" /></>;
    case 'crash': return <><path d="M12 3.5 21.5 20h-19z" /><path d="M12 10v4.5" /><path d="M12 17.3v.1" stroke-width="2.4" /></>;
    case 'send': return <><path d="M4 12 20 4l-5 16-3.5-6.5z" /><path d="M11.5 13.5 20 4" /></>;
    case 'check': return <path d="M5 12.5l4.5 4.5L19 7.5" />;
    case 'recenter': return <path d="M12 3.5l6.5 16-6.5-3.6-6.5 3.6z" />;
  }
}
function CkSvg({ name, size, stroke = 1.75 }: { name: IconKind | UiIconName; size: number; stroke?: number }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" stroke-width={stroke}
      stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <CkPath name={name} />
    </svg>
  );
}

// ---------------------------------------------------------------- vivid: chunky tokens (40 grid, one ink colour)
function VvPath({ name }: { name: IconKind | UiIconName }) {
  switch (name) {
    case 'breaker': return <><path d="M7 27.5h26" fill="none" stroke="currentColor" stroke-width="4.2" stroke-linecap="round" /><path d="M10.5 27.5c1.6-8.6 5-12.4 9.5-12.4s7.9 3.8 9.5 12.4z" fill="currentColor" /></>;
    case 'pothole': return <><path d="M9.5 22.5c0-4.6 4.4-7.6 10.8-7.6 6.2 0 10.2 3 10.2 7 0 4.3-4.2 6.7-10.4 6.7-6.4 0-10.6-1.9-10.6-6.1z" fill="currentColor" /><path d="M22 14.6l2.6-4.4M27.4 16.4l3.6-2.2" fill="none" stroke="currentColor" stroke-width="3.2" stroke-linecap="round" /></>;
    case 'bump': return <><path d="M9 26h22" fill="none" stroke="currentColor" stroke-width="4.2" stroke-linecap="round" /><path d="M14.5 26c.8-4.6 2.8-6.6 5.5-6.6s4.7 2 5.5 6.6z" fill="currentColor" /></>;
    case 'rough': return <path d="M7 24c2.2 0 2.6-6 5.2-6s3 6 5.3 6 2.7-6 5.3-6 3 6 5.3 6 2.6-6 4.9-6" fill="none" stroke="currentColor" stroke-width="4.2" stroke-linecap="round" stroke-linejoin="round" />;
    case 'bad': return <path d="M5 27l5-5 5 5 5-5 5 5 5-5 5 5" fill="none" stroke="currentColor" stroke-width="4.2" stroke-linecap="round" stroke-linejoin="round" />;
    case 'good':
    case 'check': return <><circle cx="20" cy="20" r="14" fill="none" stroke="currentColor" stroke-width="4" /><path d="M13.5 20.5l4.6 4.5 8.6-9" fill="none" stroke="currentColor" stroke-width="4.4" stroke-linecap="round" stroke-linejoin="round" /></>;
    case 'speak': return <><path d="M6.5 15.8h5.3L20 9.2v21.6l-8.2-6.6H6.5z" fill="currentColor" /><path d="M25.8 14.3a7.7 7.7 0 0 1 0 11.4M30.3 10a13.8 13.8 0 0 1 0 20" fill="none" stroke="currentColor" stroke-width="3.6" stroke-linecap="round" /></>;
    case 'mute': return <><path d="M6.5 15.8h5.3L20 9.2v21.6l-8.2-6.6H6.5z" fill="currentColor" /><path d="M26 15.5l9 9M35 15.5l-9 9" fill="none" stroke="currentColor" stroke-width="3.6" stroke-linecap="round" /></>;
    case 'stop': return <rect x="13" y="13" width="14" height="14" rx="4" fill="currentColor" />;
    case 'undo': return <><path d="M15 11.7L7.5 19.2 15 26.7" fill="none" stroke="currentColor" stroke-width="4.3" stroke-linecap="round" stroke-linejoin="round" /><path d="M8.3 19.2h15.9a8.3 8.3 0 0 1 0 16.6H20" fill="none" stroke="currentColor" stroke-width="4.3" stroke-linecap="round" /></>;
    case 'gps': return <><circle cx="20" cy="20" r="6.5" fill="currentColor" /><circle cx="20" cy="20" r="14" fill="none" stroke="currentColor" stroke-width="4" /></>;
    case 'sensor': return <path d="M3 20h7.5l5-12.5 10 25 5-12.5H37" fill="none" stroke="currentColor" stroke-width="4.4" stroke-linecap="round" stroke-linejoin="round" />;
    case 'pin': return <><path d="M20 36s-11.7-10.3-11.7-19.3a11.7 11.7 0 0 1 23.4 0C31.7 25.7 20 36 20 36z" fill="currentColor" /><circle cx="20" cy="16.3" r="4.3" fill="var(--sba-pin-hole, #fff)" /></>;
    case 'crash': return <><path d="M20 5.3l15.5 27.2H4.5z" fill="none" stroke="currentColor" stroke-width="4.3" stroke-linejoin="round" /><path d="M20 16v7.7" stroke="currentColor" stroke-width="4.6" stroke-linecap="round" /><circle cx="20" cy="28.3" r="2.6" fill="currentColor" /></>;
    case 'send': return <path d="M6 19L34 6 22 34l-3.4-11.6z" fill="none" stroke="currentColor" stroke-width="4" stroke-linejoin="round" />;
    case 'recenter': return <path d="M20 4.2l12.5 30L20 27.2 7.5 34.2z" fill="currentColor" />;
  }
}
function VvSvg({ name, size }: { name: IconKind | UiIconName; size: number }) {
  return <svg viewBox="0 0 40 40" width={size} height={size} aria-hidden="true"><VvPath name={name} /></svg>;
}

// ---------------------------------------------------------------- sign: IRC triangles (100x90 box)
const C = { red: '#D21F26', black: '#121212', white: '#FFFFFF', yellow: '#FFC700', blue: '#0A5BB4', green: '#00703C' };
const TRI = 'M50 7 C53.5 7 55.6 8.8 57.4 11.9 L93.2 74.6 C95.1 78 94.4 83 88.4 83 L11.6 83 C5.6 83 4.9 78 6.8 74.6 L42.6 11.9 C44.4 8.8 46.5 7 50 7 Z';
function SignPicto({ kind }: { kind: 'breaker' | 'pothole' | 'rough' | 'danger' }) {
  switch (kind) {
    case 'breaker': return <path d="M24 69 L36 69 C40.5 69 42.5 50 50 50 C57.5 50 59.5 69 64 69 L76 69 L76 74 L24 74 Z" fill={C.black} />;
    case 'pothole': return <><path d="M21 60 L33 60 M67 60 L79 60" stroke={C.black} stroke-width="6" stroke-linecap="round" /><path d="M32 59 L37 62 L41 60 L46 63 L50 60 L54 63 L59 60 L63 62 L68 59 C67 70 61 77 50 77 C39 77 33 70 32 59 Z" fill={C.black} /></>;
    case 'rough': return <path d="M22 70 C27 70 28 58 33 58 C38 58 39 70 44 70 C49 70 50 58 55 58 C60 58 61 70 66 70 C71 70 72 58 78 58" fill="none" stroke={C.black} stroke-width="6" stroke-linecap="round" />;
    case 'danger': return <><rect x="45" y="32" width="10" height="30" rx="4" fill={C.black} /><circle cx="50" cy="71" r="5.5" fill={C.black} /></>;
  }
}
/** A warning triangle: filled = white field + red border (detector); hollow = yellow outline on a black casing (tap). */
export function SignTriangle({ picto, size = 40, hollow = false }: { picto: 'breaker' | 'pothole' | 'rough' | 'danger'; size?: number; hollow?: boolean }) {
  return (
    <svg class="sba-sign" width={size} height={Math.round(size * 0.9)} viewBox="0 0 100 90" aria-hidden="true">
      {hollow ? <>
        <path d={TRI} fill="none" stroke={C.black} stroke-width="20" stroke-linejoin="round" />
        <path d={TRI} fill="rgba(255,255,255,.18)" stroke={C.yellow} stroke-width="10" stroke-linejoin="round" />
      </> : <path d={TRI} fill={C.white} stroke={C.red} stroke-width="10" stroke-linejoin="round" />}
      <SignPicto kind={picto} />
    </svg>
  );
}
/** The Stop octagon (draft 3). `label` draws the white bar; text goes on top in CSS if wanted. */
export function Octagon({ size = 30, label = false }: { size?: number; label?: boolean }) {
  return (
    <svg width={size} height={size} viewBox="0 0 100 100" aria-hidden="true">
      <path d="M30 3 H70 L97 30 V70 L70 97 H30 L3 70 V30 Z" fill={C.red} stroke={C.white} stroke-width="6" />
      {label && <rect x="24" y="44" width="52" height="12" rx="2" fill={C.white} />}
    </svg>
  );
}
function SignStud({ size, hollow }: { size: number; hollow: boolean }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="12" cy="12" r="10.5" fill={C.white} />
      <circle cx="12" cy="12" r="8.6" fill={hollow ? C.black : C.yellow} stroke={C.black} stroke-width="3.4" />
      {hollow && <circle cx="12" cy="12" r="5" fill="none" stroke={C.yellow} stroke-width="2.6" />}
    </svg>
  );
}
function SignGoodPlate({ size }: { size: number }) {
  // highway-green informatory plate with the sign-style inset white border; two clean lane lines
  return (
    <svg width={size} height={Math.round(size * 0.9)} viewBox="0 0 100 90" aria-hidden="true">
      <rect x="6" y="9" width="88" height="72" rx="10" fill={C.green} />
      <rect x="11" y="14" width="78" height="62" rx="6" fill="none" stroke={C.white} stroke-width="4" />
      <path d="M24 40 H76" stroke={C.white} stroke-width="7" stroke-linecap="round" />
      <path d="M24 56 H76" stroke={C.white} stroke-width="7" stroke-linecap="round" opacity=".55" />
    </svg>
  );
}
function SignUi({ name, size }: { name: UiIconName; size: number }) {
  switch (name) {
    case 'stop': return <Octagon size={size} />;
    case 'crash': return <SignTriangle picto="danger" size={size} />;
    case 'speak': return <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true"><path d="M5 12 H10 L17 6 V26 L10 20 H5 Z" fill="currentColor" /><path d="M21 11 C23.5 13.5 23.5 18.5 21 21 M24.5 7.5 C29 12 29 20 24.5 24.5" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" /></svg>;
    case 'mute': return <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true"><path d="M5 12 H10 L17 6 V26 L10 20 H5 Z" fill="currentColor" /><path d="M21 12 L28 19 M28 12 L21 19" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" /></svg>;
    case 'undo': return <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true"><path d="M12 7 L5 14 L12 21" fill="none" stroke="currentColor" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round" /><path d="M6 14 H19 C24 14 27 17.5 27 21.5 C27 25.5 24 28 19 28 H14" fill="none" stroke="currentColor" stroke-width="3.2" stroke-linecap="round" /></svg>;
    case 'pin': return <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2 C7.6 2 4.5 5.3 4.5 9.4 C4.5 14.6 12 22 12 22 C12 22 19.5 14.6 19.5 9.4 C19.5 5.3 16.4 2 12 2 Z" fill="currentColor" /><circle cx="12" cy="9.4" r="3" fill="var(--sba-pin-hole, #C8102E)" /></svg>;
    case 'check': return <svg width={size} height={size} viewBox="0 0 40 40" aria-hidden="true"><circle cx="20" cy="20" r="18" fill="#fff" /><path d="M11 20.5 L17.5 27 L29.5 14" fill="none" stroke={C.green} stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round" /></svg>;
    case 'send': return <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true"><path d="M3 11 L21 3 L13 21 L11 13 Z" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linejoin="round" /></svg>;
    case 'gps': return <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3.4" fill="currentColor" /><circle cx="12" cy="12" r="8" fill="none" stroke="currentColor" stroke-width="2.2" /><path d="M12 1 V4 M12 20 V23 M1 12 H4 M20 12 H23" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" /></svg>;
    case 'sensor': return <svg width={size} height={size} viewBox="0 0 24 20" aria-hidden="true"><path d="M1 10 H5 L8 3 L12 17 L16 6 L18 10 H23" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" /></svg>;
    case 'recenter': return <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 L19 19 L12 15.5 L5 19 Z" fill="currentColor" /></svg>;
  }
}

// ---------------------------------------------------------------- public API
export interface HazardIconProps {
  kind: IconKind;
  theme?: ThemeId;
  size?: number;           // px (width; the sign triangle is 0.9 as tall)
  variant?: IconVariant;
  class?: string;
  title?: string;          // accessible name; omitted = decorative
}

/** One hazard / road-state icon in the theme's language. Uses the current theme unless `theme` is given. */
export function HazardIcon({ kind, theme, size = 32, variant = 'plain', class: cls = '', title }: HazardIconProps) {
  const cur = useTheme();
  const t = theme ?? cur;
  const a11y = title ? { role: 'img' as const, 'aria-label': title } : { 'aria-hidden': true as const };
  const base = `sba-hz sba-hz--${kind} sba-hz--${variant} ${cls}`;
  let body: JSX.Element;
  if (t === 'cockpit') {
    if (variant === 'plain') body = <CkSvg name={kind} size={size} />;
    else body = <span class="sba-hz__disc" style={{ width: size, height: size }}><CkSvg name={kind} size={Math.round(size * 0.62)} stroke={2.1} /></span>;
  } else if (t === 'vivid') {
    body = <span class="sba-hz__token" style={{ width: size, height: size }}><VvSvg name={kind} size={Math.round(size * (variant === 'hollow' ? 0.66 : 0.8))} /></span>;
  } else {
    const hollow = variant === 'hollow';
    if (kind === 'bump') body = <SignStud size={Math.round(size * 0.5)} hollow={hollow} />;
    else if (kind === 'good') body = <SignGoodPlate size={size} />;
    else body = <SignTriangle picto={kind === 'bad' ? 'rough' : kind} size={size} hollow={hollow} />;
  }
  return <span class={base} data-theme={t} style={{ color: colourVar(kind) }} {...a11y}>{body}</span>;
}

/** UI glyphs (speak, stop, undo, crash, gps, sensor, pin, send, check, recenter) in the theme's language; colour = currentColor. */
export function UiIcon({ name, theme, size = 24, class: cls = '' }: { name: UiIconName; theme?: ThemeId; size?: number; class?: string }) {
  const cur = useTheme();
  const t = theme ?? cur;
  return (
    <span class={`sba-ui-ic ${cls}`} data-theme={t} aria-hidden="true">
      {t === 'cockpit' ? <CkSvg name={name} size={size} /> : t === 'vivid' ? <VvSvg name={name} size={size} /> : <SignUi name={name} size={size} />}
    </span>
  );
}

/** Severity 1-3: cockpit = three ticks, vivid = three pips, sign = black plate with yellow bars. Shape, never hue. */
export function Severity({ grade, theme, size = 1, class: cls = '' }: { grade: 1 | 2 | 3 | null | undefined; theme?: ThemeId; size?: number; class?: string }) {
  const cur = useTheme();
  const t = theme ?? cur;
  const g = grade ?? 0;
  const label = grade ? `severity ${grade}` : 'severity unknown';
  if (t === 'sign') {
    const w = Math.round(30 * size);
    return (
      <svg class={`sba-sev ${cls}`} data-theme={t} width={w} height={Math.round(w * 0.4)} viewBox="0 0 31 12" role="img" aria-label={label}>
        <rect x="0.5" y="0.5" width="30" height="11" rx="2.5" fill={C.black} stroke={C.white} stroke-width="1" />
        {[0, 1, 2].map((i) => <rect key={i} x={4 + i * 9} y="3" width="6" height="6" rx="1" fill={i < g ? C.yellow : '#4a4a4a'} />)}
      </svg>
    );
  }
  return (
    <span class={`sba-sev ${cls}`} data-theme={t} role="img" aria-label={label} style={{ '--sba-sev-scale': String(size) }}>
      {[1, 2, 3].map((i) => <i key={i} class={i <= g ? 'on' : ''} />)}
    </span>
  );
}
