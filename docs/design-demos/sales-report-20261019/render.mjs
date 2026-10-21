// Offline visual prototypes only; reuse the project's installed Playwright and Edge.
import assert from 'node:assert/strict';
import { readFile, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { chromium } from '../../../apps/web/node_modules/playwright/index.mjs';

const root = new URL('./', import.meta.url);
const runtime = process.argv.includes('--runtime');
const fixture = JSON.parse((await readFile(new URL('demo-data.json', root), 'utf8')).replace(/^\uFEFF/, ''));
assert.equal(fixture.synthetic, true);
assert.equal(fixture.daily_amounts.length, 30);
assert.equal(fixture.daily_amounts.reduce((a, b) => a + b, 0), fixture.current_amount);
for (const rows of [fixture.customers, fixture.products]) {
  assert.equal(rows.reduce((a, b) => a + b.current, 0), fixture.current_amount);
  assert.equal(rows.reduce((a, b) => a + b.previous, 0), fixture.previous_amount);
  assert.equal(rows.reduce((a, b) => a + b.delta, 0), fixture.amount_delta);
}
assert.equal(`+${((fixture.current_amount / fixture.previous_amount - 1) * 100).toFixed(1)}%`, fixture.amount_rate_display);
assert.equal(`+${((fixture.current_orders / fixture.previous_orders - 1) * 100).toFixed(1)}%`, fixture.orders_rate_display);

const logo = await readFile(new URL('../../../apps/web/src/assets/dhe-brand-seal-transparent.png', root));
const logoUri = `data:image/png;base64,${logo.toString('base64')}`;
const files = runtime ? ['runtime-preview', 'runtime-export'] : ['a-brief', 'b-financial', 'c-editorial'];
const results = [];
const browser = await chromium.launch({
  executablePath: 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  headless: true,
});
try {
  for (const name of files) {
    const url = new URL(`${name}.html`, root);
    const html = (await readFile(url, 'utf8')).replaceAll('__DHE_LOGO_DATA_URI__', logoUri);
    await writeFile(url, html, 'utf8');
    const context = await browser.newContext({ viewport: { width: 1440, height: 1040 }, offline: true });
    const page = await context.newPage();
    const errors = [];
    const external = [];
    page.on('pageerror', error => errors.push(String(error)));
    page.on('request', request => { if (/^https?:/.test(request.url())) external.push(request.url()); });
    await page.goto(url.href, { waitUntil: 'load' });
    await page.evaluate(() => document.fonts.ready);
    const body = await page.locator('body').innerText();
    if (runtime) {
      assert.match(body, /自动化验收样例/);
      assert.match(body, /销售经营报告/);
      assert.match(body, /销售订单数/);
      assert.match(body, /趋势/);
    } else {
      assert.match(body, /合成数据/);
      assert.match(body, /2,486/);
      assert.match(body, /128/);
      assert.match(body, /示意单位/);
    }
    assert.doesNotMatch(body, /\?{3}/, `${name}: lost Chinese text`);
    assert.doesNotMatch(html, /__DHE_LOGO_DATA_URI__/);
    const measurements = [];
    for (const width of [1440, 1920]) {
      await page.setViewportSize({ width, height: 1040 });
      const size = await page.evaluate(() => ({
        width: innerWidth,
        scrollWidth: document.documentElement.scrollWidth,
        height: document.documentElement.scrollHeight,
        imagesComplete: [...document.images].every(img => img.complete && img.naturalWidth > 0),
      }));
      assert.ok(size.scrollWidth <= width, `${name}: overflow at ${width}`);
      assert.equal(size.imagesComplete, true);
      measurements.push(size);
    }
    await page.setViewportSize({ width: 1440, height: 1040 });
    await page.screenshot({ path: fileURLToPath(new URL(`${name}.png`, root)), fullPage: true });
    await page.screenshot({ path: fileURLToPath(new URL(`${name}-first-screen.png`, root)) });
    const detailCount = await page.locator('details').count();
    if (detailCount) {
      const detail = page.locator('details').first();
      await detail.locator('summary').click();
      assert.equal(await detail.getAttribute('open'), '');
      await detail.locator('summary').click();
    }
    const anchors = await page.locator('a[href^="#"]').evaluateAll(items => items.map(item => item.getAttribute('href')));
    for (const anchor of anchors) {
      if (anchor.length > 1) assert.ok(await page.locator(`[id="${anchor.slice(1)}"]`).count(), `${name}: missing anchor ${anchor}`);
    }
    await page.emulateMedia({ media: 'print' });
    await page.pdf({ path: fileURLToPath(new URL(`${name}.pdf`, root)), format: 'A4', printBackground: true, preferCSSPageSize: true });
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
    results.push({ name, measurements, detailCount, errors, externalRequests: external.length });
    await context.close();
  }
  if (!runtime) {
    const page = await browser.newPage({ viewport: { width: 1640, height: 1060 } });
    await page.goto(new URL('index.html', root).href, { waitUntil: 'load' });
    await page.screenshot({ path: fileURLToPath(new URL('directions.png', root)), fullPage: true });
  }
} finally {
  await browser.close();
}
await writeFile(new URL(runtime ? 'runtime-verification.json' : 'verification.json', root), JSON.stringify({
  checked_at_utc: new Date().toISOString(),
  synthetic: true,
  real_api_requests: 0,
  fixture_checks: 'passed',
  results,
}, null, 2));
console.log(JSON.stringify({ fixture: 'passed', rendered: results.length, viewports: [1440, 1920], externalRequests: 0 }));
