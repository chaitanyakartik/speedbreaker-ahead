// Shared e2e helpers: find Playwright, open a phone-sized context, log in through the /login page (every page but
// /login is behind the login gate since the integration), synthetic GPS + devicemotion (the same rig as pulse.spec.mjs).
// Everything injected here is SYNTHETIC: a plumbing test, not evidence about real roads.
import { createRequire } from 'node:module';
import { execSync } from 'node:child_process';

const require = createRequire(import.meta.url);

export function loadPlaywright() {
  const tries = [];
  for (const name of ['playwright', 'playwright-core']) {
    tries.push(name);
    if (process.env.SBA_PLAYWRIGHT_DIR) tries.push(`${process.env.SBA_PLAYWRIGHT_DIR}/${name}`);
  }
  try {
    const root = execSync('npm root -g', { stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim();
    tries.push(`${root}/playwright`, `${root}/playwright-core`);
  } catch { /* no npm */ }
  tries.push('/opt/node-tools/node_modules/playwright');
  for (const p of tries) {
    let pw;
    try { pw = require(p); } catch { continue; }
    return { ...pw, chromium: silenced(pw.chromium) };
  }
  throw new Error('playwright not found (install it, or set SBA_PLAYWRIGHT_DIR to a node_modules that has playwright-core)');
}

// Tests must never make sound on the owner's Mac (2026-12-19: crash/warning speech played through the speakers during an
// overnight run). Every browser is launched with --mute-audio, and every context replaces speechSynthesis.speak with a
// silent recorder (window.__sbaSpoken = the texts it would have said; utterance onend still fires).
const SILENT_SPEECH = () => {
  try {
    const ss = window.speechSynthesis;
    if (!ss) return;
    window.__sbaSpoken = [];
    ss.speak = (u) => { window.__sbaSpoken.push(u && u.text); setTimeout(() => { try { u.onstart && u.onstart(); u.onend && u.onend(); } catch { /* none */ } }, 5); };
  } catch { /* no speech */ }
};
function silenced(chromium) {
  if (!chromium || chromium.__sbaSilenced) return chromium;
  const launchOrig = chromium.launch.bind(chromium);
  const wrapped = Object.create(chromium);
  wrapped.__sbaSilenced = true;
  wrapped.launch = async (opts = {}) => {
    const browser = await launchOrig({ ...opts, args: [...(opts.args || []), '--mute-audio'] });
    const newContextOrig = browser.newContext.bind(browser);
    browser.newContext = async (o) => { const c = await newContextOrig(o); await c.addInitScript(SILENT_SPEECH); return c; };
    const newPageOrig = browser.newPage.bind(browser);
    browser.newPage = async (o) => { const pg = await newPageOrig(o); await pg.addInitScript(SILENT_SPEECH); return pg; };
    return browser;
  };
  return wrapped;
}

export async function launch(chromium, headless = true) {
  try { return await chromium.launch({ headless, ...(process.env.SBA_E2E_CHROME === '1' ? { channel: 'chrome' } : {}) }); } catch (e) {
    console.log(`playwright's own Chromium did not launch (${String(e.message).split('\n')[0]}); trying system Chrome`);
    return chromium.launch({ headless, channel: 'chrome' });
  }
}

/** The test login (local dev default, docs/CONTRACTS.md §14). Override with SBA_E2E_USER / SBA_E2E_PASS. */
export const E2E_USER = process.env.SBA_E2E_USER || 'admin123';
export const E2E_PASS = process.env.SBA_E2E_PASS || 'admin123';

/** A 390x844 @2x touch phone with geolocation allowed; optional theme + iOS-style motion permission stub. */
export async function phoneContext(browser, { start, theme, safety = true } = {}) {
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true,
    geolocation: { ...(start ?? { latitude: 12.9716, longitude: 77.5946 }), accuracy: 5 }, permissions: ['geolocation'], acceptDownloads: true,
  });
  await context.addInitScript(({ theme, safety }) => {
    window.__permCalls = 0;
    if (typeof DeviceMotionEvent !== 'undefined') DeviceMotionEvent.requestPermission = async () => { window.__permCalls++; return 'granted'; };
    try {
      if (theme && !localStorage.getItem('sba.theme.e2e-set')) { localStorage.setItem('sba.theme', theme); localStorage.setItem('sba.theme.e2e-set', '1'); }
      if (safety) localStorage.setItem('sba.safety.v1', '1');
    } catch { /* about:blank */ }
  }, { theme: theme ?? null, safety });
  return context;
}

/** Open `path`; the gate sends a logged-out phone to /login?next=…; log in there and land back on `path`. */
export async function loginAndGo(page, base, path = '/') {
  await page.goto(`${base}${path}`, { waitUntil: 'load' });
  const form = page.getByTestId('login-form');
  await form.waitFor({ timeout: 10_000 });
  await page.getByTestId('login-user').fill(E2E_USER);
  await page.getByTestId('login-pass').fill(E2E_PASS);
  await page.getByTestId('login-submit').click();
  await page.waitForURL((u) => !u.pathname.startsWith('/login'), { timeout: 10_000 });
}

const R = 6371008.8;
/** Position s metres from start along a straight heading. */
export function along(start, headingDeg, s) {
  const h = (headingDeg * Math.PI) / 180;
  const dn = s * Math.cos(h), de = s * Math.sin(h);
  return {
    latitude: start.latitude + (dn / R) * (180 / Math.PI),
    longitude: start.longitude + (de / (R * Math.cos((start.latitude * Math.PI) / 180))) * (180 / Math.PI),
  };
}

/** ~60 Hz devicemotion with gravity on a tilted axis + Gaussian vertical noise; window.__bump() adds one hump
 *  (a damped 1.8 Hz oscillation, ~4 m/s² peak, ~1.2 s, as pulse.spec.mjs). */
export async function installMotion(page, { tiltDeg = 25, sigma = 0.15 } = {}) {
  await page.evaluate(({ tiltDeg, sigma }) => {
    const w = window;
    if (w.__pump) return;
    const th = (tiltDeg * Math.PI) / 180;
    const u = { x: 0, y: Math.cos(th), z: Math.sin(th) };
    w.__jolt = 0; w.__pulse = null; w.__pulses = []; w.__sigma = sigma;
    w.__bump = () => { w.__pulse = performance.now(); w.__pulses.push({ epoch: Date.now(), mono: performance.now() }); };
    const mk = (ag, a, rr) => {
      try { return new DeviceMotionEvent('devicemotion', { accelerationIncludingGravity: ag, acceleration: a, rotationRate: rr, interval: 16 }); } catch {
        const e = new Event('devicemotion');
        Object.defineProperties(e, { accelerationIncludingGravity: { value: ag }, acceleration: { value: a }, rotationRate: { value: rr }, interval: { value: 16 } });
        return e;
      }
    };
    const gauss = () => { let s = 0; for (let i = 0; i < 12; i++) s += Math.random(); return s - 6; };
    w.__pump = setInterval(() => {
      const n = () => (Math.random() - 0.5) * 0.1;
      let b = w.__sigma * gauss();
      if (w.__pulse != null) {
        const t = (performance.now() - w.__pulse) / 1000;
        if (t > 1.2) w.__pulse = null;
        else b += 6 * Math.exp(-t / 0.35) * Math.sin(2 * Math.PI * 1.8 * t);
      }
      const j = w.__jolt > 0 ? (w.__jolt--, 9 * (w.__jolt % 2 ? 1 : -1)) : 0;
      const g = 9.81 + b;
      window.dispatchEvent(mk({ x: n(), y: g * u.y + n(), z: g * u.z + n() + j }, { x: n(), y: b * u.y + n(), z: b * u.z + n() + j }, { alpha: n(), beta: n(), gamma: n() }));
    }, 1000 / 60);
  }, { tiltDeg, sigma });
}

/** A fake car on a straight road: setGps via CDP, drive(seconds, kmh, { at: {sec: fn} }) one fix a second. */
export function makeCar(context, page, { start = { latitude: 12.9716, longitude: 77.5946 }, headingDeg = 60 } = {}) {
  let cdp = null;
  let s = 0;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const set = async (pos, speed, heading) => {
    cdp ??= await context.newCDPSession(page);
    await cdp.send('Emulation.setGeolocationOverride', { ...pos, accuracy: 5, speed, ...(heading == null ? {} : { heading }) });
  };
  return {
    get metres() { return s; },
    async park(ms = 1200) { for (let q = 0; q < 2; q++) { await set(along(start, headingDeg, s), 0, null); await sleep(ms / 2); } },
    /** Drive `seconds` at `kmh`; `at` maps a second mark to an async action (bump, tap). */
    async drive(seconds, kmh, at = {}) {
      const v = kmh / 3.6;
      const t0 = Date.now();
      const pending = Object.keys(at).map(Number).sort((a, b) => a - b);
      let lastEl = 0;
      while (true) {
        const el = (Date.now() - t0) / 1000;
        if (el >= seconds) break;
        s += v * (el - lastEl); lastEl = el;
        await set(along(start, headingDeg, s), v, headingDeg);
        while (pending.length && el >= pending[0]) await at[pending.shift()]();
        const nextTick = t0 + (Math.floor(el) + 1) * 1000;
        const nextAt = pending.length ? t0 + pending[0] * 1000 : Infinity;
        await sleep(Math.max(5, Math.min(nextTick, nextAt, t0 + seconds * 1000) - Date.now()));
      }
      s += v * (seconds - lastEl);
    },
  };
}

/** Press and hold the centre of a test id for `ms` (HoldButton: 2 s). */
export async function hold(page, testId, ms = 2300) {
  const el = page.getByTestId(testId);
  await el.scrollIntoViewIfNeeded();
  const box = await el.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down(); await new Promise((r) => setTimeout(r, ms)); await page.mouse.up();
}
