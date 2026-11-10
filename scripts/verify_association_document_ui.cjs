/* Local app-state copy only: reviewed manual scope, no model request or business write. */
const { chromium } = require('../apps/web/node_modules/playwright');
const assert = require('node:assert/strict');
const path = require('node:path');

(async () => {
  const browser = await chromium.connectOverCDP('http://127.0.0.1:9223');
  const page = await browser.contexts()[0].newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('response', response => {
    if (response.status() >= 400) console.error(`${response.status()} ${new URL(response.url()).pathname}`);
  });
  try {
    await page.goto('http://127.0.0.1:5174/admin/dictionaries');
    const probe = await page.evaluate(async () => {
      const r = await fetch('/api/admin/entity-registry/association-catalog');
      return { status: r.status, copy: r.headers.get('X-Acceptance-Data') };
    });
    assert.deepEqual(probe, { status: 200, copy: 'local-state-copy' });
    // The alternate port has separate UI storage; the server already authenticated the cookie.
    await page.evaluate(() => localStorage.setItem('enterprise-rag-v2:session-present', '1'));
    await page.goto('http://127.0.0.1:5174/admin/dictionaries');
    const existing = await page.evaluate(async () => (await fetch('/api/admin/entity-registry/entities')).json());
    if (!existing.some(item => item.canonical_name === 'M251H')) {
    await page.getByRole('button', { name: '快速新增', exact: true }).first().click();
    const dialog = page.getByRole('dialog');
    await dialog.getByLabel('实体类型', { exact: true }).fill('product');
    await dialog.getByLabel('标准名称', { exact: true }).fill('M251H');
    await dialog.getByRole('button', { name: /高级设置/ }).click();
    await dialog.getByRole('button', { name: '增加绑定', exact: true }).click();
    await dialog.getByLabel('选择逻辑字段', { exact: true }).click();
    await page.getByRole('option', { name: /销售产品标识/ }).click();
    await dialog.getByLabel('匹配值', { exact: true }).fill('M251H');
    await dialog.getByRole('checkbox', { name: /发布后启用该实体/ }).check();
    await dialog.getByRole('button', { name: '保存快速草稿', exact: true }).click();
    await dialog.waitFor({ state: 'hidden' });
    }
    await page.goto('http://127.0.0.1:5174/admin/data-services');
    await page.getByRole('tab', { name: '业务映射' }).click();
    await page.getByRole('button', { name: '关联', exact: true }).click();
    await page.getByRole('button', { name: '关联资料', exact: true }).click();
    const editor = page.getByRole('region', { name: '关联知识资料', exact: true });
    await editor.getByRole('combobox', { name: '知识库', exact: true }).selectOption('PP');
    await editor.getByRole('combobox', { name: '已发布资料', exact: true }).selectOption('1d8c9522fd5b424f94012a6c0f045df9');
    const object = editor.getByRole('combobox', { name: '业务对象', exact: true });
    const entityId = await object.locator('option').filter({ hasText: 'M251H' }).getAttribute('value');
    assert.ok(entityId);
    await object.selectOption(entityId);
    // The original manual explicitly assigns this prose and this table row to M251H.
    for (const span of ['b44', '1d8c9522fd5b424f94012a6c0f045df9:t0:r3']) {
      await editor.locator(`input[type=checkbox][value="${span}"]`).check();
    }
    await editor.getByLabel('章节 / 关联名称', { exact: true }).fill('M251H · 张家港产品说明与性能表行');
    await editor.getByLabel('确认依据', { exact: true }).fill('依据负责人已批准的原手册，核对 M251H 专属正文 b44 及目录表第 3 行；排除混合牌号段落。');
    await editor.getByRole('button', { name: '预览这项关联', exact: true }).click();
    await page.getByRole('button', { name: '校验并确认', exact: true }).click();
    await page.getByText('已确认 · 待发布', { exact: true }).waitFor();
    await page.getByRole('button', { name: '预览发布', exact: true }).click();
    await page.getByRole('button', { name: '确认发布此版本', exact: true }).click();
    await page.getByText('已发布 · 合同有效', { exact: true }).waitFor();
    const result = await page.evaluate(async () => (await fetch('/api/admin/entity-registry/association-catalog')).json());
    const scope = result.associations.find(item => item.draft.definition.document_scope?.entity_id === entityId);
    assert.equal(scope.publication, 'published');
    assert.deepEqual(scope.active_definition.document_scope.source_spans.sort(), ['b44', '1d8c9522fd5b424f94012a6c0f045df9:t0:r3'].sort());
    assert.deepEqual(errors, []);
    const output = path.resolve(__dirname, '../apps/api/logs/association-document-local-copy.png');
    await page.screenshot({ path: output, fullPage: true });
    console.log(JSON.stringify({ status: 'passed', state: 'isolated copy', entityId, release: result.active_release_id, spans: 2, screenshot: output }));
  } catch (error) {
    console.error((await page.locator('.dialog-error, [role=alert]').allTextContents()).join('\n'));
    throw error;
  } finally { await page.close(); await browser.close(); }
})().catch(error => { console.error(error.stack); process.exitCode = 1; });
