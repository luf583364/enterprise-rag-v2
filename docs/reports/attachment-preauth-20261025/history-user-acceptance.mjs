// Read-only UI check of already-saved answers; attachment/model requests are blocked.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {readFileSync, writeFileSync, existsSync, mkdirSync} from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const root = process.cwd();
const run = process.argv[2] ?? 'history-ui-final-02';
assert.match(run, /^history-ui-final(?:-\d+)?$/);
const out = path.join(root, 'docs/reports/attachment-preauth-20261025', run);
assert.ok(!existsSync(out), 'Preserve earlier evidence');
mkdirSync(out);
const {chromium, expect} = await import(pathToFileURL(path.join(root, 'apps/web/node_modules/@playwright/test/index.mjs')));
const credentials = JSON.parse(execFileSync(path.join(root, 'apps/api/.venv/Scripts/python.exe'), ['-B', '-X', 'utf8', '-c',
  "import json; from dotenv import dotenv_values; v=dotenv_values('.env'); print(json.dumps({'username':v['SMOKE_USERNAME'],'password':v['SMOKE_PASSWORD']}))"], {encoding: 'utf8'}));
const result = {started_at: new Date().toISOString(), model_requests: 0, cases: [], errors: []};
let browser, context;
try {
  browser = await chromium.launch({headless: true, executablePath: [chromium.executablePath(), 'C:/Program Files/Google/Chrome/Application/chrome.exe'].find(existsSync)});
  context = await browser.newContext({viewport: {width: 1440, height: 1100}});
  await context.route('**/api/**', route => {
    if (new URL(route.request().url()).pathname === '/api/chat' && route.request().method() === 'POST') {
      result.model_requests++;
      return route.abort('blockedbyclient');
    }
    return route.continue();
  });
  const login = await context.request.post('http://127.0.0.1:5100/api/auth/login', {headers: {Origin: 'http://127.0.0.1:5173'}, data: credentials});
  assert.equal(login.status(), 200);
  await context.addInitScript(() => localStorage.setItem('enterprise-rag-v2:session-present', '1'));
  const page = await context.newPage();
  page.on('pageerror', e => result.errors.push(String(e)));
  await page.goto('http://127.0.0.1:5173/dialogue');
  await expect(page.getByLabel('输入对话问题', {exact: true})).toBeVisible({timeout: 30000});
  await expect(page.getByRole('button', {name: '上传图片或文件', exact: true})).toBeEnabled({timeout: 30000});
  const expand = page.getByRole('button', {name: '展开对话历史', exact: true});
  if (await expand.count()) await expand.click();
  for (const kind of ['xlsx', 'docx']) {
    const saved = JSON.parse(readFileSync(path.join(root, `docs/reports/attachment-preauth-20261025/workflow-${kind}-09/result.json`), 'utf8'));
    const expected = saved.history_after.at(-1);
    const session = saved.chat.at(-1).payload.session_id;
    await page.reload();
    await expect(page.getByLabel('输入对话问题', {exact: true})).toBeVisible({timeout: 30000});
    await expect(page.getByRole('button', {name: '上传图片或文件', exact: true})).toBeEnabled({timeout: 30000});
    const historyToggle = page.locator('.session-rail .rail-collapse-button');
    await expect(historyToggle).toBeVisible({timeout: 30000});
    if (await historyToggle.getAttribute('aria-expanded') === 'false') await historyToggle.click();
    await expect(historyToggle).toHaveAttribute('aria-expanded', 'true');
    await page.getByText(kind === 'xlsx' ? '智能对话 73' : '智能对话 81', {exact: true}).first().click();
    const history = await context.request.get(`http://127.0.0.1:5100/api/sessions/${session}/messages`);
    assert.equal(history.status(), 200);
    const messages = await history.json();
    assert.equal(messages.at(-1).message_id, expected.message_id, 'Do not inspect a different latest answer');
    const answer = page.locator('.message-row--assistant').last();
    const view = expected.structured_result.answer_view_model;
    const overviewBody = view.blocks.find(b => b.kind === 'summary' && b.label === '文件概览').body;
    await expect(answer).toContainText(overviewBody, {timeout: 30000});
    await expect(answer.locator('.message__processing')).toContainText('部分交付');
    await expect(answer.locator('.message__processing')).not.toContainText('回答已完成');
    const overview = answer.locator('summary').filter({hasText: '文件概览'});
    await expect(overview).toHaveCount(1);
    await overview.click();
    await expect(answer).toContainText(overviewBody);
    await answer.scrollIntoViewIfNeeded();
    await page.screenshot({path: path.join(out, `${kind}.png`), fullPage: true});
    result.cases.push({kind, request_id: expected.request_id, message_id: expected.message_id,
      answer_view_status: view.status, overview_expanded_and_visible: true,
      partial_header_visible: true, text: await answer.innerText()});
  }
  assert.equal(result.model_requests, 0);
  assert.deepEqual(result.errors, []);
  result.gate = 'passed_read_only_history_ui';
} catch (error) {
  result.gate = 'failed'; result.error = String(error); process.exitCode = 1;
} finally {
  if (context) {
    const logout = await context.request.post('http://127.0.0.1:5100/api/auth/logout', {headers: {Origin: 'http://127.0.0.1:5173'}, data: {}}).catch(() => null);
    result.logout_status = logout?.status() ?? null;
  }
  if (browser) await browser.close();
  result.finished_at = new Date().toISOString();
  writeFileSync(path.join(out, 'result.json'), JSON.stringify(result, null, 2));
  console.log(JSON.stringify({gate: result.gate, model_requests: result.model_requests, cases: result.cases.length, error: result.error}));
}
