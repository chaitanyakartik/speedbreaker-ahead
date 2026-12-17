// Desk-demo check (SPEC §5.6 F9 acceptance: "a laptop visitor hears a warning within 2 clicks").
// Needs the BUILT app served: `cd web && npx vite build && npx vite preview --port 8752` (no API needed: /demo opens on
// its built-in SIMULATED track and pack). Run: SBA_E2E_URL=http://127.0.0.1:8752 node e2e/demo.spec.mjs
// speechSynthesis is replaced by a recorder in the page, so the test hears what the placeholder voice would say.
import { createRequire } from 'node:module';
import { execSync } from 'node:child_process';

const require = createRequire(import.meta.url);
function loadPlaywright() { // same lookup as record.spec.mjs: a global install, never an npm dependency
  try { return require('playwright'); } catch { /* not local */ }
  const root = execSync('npm root -g').toString().trim();
  for (const p of [`${root}/playwright`, '/opt/node-tools/node_modules/playwright']) {
    try { return require(p); } catch { /* next */ }
  }
  throw new Error('playwright not found (expected a global install)');
}
const { chromium } = loadPlaywright();

const URL = process.env.SBA_E2E_URL ?? 'http://127.0.0.1:8752';
const fails = [];
const check = (ok, msg) => { console.log(`${ok ? 'PASS' : 'FAIL'} ${msg}`); if (!ok) fails.push(msg); };

const browser = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required'] });
const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
await ctx.addInitScript(() => {
  window.__said = [];
  const fake = {
    speaking: false, pending: false, paused: false,
    speak(u) { window.__said.push(u.text); setTimeout(() => { u.onstart?.(); u.onend?.(); }, 50); },
    cancel() {}, pause() {}, resume() {}, getVoices() { return []; },
    addEventListener() {}, removeEventListener() {},
  };
  Object.defineProperty(window, 'speechSynthesis', { value: fake, configurable: true });
});
const page = await ctx.newPage();
const errors = [];
page.on('pageerror', (e) => errors.push(e.message));
await page.goto(`${URL}/demo`, { waitUntil: 'domcontentloaded' });
check(await page.getByText('REPLAY', { exact: true }).first().isVisible(), 'REPLAY label visible');
check((await page.content()).includes('SIMULATED'), 'built-in track labelled SIMULATED');
await page.getByText('4×').first().click();                 // click 1: speed (optional)
await page.getByText('Hear it').first().click();            // click 2
let said = [];
for (let i = 0; i < 60 && !said.some((t) => /Speed breaker|Bump/.test(t)); i++) {
  await page.waitForTimeout(500);
  said = await page.evaluate(() => window.__said.slice());
}
console.log('said:', JSON.stringify(said.slice(0, 6)));
check(said.some((t) => /^Speed breaker in \d+ metres\./.test(t) || /^Bump in \d+ metres\./.test(t)),
  'a first-call warning is spoken within 2 clicks');
check(errors.length === 0, `no page errors ${JSON.stringify(errors.slice(0, 3))}`);
await browser.close();
if (fails.length) { console.log(`\n${fails.length} FAILED`); process.exit(1); }
console.log('\nALL PASS (SIMULATED track and pack)');
