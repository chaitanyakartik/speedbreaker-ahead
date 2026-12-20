// Icon language: road-PROFILE glyphs. Every hazard is drawn as the side view of the road surface,
// one 1.75 stroke on a 24 grid, round caps. Hump up = breaker, dip down = pothole.
const S = (body, extra = '') =>
  `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" ${extra}>${body}</svg>`;

export const ICON = {
  breaker: S('<path d="M2.5 16.5h3.2c2.2 0 2.9-7.5 6.3-7.5s4.1 7.5 6.3 7.5h3.2"/><path d="M8.5 19.5h7" opacity=".45"/>'),
  pothole: S('<path d="M2.5 8.5h3.2c2.2 0 2.9 7.5 6.3 7.5s4.1-7.5 6.3-7.5h3.2"/><path d="M10 19.5h4" opacity=".45"/>'),
  bump: S('<path d="M4 15.5h4.5c1.4 0 1.9-3.5 3.5-3.5s2.1 3.5 3.5 3.5H20"/>'),
  rough: S('<path d="M2.5 13l2.2-3 2.3 5 2.2-5 2.3 5 2.2-5 2.3 5 2.2-5 2.3 3"/>'),
  good: S('<path d="M2.5 12h19"/><path d="M2.5 16.5h19" opacity=".35"/>'),
  speaker: S('<path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path d="M15.5 9a4.2 4.2 0 0 1 0 6"/><path d="M18 6.5a7.8 7.8 0 0 1 0 11"/>'),
  stop: S('<rect x="6.5" y="6.5" width="11" height="11" rx="1.5"/>'),
  undo: S('<path d="M9 7.5 5 11.5l4 4"/><path d="M5 11.5h9.5a4.5 4.5 0 0 1 0 9H12"/>'),
  gps: S('<circle cx="12" cy="12" r="4"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3"/>'),
  sensor: S('<path d="M2.5 12h3l2-5 3 10 3-12 3 9 1.5-2h3.5"/>'),
  pin: S('<path d="M12 21s-6.5-6.2-6.5-11a6.5 6.5 0 0 1 13 0c0 4.8-6.5 11-6.5 11z"/><circle cx="12" cy="10" r="2.3"/>'),
  crash: S('<path d="M12 3.5 21.5 20h-19z"/><path d="M12 10v4.5"/><path d="M12 17.3v.1" stroke-width="2.4"/>'),
  send: S('<path d="M4 12 20 4l-5 16-3.5-6.5z"/><path d="M11.5 13.5 20 4"/>'),
};

// Severity: three short ticks, filled count = severity (1-3). Shape, never hue.
export const sevTicks = (n) =>
  `<span class="sev" aria-label="severity ${n}">${[1, 2, 3].map((i) => `<i class="${i <= n ? 'on' : ''}"></i>`).join('')}</span>`;
