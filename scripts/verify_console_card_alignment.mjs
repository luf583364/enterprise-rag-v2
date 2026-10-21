// Render real management pages with synthetic, read-only fixtures.
import { readFileSync, writeFileSync, unlinkSync } from 'node:fs';

const harness = readFileSync(new URL('./verify_theme_suite.mjs', import.meta.url), 'utf8');
const boundary = harness.indexOf('const checks = [];');
if (boundary < 0) throw new Error('Theme verification harness entry is missing');
const temporary = new URL('./.console-card-alignment-check.mjs', import.meta.url);
writeFileSync(temporary, harness.slice(0, boundary)
  .replace('logs/theme-suite-ui-20260911', 'logs/console-card-alignment-20261019') + String.raw`
const observations = [], errors = [], writes = [];
const at = '2026-10-17T00:00:00Z';
const role = { id: 'example-role', key: 'viewer', name: '示例只读角色', description: '仅用于布局验收',
  type: 'BUILTIN', status: 'ACTIVE', protected: true, version: 1, capability_count: 0, member_count: 1,
  created_by: 'example-operator', created_at: at, updated_at: at, actions: {} };
const member = { user_id: 'example-person', username: 'example_member', display_name: '示例成员', status: 'ACTIVE',
  assignment: { assignment_id: 'example-assignment', effective: true, valid_from: at, valid_until: null, reason: '仅用于布局验收' } };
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
    if (url.pathname === '/api/admin/users' && body?.items.length) {
      body = { ...body, total: 20, status_counts: { active: 10, disabled: 5, archived: 5 }, active_admin_count: 5,
        items: Array.from({ length: 10 }, (_, index) => ({
        ...body.items[index % body.items.length], user_id: 'layout-person-' + index,
        username: 'example_layout_user_' + index,
      })) };
    }
    if (url.pathname === '/api/admin/roles') body = { items: [role] };
    if (url.pathname === '/api/admin/capabilities') body = [];
    if (url.pathname === '/api/admin/roles/example-role') body = role;
    if (url.pathname === '/api/admin/roles/example-role/capabilities') body = { role, capabilities: [] };
    if (url.pathname === '/api/admin/roles/example-role/users') body = { items: [member], total: 1 };
    if (url.pathname.startsWith('/api/model-access/v1')) body = modelFixtures[url.pathname.slice('/api/model-access/v1'.length)];
    return route.fulfill({ status: body === undefined ? 503 : 200, json: body ?? { detail: 'No synthetic fixture' } });
  });
  for (const width of [1440, 1920, 3840]) {
    await page.setViewportSize({ width, height: 1080 });
    const views = [];
    for (const [route, card] of [['/admin/users', '.directory'], ['/admin/roles', '.role-workspace'], ['/admin/model-config', '.purpose-panel']]) {
      await page.goto(origin + '/__theme-suite?route=' + route);
      await page.locator(card).waitFor();
      if (route === '/admin/roles') {
        await page.getByRole('button', { name: '成员', exact: true }).click();
        await page.locator('.member-table').waitFor();
      }
      await page.evaluate(() => document.fonts.ready);
      const geometry = await page.evaluate(selector => {
        const rect = element => { const r = element.getBoundingClientRect(); return { x: r.x, y: r.y, width: r.width, height: r.height }; };
        const table = document.querySelector('.directory table, .member-table');
        const cells = table?.querySelector('tbody tr')?.children;
        const columns = table ? [...table.querySelectorAll('th')].map((header, index) => ({
          header: rect(header), cell: rect(cells[index]), headerPadding: getComputedStyle(header).paddingLeft,
          cellPadding: getComputedStyle(cells[index]).paddingLeft,
        })) : [];
        const wrap = table?.parentElement;
        const panel = document.querySelector('.directory, .role-detail');
        const tableStyle = table && getComputedStyle(table.querySelector('tbody td'));
        return { header: rect(document.querySelector('.page-header')), title: rect(document.querySelector('h1')),
          card: rect(document.querySelector(selector)), pageWidth: document.documentElement.scrollWidth,
          table: table && { columns, inset: rect(wrap).x - rect(panel).x, radius: getComputedStyle(wrap).borderRadius,
            cellPadding: tableStyle.padding, panelHeight: rect(panel).height,
            clippedActions: [...table.querySelectorAll('.action-group')].some(group => rect(group).x + group.scrollWidth > rect(wrap).x + wrap.clientWidth) },
          directoryEdges: panel?.classList.contains('directory')
            ? [...panel.querySelectorAll('.directory-head,.toolbar,.table-wrap,.pagination')].map(element => rect(element).x) : [] };
      }, card);
      await page.screenshot({ path: path.join(output, route.split('/').at(-1) + '-' + width + '.png') });
      if (route === '/admin/users') {
        assert.equal(geometry.table.clippedActions, false, 'Personnel actions remain visible in desktop windows');
        for (const edge of geometry.directoryEdges) assert(Math.abs(edge - geometry.directoryEdges[0]) < 1, 'Directory section alignment');
        const scroll = page.getByRole('region', { name: '人员列表', exact: true });
        const footer = await page.locator('.pagination').boundingBox();
        await scroll.focus();
        await page.keyboard.press('End');
        await page.waitForFunction(() => document.querySelector('.table-wrap').scrollTop > 0);
        const sticky = await page.evaluate(() => ({
          header: document.querySelector('.directory th').getBoundingClientRect().top,
          scroll: document.querySelector('.table-wrap').getBoundingClientRect().top,
        }));
        assert(Math.abs(sticky.header - sticky.scroll - 1) < 1, 'Table headings remain visible during keyboard scrolling');
        assert.deepEqual(await page.locator('.pagination').boundingBox(), footer, 'Pagination stays outside table scrolling');
        await scroll.evaluate(element => { element.scrollTop = 0; });
      }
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
      for (const column of view.table?.columns ?? []) {
        assert(Math.abs(column.header.x - column.cell.x) < 1, view.route + ' column edge alignment');
        assert.equal(column.headerPadding, column.cellPadding, view.route + ' heading/content alignment');
      }
    }
    assert.equal(views[0].table.cellPadding, views[1].table.cellPadding, 'Personnel table follows role-member density');
    assert.equal(views[0].table.radius, views[1].table.radius, 'Personnel table follows role-member corners');
    assert.equal(views[0].table.inset, views[1].table.inset, 'Personnel table follows role-member inset');
    assert.equal(views[0].card.height, views[1].card.height, 'Personnel and role workspaces share the desktop height');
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
