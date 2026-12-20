// Road Sign icon language: every pictogram is authored SVG, drawn like an IRC warning sign.
// Warning triangle = white field, thick red border, black pictogram. Severity = black supplementary plate with 1-3 yellow bars.

export const C = {
  red: '#D21F26', black: '#121212', white: '#FFFFFF', yellow: '#FFC700', blue: '#0A5BB4', green: '#00703C',
};

const TRI = 'M50 7 C53.5 7 55.6 8.8 57.4 11.9 L93.2 74.6 C95.1 78 94.4 83 88.4 83 L11.6 83 C5.6 83 4.9 78 6.8 74.6 L42.6 11.9 C44.4 8.8 46.5 7 50 7 Z';

const PICTO = {
  // Speed breaker: the IRC hump on a road line.
  breaker: `<path d="M24 69 L36 69 C40.5 69 42.5 50 50 50 C57.5 50 59.5 69 64 69 L76 69 L76 74 L24 74 Z" fill="${C.black}"/>`,
  // Pothole: road line broken by a pit, with two chips of loose asphalt.
  pothole: `<path d="M21 60 L33 60 M67 60 L79 60" stroke="${C.black}" stroke-width="6" stroke-linecap="round"/>
            <path d="M32 59 L37 62 L41 60 L46 63 L50 60 L54 63 L59 60 L63 62 L68 59 C67 70 61 77 50 77 C39 77 33 70 32 59 Z" fill="${C.black}"/>`,
  // Rough road: the IRC "uneven road" wave.
  rough: `<path d="M22 70 C27 70 28 58 33 58 C38 58 39 70 44 70 C49 70 50 58 55 58 C60 58 61 70 66 70 C71 70 72 58 78 58" fill="none" stroke="${C.black}" stroke-width="6" stroke-linecap="round"/>`,
  // Crash: exclamation, the generic danger sign.
  danger: `<rect x="45" y="32" width="10" height="30" rx="4" fill="${C.black}"/><circle cx="50" cy="71" r="5.5" fill="${C.black}"/>`,
};

/** Detector mark: filled warning sign. */
export function signSVG(kind, w = 40) {
  return `<svg class="sign" width="${w}" height="${w * 0.9}" viewBox="0 0 100 90" aria-hidden="true">
    <path d="${TRI}" fill="${C.white}" stroke="${C.red}" stroke-width="10" stroke-linejoin="round"/>
    ${PICTO[kind]}</svg>`;
}

/** Passenger tap: hollow sign. Outline only, hi-vis yellow on a black casing, so it reads as "a person put this here". */
export function tapSVG(kind, w = 34) {
  return `<svg class="sign tap" width="${w}" height="${w * 0.9}" viewBox="0 0 100 90" aria-hidden="true">
    <path d="${TRI}" fill="none" stroke="${C.black}" stroke-width="20" stroke-linejoin="round"/>
    <path d="${TRI}" fill="rgba(255,255,255,.18)" stroke="${C.yellow}" stroke-width="10" stroke-linejoin="round"/>
    ${PICTO[kind]}</svg>`;
}

/** Severity plate: grade 1-3 on the app's real scale (slow to 25 / 15 / 10). */
export function sevSVG(grade, w = 30) {
  let bars = '';
  for (let i = 0; i < 3; i++) {
    const on = i < grade;
    bars += `<rect x="${4 + i * 9}" y="3" width="6" height="${6}" rx="1" fill="${on ? C.yellow : '#4a4a4a'}"/>`;
  }
  return `<svg class="sev" width="${w}" height="${w * 0.4}" viewBox="0 0 31 12" aria-hidden="true">
    <rect x="0.5" y="0.5" width="30" height="11" rx="2.5" fill="${C.black}" stroke="${C.white}" stroke-width="1"/>${bars}</svg>`;
}

export function octagonSVG(w = 30, label = true) {
  return `<svg width="${w}" height="${w}" viewBox="0 0 100 100" aria-hidden="true">
    <path d="M30 3 H70 L97 30 V70 L70 97 H30 L3 70 V30 Z" fill="${C.red}" stroke="${C.white}" stroke-width="6"/>
    ${label ? `<rect x="24" y="44" width="52" height="12" rx="2" fill="${C.white}"/>` : ''}</svg>`;
}

export const ICON = {
  speaker: `<svg width="30" height="30" viewBox="0 0 32 32" aria-hidden="true"><path d="M5 12 H10 L17 6 V26 L10 20 H5 Z" fill="#fff"/><path d="M21 11 C23.5 13.5 23.5 18.5 21 21 M24.5 7.5 C29 12 29 20 24.5 24.5" fill="none" stroke="#fff" stroke-width="2.6" stroke-linecap="round"/></svg>`,
  undo: `<svg width="26" height="26" viewBox="0 0 32 32" aria-hidden="true"><path d="M12 7 L5 14 L12 21" fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/><path d="M6 14 H19 C24 14 27 17.5 27 21.5 C27 25.5 24 28 19 28 H14" fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round"/></svg>`,
  pin: `<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2 C7.6 2 4.5 5.3 4.5 9.4 C4.5 14.6 12 22 12 22 C12 22 19.5 14.6 19.5 9.4 C19.5 5.3 16.4 2 12 2 Z" fill="#fff"/><circle cx="12" cy="9.4" r="3" fill="#C8102E"/></svg>`,
  check: `<svg width="40" height="40" viewBox="0 0 40 40" aria-hidden="true"><circle cx="20" cy="20" r="18" fill="#fff"/><path d="M11 20.5 L17.5 27 L29.5 14" fill="none" stroke="#00703C" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  send: `<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 11 L21 3 L13 21 L11 13 Z" fill="none" stroke="#fff" stroke-width="2.2" stroke-linejoin="round"/></svg>`,
  sat: `<svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3.4" fill="currentColor"/><circle cx="12" cy="12" r="8" fill="none" stroke="currentColor" stroke-width="2.2"/><path d="M12 1 V4 M12 20 V23 M1 12 H4 M20 12 H23" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>`,
  wave: `<svg width="16" height="14" viewBox="0 0 24 20" aria-hidden="true"><path d="M1 10 H5 L8 3 L12 17 L16 6 L18 10 H23" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
};
