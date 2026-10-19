// Render real management pages with synthetic, read-only fixtures.
import { readFileSync, writeFileSync, unlinkSync } from 'node:fs';

const harness = readFileSync(new URL('./verify_theme_suite.mjs', import.meta.url), 'utf8');
const boundary = harness.indexOf('const checks = [];');
if (boundary < 0) throw new Error('Theme verification harness entry is missing');
const temporary = new URL('./.console-card-alignment-check.mjs', import.meta.url);
writeFileSync(temporary, harness.slice(0, boundary)
  .replace('logs/theme-suite-ui-20260911', 'logs/console-card-alignment-20261017') + String.raw`
const observations = [], errors = [], writes = [];
const at = '2026-10-17T00:00:00Z';
const role = { id: 'example-role', key: 'viewer', name: '示例只读角色', description: '仅用于布局验收',
  type: 'BUILTIN', status: 'ACTIVE', protected: true, version: 1, capability_count: 0, member_count: 0,
  created_by: 'example-operator', created_at: at, updated_at: at, actions: {} };
const modelFixtures = {
  '/draft': { draft_id: 'example-draft', revision: 0, connections: [], models: [], purpose_bindings: [], validation_state: 'draft', updated_at: at },
  '/state': { activation_revision: 0, disabled_connection_ids: [] },
  '/environment': { schema_version: 'environment-models.v1', enabled: false, runtime_mode: null, models: [] },
  '/providers': [], '/destinations': [], '/releases': { items: [], next_cursor: null },
};
mkdirSync(output, { recursive: true });
try {
  await server.listen();
  const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
  browser = await chromium.launch({ headless: true, executablePath: process.env.UI_BROWSER_PATH || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' });
  const page = await browser.newPage({ reducedMotion: 'reduce' });
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const url = new URL(route.request().url()), method = route.request().method();
    if (url.origin !== origin) return route.abort();
    if (!url.pathname.startsWith('/api/')) return route.continue();
    if (method !== 'GET') { writes.push(method + ' ' + url.pathname); return route.fulfill({ status: 403, json: {} }); }
    let body = fixtureFor(url.pathname + url.search, method);
    if (url.pathname === '/api/admin/roles') body = { items: [role] };
    if (url.pathname === '/api/admin/capabilities') body = [];
    if (url.pathname === '/api/admin/roles/example-role') body = role;
    if (url.pathname === '/api/admin/roles/example-role/capabilities') body = { role, capabilities: [] };
    if (url.pathname === '/api/admin/roles/example-role/users') body = { items: [], total: 0 };
    if (url.pathname.startsWith('/api/model-access/v1')) body = modelFixtures[url.pathname.slice('/api/model-access/v1'.length)];
    return route.fulfill({ status: body === undefined ? 503 : 200, json: body ?? { detail: 'No synthetic fixture' } });
  });
  for (const width of [1440, 1920, 3840]) {
    await page.setViewportSize({ width, height: 1080 });
    const views = [];
    for (const [route, card] of [['/admin/users', '.directory'], ['/admin/roles', '.role-workspace'], ['/admin/model-config', '.purpose-panel']]) {
      await page.goto(origin + '/__theme-suite?route=' + route);
      await page.locator(card).waitFor();
      await page.evaluate(() => document.fonts.ready);
      const geometry = await page.evaluate(selector => {
        const rect = element => { const r = element.getBoundingClientRect(); return { x: r.x, y: r.y, width: r.width, height: r.height }; };
        return { header: rect(document.querySelector('.page-header')), title: rect(document.querySelector('h1')),
          card: rect(document.querySelector(selector)), pageWidth: document.documentElement.scrollWidth };
      }, card);
      await page.screenshot({ path: path.join(output, route.split('/').at(-1) + '-' + width + '.png') });
      views.push({ route, width, ...geometry });
    }
    observations.push(...views);
    const first = views[0];
    for (const view of views) {
      for (const key of ['x', 'y', 'width']) assert(Math.abs(view.card[key] - first.card[key]) < 1, view.route + ' card ' + key + ' at ' + width);
      for (const key of ['x', 'y']) assert(Math.abs(view.title[key] - first.title[key]) < 1, view.route + ' title ' + key + ' at ' + width);
      assert(Math.abs(view.header.x - view.card.x) < 1, view.route + ' header/card left edge');
      assert(Math.abs(view.header.width - view.card.width) < 1, view.route + ' header/card right edge');
      assert(view.pageWidth <= width, view.route + ' document overflow');
    }
  }
  assert.deepEqual(errors, [], 'Browser errors');
  assert.deepEqual(writes, [], 'Read-only verification');
  console.log('PASS: 3 management pages aligned at 1440, 1920 and 3840px');
} finally {
  writeFileSync(path.join(output, 'observations.json'), JSON.stringify({ observations, errors, writes }, null, 2));
  if (browser) await browser.close();
  await server.close();
}
`);
try { await import(temporary.href); } finally { unlinkSync(temporary); }
