/* Local synthetic UI acceptance. Does not publish to the real API. */
const { chromium } = require('../apps/web/node_modules/playwright');
const assert = require('node:assert/strict');
const path = require('node:path');

(async () => {
  const browser = await chromium.connectOverCDP('http://127.0.0.1:9223');
  const page = await browser.contexts()[0].newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const definition = {
    association_id: 'synthetic.equipment.repairs', display_name: '设备与维修记录', state: 'candidate',
    basis: '合成连接器声明设备编码空间；请核对关系基数。', source_versions: { 'equipment.list': 'a'.repeat(64), 'repairs.list': 'b'.repeat(64) },
    valid_from: null, valid_until: null, document_scope: null,
    result_relation: { schema_version: 'result-relation.v1', relation_id: 'synthetic.equipment.repairs', version: '1', status: 'candidate',
      approval_ref: 'synthetic', source_capability: 'equipment.list', target_capability: 'repairs.list', entity_namespace: 'equipment.id',
      source_fields: ['site', 'equipment_id'], target_fields: ['site', 'equipment_id'], source_grain: ['site', 'equipment_id'],
      target_grain: ['repair_id'], cardinality: 'one_to_many', max_keys: 20 },
  };
  const catalog = { capabilities: [
    { capability_id: 'equipment.list', source_id: 'synthetic-mes', display_name: '设备目录', version: '1', output_fields: ['site', 'equipment_id'], grain: ['site', 'equipment_id'], identity_keys: [], input_keys: [], max_input_keys: 20 },
    { capability_id: 'repairs.list', source_id: 'synthetic-maintenance', display_name: '维修记录', version: '1', output_fields: ['site', 'equipment_id', 'repair_id'], grain: ['repair_id'], identity_keys: [], input_keys: [], max_input_keys: 20 },
  ], associations: [], active_release_id: null, limitations: ['合成界面验收；不表示 MES 已接通。'] };
  let writes = 0;
  try {
    await page.route('**/api/admin/entity-registry**', async route => {
      const request = route.request();
      const endpoint = new URL(request.url()).pathname.replace('/api/admin/entity-registry', '');
      let result;
      if (endpoint === '/association-catalog') result = catalog;
      else if (endpoint === '/associations/discover') result = [definition];
      else if (endpoint === '/associations/validate') result = { valid: true, reason_codes: [] };
      else if (endpoint === `/associations/${definition.association_id}` && request.method() === 'PUT') {
        const body = request.postDataJSON();
        assert.equal(body.expected_revision, null);
        assert.equal(body.definition.state, 'confirmed');
        result = { definition: body.definition, revision: 1, updated_at: new Date().toISOString(), updated_by: 'synthetic-admin' };
        catalog.associations = [{ draft: result, publication: 'draft', active_definition: null, validation: 'valid', reason_codes: [] }];
        writes++;
      } else if (endpoint === '') result = { runtime_state: null, preview: { validation: { valid: true, blocking_issues: [], warnings: [] }, active_release_id: null, active_release_version: null, added_entity_ids: [], changed_entity_ids: [], removed_entity_ids: [], changed_association_ids: [definition.association_id] } };
      else if (endpoint === '/entities') result = [];
      else if (endpoint === '/publish') {
        const body = request.postDataJSON();
        assert.deepEqual(body.expected_association_revisions, { [definition.association_id]: 1 });
        catalog.active_release_id = 'synthetic-release';
        catalog.associations[0].publication = 'published';
        catalog.associations[0].active_definition = catalog.associations[0].draft.definition;
        result = { idempotent_replay: false, release: { release_id: 'synthetic-release' }, runtime_state: { active_release_id: 'synthetic-release' } };
        writes++;
      } else throw new Error(`Unexpected synthetic endpoint ${endpoint}`);
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(result) });
    });
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto('http://127.0.0.1:5173/admin/data-services');
    await page.getByRole('tab', { name: '业务映射' }).click();
    await page.getByRole('button', { name: '关联', exact: true }).click();
    await page.getByRole('button', { name: '发现候选', exact: true }).click();
    await page.getByRole('button', { name: '设备与维修记录', exact: true }).last().click();
    await page.getByRole('button', { name: '校验并确认', exact: true }).click();
    await page.getByText('已确认 · 待发布', { exact: true }).waitFor();
    assert.equal(writes, 1);
    await page.getByRole('button', { name: '预览发布', exact: true }).click();
    await page.getByRole('button', { name: '确认发布此版本', exact: true }).click();
    await page.getByText('已发布 · 合同有效', { exact: true }).waitFor();
    assert.equal(writes, 2);
    assert.ok(await page.locator('.association-node svg').evaluateAll(icons => icons.every(icon => icon.getBoundingClientRect().width <= 24)));
    assert.deepEqual(errors, []);
    await page.getByRole('heading', { name: '业务对象与资料关联' }).scrollIntoViewIfNeeded();
    const output = path.resolve(__dirname, '../apps/api/logs/association-admin-synthetic.png');
    await page.screenshot({ path: output, fullPage: true });
    console.log(JSON.stringify({ status: 'passed', data: 'synthetic only; API requests intercepted', operations: ['discover', 'inspect', 'confirm', 'preview', 'publish'], screenshot: output, pageErrors: errors }));
  } finally { await page.close(); await browser.close(); }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
