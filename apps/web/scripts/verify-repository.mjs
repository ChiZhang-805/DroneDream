import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';
import { PNG } from 'pngjs';
import { createServer } from 'vite';

const output = process.argv.find(arg => arg.startsWith('--output='))?.slice(9);
if (output) await mkdir(output, { recursive: true });
process.env.VITE_SUPABASE_URL = 'https://local-build.invalid';
process.env.VITE_SUPABASE_PUBLISHABLE_KEY = 'local-build-placeholder';
process.env.VITE_PUBLIC_DEMO_CONSOLE = 'false';
process.env.VITE_DRONEDREAM_EDITION = 'autonomy';
process.env.VITE_API_BASE_URL = 'http://127.0.0.1:5292/api/v1';
const root = fileURLToPath(new URL('..', import.meta.url));
const server = await createServer({
  root,
  server: { host: '127.0.0.1', port: 5292, strictPort: true },
  logLevel: 'error',
});

async function openLibrary(page, kind) {
  await page.goto('http://127.0.0.1:5292/autonomy/' + kind + '?docsPreview=1', { waitUntil: 'networkidle' });
  const cards = page.locator('.autonomy-repository-grid > article');
  await cards.nth(5).waitFor();
  assert.equal(await cards.count(), 6, kind);
  await page.evaluate(() => {
    document.querySelector('.account-dialog-backdrop')?.remove();
    document.querySelectorAll('[inert]').forEach(el => el.removeAttribute('inert'));
  });
  return cards;
}

// A visible canvas may still contain only the clear color on the first frame.
async function checkCanvas(canvas, label) {
  await canvas.waitFor();
  const deadline = Date.now() + 10000;
  do {
    const { data } = PNG.sync.read(await canvas.screenshot());
    const colors = new Set();
    const stride = Math.max(1, Math.floor(data.length / 8000)) * 4;
    for (let index = 0; index < data.length; index += stride) {
      colors.add(data.readUInt32BE(index));
      if (colors.size > 24) return;
    }
    await new Promise(resolve => setTimeout(resolve, 150));
  } while (Date.now() < deadline);
  assert.fail(label + ' canvas did not render visible geometry');
}

async function verifyLayout(browser, width, height, locale) {
  const context = await browser.newContext({ viewport: { width, height }, colorScheme: 'light' });
  try {
    await context.addInitScript(language => localStorage.setItem('drone-dream:locale', language), locale);
    const page = await context.newPage();
    const capture = async name => {
      if (output) await page.screenshot({ path: output + '/' + [width, locale, name].join('-') + '.png' });
    };
    const cards = await openLibrary(page, 'aircraft');
    assert.equal(await page.getByText(/Aircraft Pending|无人机待添加/).count(), 0);
    const rects = await cards.evaluateAll(nodes => nodes.slice(0, 4).map(node => {
      const { x, y, width, height } = node.getBoundingClientRect();
      return { x, y, width, height };
    }));
    assert(rects.length >= 4);
    if (width > 1050) {
      assert(Math.abs(rects[0].y - rects[2].y) < 1);
      assert(rects[1].x > rects[0].x);
      assert(rects[3].y > rects[0].y);
    }
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await capture('aircraft');
    await cards.first().locator('.autonomy-repository-card-surface').dblclick();
    const dialog = page.locator('.autonomy-repository-dialog');
    await checkCanvas(dialog.locator('canvas'), 'aircraft');
    const details = await dialog.evaluate(el => ({
      rows: el.querySelectorAll('dl > div').length,
      width: el.getBoundingClientRect().width,
      height: el.getBoundingClientRect().height,
    }));
    assert(details.rows >= 10);
    assert(details.width <= width);
    assert(details.height <= height);
    await capture('details');

    const maps = await openLibrary(page, 'maps');
    const columns = await page.locator('.autonomy-repository-grid').evaluate(
      el => getComputedStyle(el).gridTemplateColumns.split(' ').length,
    );
    assert.equal(columns, width > 1050 ? 3 : 1);
    if (width === 1440 && locale === 'en') {
      for (const [index, card] of (await maps.all()).entries()) {
        await card.locator('.autonomy-repository-card-surface').dblclick();
        await checkCanvas(dialog.locator('canvas'), 'map ' + (index + 1));
        await dialog.locator(':scope > header button').click();
        await dialog.waitFor({ state: 'hidden' });
      }
    }
    await capture('maps');
    return { width, height, locale, rects, details, columns };
  } finally {
    await context.close();
  }
}

let browser;
const results = [];
try {
  await server.listen();
  browser = await chromium.launch({
    channel: process.platform === 'win32' ? 'msedge' : undefined,
    headless: true,
  });
  for (const [width, height] of [[1440, 900], [2560, 1440], [390, 844]]) {
    for (const locale of ['en', 'zh-CN']) {
      results.push(await verifyLayout(browser, width, height, locale));
    }
  }
  if (output) await writeFile(output + '/verification.json', JSON.stringify(results, null, 2));
  console.log(JSON.stringify({ cases: results.length, passed: true }));
} finally {
  await browser?.close();
  await server.close();
}
