// Navigate (/navigate, docs/CONTRACTS.md §15) end to end against a running API + web server, with screenshots:
// Home shows the Navigate card -> pick Marathahalli (start) and HAL · Old Airport Rd (destination) from the presets ->
// Find roads -> 3 route cards, exactly one recommended, every card tagged "Simulated road quality" -> tap another card
// -> it becomes the selected route. Then the same with a start set by tapping the map.
//
//   SBA_E2E_URL=http://127.0.0.1:44063 SBA_E2E_SHOTS=../results/navigate node e2e/navigate.spec.mjs
//
// Env: SBA_E2E_URL (default http://127.0.0.1:8732), SBA_E2E_SHOTS (folder for PNGs; default <tmp>), SBA_E2E_THEMES
// (comma list, default vivid,cockpit), SBA_E2E_HEADED, SBA_PLAYWRIGHT_DIR, SBA_E2E_CHROME (lib.mjs).
// With the local API the routes are SIMULATED (routes_source) and road quality is always SIMULATED; the breakers come
// from whatever pack that API's data dir holds.
import { mkdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { launch, loadPlaywright, loginAndGo, phoneContext } from './lib.mjs';

const { chromium } = loadPlaywright();
const BASE = process.env.SBA_E2E_URL || 'http://127.0.0.1:8732';
const SHOTS = process.env.SBA_E2E_SHOTS || tmpdir();
const THEMES = (process.env.SBA_E2E_THEMES || 'vivid,cockpit').split(',');
mkdirSync(SHOTS, { recursive: true });

function check(ok, msg) { if (!ok) throw new Error(`FAIL: ${msg}`); console.log(`ok   ${msg}`); }

const browser = await launch(chromium, process.env.SBA_E2E_HEADED !== '1');
try {
  for (const theme of THEMES) {
    const ctx = await phoneContext(browser, { theme });
    const page = await ctx.newPage();
    page.on('pageerror', (e) => console.log(`pageerror: ${e.message}`));
    await loginAndGo(page, BASE, '/');
    await page.getByTestId('stage-navigate').waitFor();
    check(true, `${theme}: Home has the Navigate card`);
    await page.getByTestId('stage-navigate').scrollIntoViewIfNeeded();
    await page.screenshot({ path: `${SHOTS}/navigate-home-${theme}.png` });
    await page.getByTestId('stage-navigate').click();
    await page.waitForSelector('[data-testid=nav-map][data-map-ready="1"]', { timeout: 20_000 });

    await page.locator('[data-testid=nav-preset][data-place=marathahalli]').click();
    await page.locator('[data-testid=nav-preset][data-place=hal]').click();
    check((await page.getByTestId('nav-slot-from').innerText()).includes('Marathahalli'), `${theme}: start = Marathahalli`);
    check((await page.getByTestId('nav-slot-to').innerText()).includes('HAL'), `${theme}: destination = HAL`);
    await page.getByTestId('nav-find').click();
    await page.getByTestId('nav-results').waitFor({ timeout: 25_000 });
    const cards = page.getByTestId('nav-card');
    const n = await cards.count();
    check(n >= 1 && n <= 3, `${theme}: ${n} route cards`);
    check(await page.locator('[data-testid=nav-card][data-recommended="1"]').count() === 1, `${theme}: exactly one recommended`);
    check(await page.getByTestId('nav-sim-quality').count() === n, `${theme}: every card says Simulated road quality`);
    const toMap = () => page.getByTestId('nav-map').evaluate((el) => window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - 12));
    await toMap();
    await page.waitForTimeout(1200); // fitBounds + tiles
    await page.screenshot({ path: `${SHOTS}/navigate-${theme}.png` });
    await page.screenshot({ path: `${SHOTS}/navigate-${theme}-full.png`, fullPage: true });

    // tap a card that is not selected: it becomes the selected route
    const other = page.locator('[data-testid=nav-card][aria-pressed=false]').first();
    if (await other.count()) {
      const id = await other.getAttribute('data-route');
      await other.click();
      check(await page.locator(`[data-testid=nav-card][data-route=${id}]`).getAttribute('aria-pressed') === 'true', `${theme}: tapping Route ${id} selects it`);
      await toMap();
      await page.waitForTimeout(600);
      await page.screenshot({ path: `${SHOTS}/navigate-${theme}-route-${id}.png` });
    }

    // tap-to-pick: the start from a tap on the map
    await page.getByTestId('nav-slot-from').click();
    const box = await page.getByTestId('nav-map').boundingBox();
    await page.mouse.click(box.x + box.width * 0.3, box.y + box.height * 0.6);
    check((await page.getByTestId('nav-slot-from').innerText()).includes('Point on the map'), `${theme}: a map tap sets the start`);
    await ctx.close();
  }
  console.log('PASS navigate');
} finally {
  await browser.close();
}
