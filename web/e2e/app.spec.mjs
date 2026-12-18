// The whole app on a phone, end to end, against a FRESH local stack (headless Chrome, synthetic sensors):
//   login admin123 -> home -> Survey: start, drive with 2 humps, tap Speed breaker twice + Good road, Stop ->
//   auto-upload -> the drive is in Past drives as stage survey from "this phone" -> its map shows track + marks;
//   then Live map (stage map): a toast pops, simulateCrash() shows the crash screen, I'm OK dismisses, Stop ->
//   the drive is listed as stage map; then the Warn setup + running screen with the pack served through /packs.
// Runs once per theme (SBA_E2E_THEMES, default cockpit,vivid,sign) and screenshots every screen.
//
//   API: SBA_DATA_DIR=<tmp> SBA_STORAGE=local SBA_STORE=sqlite SBA_WORKFLOW=inproc SBA_WORKFLOW_SYNC=1 \
//        uv run --python 3.12 --extra api uvicorn sba.api.local_server:app --port 44092
//   web: cd web && VITE_API_BASE=/v1 npx vite build --outDir <tmp>/dist && \
//        SBA_PORT_API=44092 npx vite preview --port 44093 --strictPort --bypass-lock --outDir <tmp>/dist
//   SBA_E2E_URL=http://127.0.0.1:44093 SBA_E2E_SHOTS=<dir> node e2e/app.spec.mjs
//
// Env: SBA_E2E_URL, SBA_E2E_SHOTS (shot-<theme>-<screen>.png), SBA_E2E_THEMES, SBA_E2E_HEADED, SBA_PLAYWRIGHT_DIR.
// SYNTHETIC: fake GPS on a straight line + injected devicemotion humps. The drives this uploads are test plumbing and
// must only ever go to a throwaway SBA_DATA_DIR.
import { mkdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { hold, installMotion, launch, loadPlaywright, loginAndGo, makeCar, phoneContext } from './lib.mjs';

const { chromium } = loadPlaywright();
const BASE = process.env.SBA_E2E_URL || 'http://127.0.0.1:44093';
const SHOTS = process.env.SBA_E2E_SHOTS || tmpdir();
const THEMES = (process.env.SBA_E2E_THEMES || 'cockpit,vivid,sign').split(',').map((s) => s.trim()).filter(Boolean);
const HEADED = process.env.SBA_E2E_HEADED === '1';
const KMH = 22;
mkdirSync(SHOTS, { recursive: true });

const fails = [];
const check = (ok, msg) => { console.log(`${ok ? 'PASS' : 'FAIL'} ${msg}`); if (!ok) fails.push(msg); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function shot(page, theme, name, settle = 600) {
  await sleep(settle);
  await page.screenshot({ path: `${SHOTS}/shot-${theme}-${name}.png` });
}

/** Wait until the past-drives list has this drive with a final status. */
async function waitListed(page, driveId, timeoutMs = 60_000) {
  const t0 = Date.now();
  const row = page.locator(`[data-testid="past-drive"][data-drive="${driveId}"]`);
  while (Date.now() - t0 < timeoutMs) {
    if (await row.count()) {
      const st = (await row.getByTestId('past-drive-status').textContent()).trim().toLowerCase();
      if (st === 'processed' || st === 'failed') return row;
    }
    await sleep(1000);
  }
  return row;
}

async function runTheme(browser, theme) {
  console.log(`\n=== theme ${theme} ===`);
  const context = await phoneContext(browser, { theme });
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', (e) => { console.log('PAGE ERROR', e.message); errors.push(e.message); });
  page.on('dialog', (d) => d.accept());
  const car = makeCar(context, page);
  try {
    // ---------- login ----------
    await page.goto(`${BASE}/`, { waitUntil: 'load' });
    await page.getByTestId('login-form').waitFor({ timeout: 10_000 });
    check(new URL(page.url()).pathname === '/login', `[${theme}] logged-out home redirects to /login`);
    await shot(page, theme, 'login', 300);
    await page.getByTestId('login-user').fill('admin123');
    await page.getByTestId('login-pass').fill('wrong');
    await page.getByTestId('login-submit').click();
    await page.getByTestId('login-error').waitFor();
    check(true, `[${theme}] a wrong password shows an error`);
    await loginAndGo(page, BASE, '/');
    await page.getByTestId('home').waitFor();
    check((await page.evaluate(() => document.documentElement.dataset.theme)) === theme, `[${theme}] theme applied app-wide`);

    // ---------- settings: name this phone ----------
    await page.getByTestId('home-settings').click();
    await page.getByTestId('settings-devname').fill(`E2E ${theme} phone`);
    await page.getByTestId('settings-devname-save').click();
    await page.getByTestId('settings-flash').waitFor();
    await shot(page, theme, 'settings');
    await page.locator('a[aria-label="Back"]').click();
    await page.getByTestId('home').waitFor();
    await shot(page, theme, 'home-before');

    // ---------- SURVEY ----------
    await page.getByTestId('stage-survey').click();
    await page.getByTestId('start').waitFor();
    await installMotion(page);
    await car.park();
    await shot(page, theme, 'survey-setup');
    await page.getByTestId('start').click();
    await page.getByTestId('dashcam-no').click();
    await page.getByTestId('timer').waitFor();
    const surveyId = (await page.locator('.record .mono').last().textContent()).trim();
    console.log(`  survey drive ${surveyId}`);
    await sleep(1500);
    const tap = (id) => async () => { await page.getByTestId(id).click(); };
    await car.drive(20, KMH, {
      2: tap('pad-good'),
      6: async () => page.evaluate(() => window.__bump()),
      6.6: tap('pad-breaker'),
      13: async () => page.evaluate(() => window.__bump()),
      13.6: tap('pad-breaker'),
    });
    const vp = page.viewportSize();
    const stopBox = await page.getByTestId('stop').boundingBox();
    const padBox = await page.getByTestId('pad-pothole').boundingBox();
    check(stopBox && stopBox.y + stopBox.height <= vp.height && padBox.y + padBox.height <= vp.height,
      `[${theme}] pad and Stop fit the first screen (stop bottom ${Math.round(stopBox.y + stopBox.height)} <= ${vp.height})`);
    check((await page.getByTestId('pad-breaker').textContent()).includes('2'), `[${theme}] breaker count shows 2`);
    await shot(page, theme, 'survey', 900);
    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
    await shot(page, theme, 'survey-below', 300);
    await page.evaluate(() => window.scrollTo(0, 0));
    // visiting Warn mid-survey must not stop the shared GPS watch (it shows "a drive is recording" instead)
    const fixesOf = async () => Number(((await page.getByTestId('chip-samples').textContent()).match(/(\d+) fixes/) || [0, 0])[1]);
    const f0 = await fixesOf();
    await page.evaluate(() => { history.pushState(null, '', '/drive'); dispatchEvent(new PopStateEvent('popstate')); });
    await page.getByTestId('warn-busy').waitFor({ timeout: 5000 });
    await page.goBack();
    await page.getByTestId('timer').waitFor();
    await car.drive(3, KMH);
    const f1 = await fixesOf();
    check(f1 > f0, `[${theme}] GPS keeps recording after a visit to Warn mid-survey (${f0} -> ${f1} fixes)`);
    await car.park();
    await hold(page, 'stop');
    await page.getByTestId('summary').waitFor({ timeout: 60_000 });
    await page.getByTestId('upload-state').filter({ hasText: /processed|failed/ }).waitFor({ timeout: 90_000 }).catch(() => {});
    const upSurvey = (await page.getByTestId('upload-state').textContent()).trim();
    check(/processed/.test(upSurvey), `[${theme}] survey auto-uploaded and processed (${upSurvey})`);
    await shot(page, theme, 'survey-summary');

    // ---------- past drives ----------
    await page.locator('a', { hasText: 'Home' }).last().click();
    await page.getByTestId('home').waitFor();
    let row = await waitListed(page, surveyId);
    check(await row.count() === 1, `[${theme}] survey drive is in Past drives`);
    check((await row.getAttribute('data-stage')) === 'survey', `[${theme}] listed with stage survey`);
    check((await row.textContent()).toLowerCase().includes('this phone') && (await row.textContent()).includes(`E2E ${theme} phone`)
      && (await row.getAttribute('data-mine')) === '1', `[${theme}] listed as this phone (accent bar), with its name`);
    await page.locator('[data-testid="filter-phone"]').first().click();
    await sleep(800);
    check(await page.locator(`[data-testid="past-drive"][data-drive="${surveyId}"]`).count() === 1, `[${theme}] filter "this phone" keeps it`);
    await page.getByTestId('filter-stage-map').click();
    await sleep(800);
    check(await page.locator(`[data-testid="past-drive"][data-drive="${surveyId}"]`).count() === 0, `[${theme}] filter stage Live map hides it`);
    await page.getByTestId('filter-stage-survey').click();
    await sleep(800);
    await shot(page, theme, 'home-filtered');
    await page.getByTestId('filter-stage-all').click();
    await page.getByTestId('filter-phone-all').click();
    await sleep(800);
    await shot(page, theme, 'home');

    // ---------- drive detail ----------
    await page.locator(`[data-testid="past-drive"][data-drive="${surveyId}"]`).click();
    const dd = page.getByTestId('dd-map');
    await dd.waitFor({ timeout: 10_000 });
    await page.locator('[data-testid="dd-map"][data-map-ready="1"]').waitFor({ timeout: 15_000 });
    const nTrack = Number(await dd.getAttribute('data-track-points'));
    const nLab = Number(await dd.getAttribute('data-marks-label'));
    const nLive = Number(await dd.getAttribute('data-marks-live'));
    const nDet = Number(await dd.getAttribute('data-marks-detection'));
    console.log(`  detail: track ${nTrack} points, marks label ${nLab} live ${nLive} detection ${nDet}`);
    check(nTrack >= 5, `[${theme}] detail map has a track (${nTrack} points)`);
    check(nLab === 2, `[${theme}] detail map has the 2 breaker taps (${nLab})`);
    check(await page.locator('.dd-map .sba-livemap .maplibregl-marker').count() >= nLab, `[${theme}] marks drawn on the map`);
    await shot(page, theme, 'detail', 2000);
    await page.locator('a[aria-label="Back"]').click();
    await page.getByTestId('home').waitFor();

    // ---------- LIVE MAP ----------
    await page.getByTestId('stage-map').click();
    await page.getByTestId('live-setup').waitFor();
    await installMotion(page);
    await car.park();
    await shot(page, theme, 'live-setup');
    await page.getByTestId('start').click();
    await page.getByTestId('live-running').waitFor();
    await sleep(1500);
    let toastAt = null;
    await car.drive(18, KMH, {
      5: async () => page.evaluate(() => window.__bump()),
      12: async () => page.evaluate(() => window.__bump()),
      12.9: async () => { if (await page.locator('.sba-toast').count()) toastAt = Date.now(); },
      6: async () => { if (await page.locator('.sba-toast').count()) toastAt = Date.now(); },
      13.5: async () => { if (await page.locator('.sba-toast').count()) toastAt = Date.now(); },
    });
    const nEvents = await page.evaluate(() => document.querySelectorAll('.sba-livemap .maplibregl-marker').length);
    console.log(`  live: markers on map ${nEvents}, toast seen ${toastAt != null}`);
    check(toastAt != null, `[${theme}] a hazard toast appeared on the live map`);
    // capture a toast for the screenshot: one more hump, shoot right after it ends
    await car.drive(3, KMH, { 0.2: async () => page.evaluate(() => window.__bump()) });
    await page.locator('.sba-toast').waitFor({ timeout: 2500 }).catch(() => {});
    await shot(page, theme, 'live', 150);
    // crash
    await page.evaluate(() => window.sbaSimulateCrash());
    await page.locator('.sba-crash').waitFor({ timeout: 3000 });
    check(true, `[${theme}] simulateCrash shows the crash screen`);
    await shot(page, theme, 'crash', 500);
    await page.locator('.sba-crash__ok').click();
    await sleep(400);
    await shot(page, theme, 'crash-ok', 200);
    await page.locator('.sba-crash__ok').click(); // Dismiss
    await sleep(400);
    check(await page.locator('.sba-crash').count() === 0, `[${theme}] I'm OK, then Dismiss closes the crash screen`);
    await car.park();
    await hold(page, 'stop');
    await page.getByTestId('summary').waitFor({ timeout: 60_000 });
    const liveId = (await page.locator('[data-testid="summary"] .mono').first().textContent()).trim();
    await page.getByTestId('upload-state').filter({ hasText: /processed|failed/ }).waitFor({ timeout: 90_000 }).catch(() => {});
    const upLive = (await page.getByTestId('upload-state').textContent()).trim();
    check(/processed/.test(upLive), `[${theme}] live drive auto-uploaded and processed (${upLive})`);
    await shot(page, theme, 'live-summary');
    await page.locator('a', { hasText: 'Home' }).last().click();
    await page.getByTestId('home').waitFor();
    row = await waitListed(page, liveId);
    check((await row.getAttribute('data-stage')) === 'map', `[${theme}] live drive listed with stage map`);

    // ---------- WARN ----------
    await page.getByTestId('stage-warn').click();
    await page.getByTestId('warn-setup').waitFor();
    await shot(page, theme, 'warn-setup');
    await page.getByTestId('warn-start').click();
    await car.drive(4, KMH);
    const warnText = await page.locator('body').innerText();
    check(/pack \d+ hazards/.test(warnText), `[${theme}] warn loaded the pack through /packs (${(warnText.match(/pack \d+ hazards/) || ['none'])[0]})`);
    await shot(page, theme, 'warn', 300);

    // ---------- gallery ----------
    await page.goto(`${BASE}/gallery`);
    await sleep(1500);
    await shot(page, theme, 'gallery', 300);
    check(errors.length === 0, `[${theme}] no page errors (${errors.length})`);
  } catch (e) {
    fails.push(`[${theme}] ${String(e?.stack ?? e)}`);
    console.log('ERROR', e);
    try { await page.screenshot({ path: `${SHOTS}/shot-${theme}-FAIL.png` }); } catch { /* */ }
  } finally {
    await context.close();
  }
}

const browser = await launch(chromium, !HEADED);
try {
  for (const t of THEMES) await runTheme(browser, t);
} finally {
  await browser.close();
}
if (fails.length) { console.log(`\n${fails.length} FAILED`); for (const f of fails) console.log(` - ${f.split('\n')[0]}`); process.exit(1); }
console.log('\nALL PASS');
