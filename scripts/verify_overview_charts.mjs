/** Browser regression for real overview/chart components with synthetic API data.
 * Run: node scripts/verify_overview_charts.mjs
 * No live API calls or saved login state.
 */
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { chromium } from '../apps/web/node_modules/@playwright/test/index.mjs';
import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';

const root = fileURLToPath(new URL('../', import.meta.url));
const existing = process.argv.includes('--existing-server');
const entry = `
import { createApp, h } from 'vue';
import { createPinia } from 'pinia';
import { createRouter, createMemoryHistory } from 'vue-router';
import Overview from '/src/modules/console/pages/OverviewPage.vue';
import AppShell from '/src/components/AppShell.vue';
import ConsoleLayout from '/src/modules/console/layout/ConsoleLayout.vue';
import { overviewMock } from '/src/modules/console/api/mock/overview.ts';
import { getInstanceByDom } from 'echarts/core';
import '/src/styles/tokens.css';
import '/src/styles/themes.css';
window.chartInstance = getInstanceByDom;
window.fetch = async (url) => {
  if (url !== '/api/admin/overview') throw new Error('Unexpected API: ' + url);
  return new Response(JSON.stringify(overviewMock), { headers: { 'Content-Type': 'application/json' } });
};
const router = createRouter({ history: createMemoryHistory(), routes: [
  { path: '/', component: ConsoleLayout, children: [{ path: '', component: Overview }] },
  { path: '/away', component: { render: () => h('p', 'Away') } },
] });
window.fixtureRouter = router;
createApp(AppShell).use(createPinia()).use(router).mount('#app');
`;
const devMetadata = path.join(root, 'apps/web/node_modules/.vite/deps/_metadata.json');
const cacheBefore = existsSync(devMetadata) ? readFileSync(devMetadata, 'utf8') : null;
const server = await createServer({
  root: path.join(root, 'apps/web'), configFile: path.join(root, 'apps/web/vite.config.ts'),
  logLevel: 'error', server: { host: '127.0.0.1', port: 0, open: false },
  plugins: [{
    name: 'overview-chart-regression',
    resolveId(id) { return id === '/__overview-entry.js' ? '\0chart-test' : null; },
    load(id) { return id === '\0chart-test' ? entry : null; },
    configureServer(vite) {
      vite.middlewares.use('/__chart-test', (_req, res) => {
        res.setHeader('Content-Type', 'text/html; charset=utf-8');
        res.end('<!doctype html><html><meta name="viewport" content="width=device-width,initial-scale=1"><body><div id="app" style="padding:24px"></div><script type="module" src="/__overview-entry.js"></script></body></html>');
      });
    },
  }],
});
let browser;
try {
  assert.notEqual(path.resolve(server.config.cacheDir), path.join(root, 'apps/web/node_modules/.vite'), 'Visual checks must isolate the running dev-server cache');
  console.log(JSON.stringify({ fixtureCache: server.config.cacheDir }));
  await server.listen();
  const origin = existing ? 'http://127.0.0.1:5173' : `http://127.0.0.1:${server.httpServer.address().port}`;
  const chrome = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
  browser = await chromium.launch({ headless: true, ...(existsSync(chromium.executablePath()) ? {} : { executablePath: chrome }) });
  const page = await browser.newPage();
  await page.route('**/*', route => new URL(route.request().url()).origin === origin
    && !new URL(route.request().url()).pathname.startsWith('/api/') ? route.continue() : route.abort());
  if (existing) {
    const sources = await Promise.all(['/src/modules/console/components/ChartPanel.vue', '/src/stores/auth.ts', '/src/components/AppShell.vue']
      .map(async file => (await (await fetch(origin + file)).text())));
    const modules = Object.fromEntries(Object.entries({ vue: 'vue', pinia: 'pinia', 'vue-router': 'vue-router', 'echarts/core': 'echarts_core' })
      .map(([name, file]) => [name, sources.join('\n').match(new RegExp(`"([^" ]*/${file}\\.js\\?v=[a-z0-9]+)"`))[1]]));
    const transformed = entry.replace(/from '([^']+)'/g, (match, name) => modules[name]
      ? `from '${modules[name]}'` : match);
    await page.route('**/__chart-test', route => route.fulfill({ contentType: 'text/html', body:
      '<!doctype html><html><meta name="viewport" content="width=device-width,initial-scale=1"><body><div id="app"></div><script type="module" src="/__overview-entry.js"></script></body></html>' }));
    await page.route('**/__overview-entry.js', route => route.fulfill({ contentType: 'application/javascript', body: transformed }));
  }
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const output = path.join(root, 'logs/overview-charts');
  mkdirSync(output, { recursive: true });
  for (const width of [1920, 390]) {
    await page.setViewportSize({ width, height: 1000 });
    await page.goto(`${origin}/__chart-test`, { waitUntil: 'networkidle' });
    for (const action of ['initial', 'refresh', 'remount']) {
      if (action === 'refresh') await page.getByRole('button', { name: '刷新', exact: true }).click();
      if (action === 'remount') {
        await page.evaluate(() => window.fixtureRouter.push('/away'));
        await page.evaluate(() => window.fixtureRouter.push('/'));
      }
      await page.waitForFunction(() => document.querySelectorAll('.chart canvas').length === 2).catch(error => {
        console.log(JSON.stringify({ errors }));
        throw error;
      });
      // Finish chart animations deterministically before pixel checks/screenshots.
      await page.locator('.chart').evaluateAll(elements => elements.forEach(el =>
        window.chartInstance(el).setOption({ animation: false })));
      const charts = await page.locator('.chart').evaluateAll(elements => elements.map(el => {
        const instance = window.chartInstance(el);
        const canvas = el.querySelector('canvas');
        return { width: instance?.getWidth(), height: instance?.getHeight(),
          series: instance?.getOption().series?.map(s => s.type),
          painted: !!canvas && canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data.some((v, i) => i % 4 === 3 && v > 0),
        };
      }));
      console.log(JSON.stringify({ width, action, charts, errors }));
      await page.screenshot({ path: path.join(output, `${width}-${action}.png`), fullPage: true });
      assert.equal(charts.length, 2);
      for (const chart of charts) {
        assert.ok(chart.width > 100 && chart.height >= 250, 'Chart has a usable drawing area');
        assert.ok(chart.painted, 'Chart must draw visible pixels');
      }
      assert.deepEqual(charts.map(c => c.series), [['bar', 'line', 'line'], ['pie']]);
      assert.deepEqual(errors, [], 'No browser runtime errors');
    }
  }
  if (cacheBefore !== null) assert.equal(readFileSync(devMetadata, 'utf8'), cacheBefore, 'Visual checks must not rewrite the dev-server dependency cache');
} finally {
  await browser?.close();
  await server.close();
}
