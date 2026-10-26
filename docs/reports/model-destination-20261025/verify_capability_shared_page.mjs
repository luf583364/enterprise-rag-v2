/** Formal shared page after approved reload; directory discovery only, no configuration save. */
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { existsSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
const root = process.cwd(), output = path.join(root, 'docs/reports/model-destination-20261025');
const { chromium, expect } = await import(pathToFileURL(path.join(root, 'apps/web/node_modules/@playwright/test/index.mjs')));
const credentials = JSON.parse(execFileSync(path.join(root, 'apps/api/.venv/Scripts/python.exe'), ['-B', '-c',
  "import json;from dotenv import dotenv_values;v=dotenv_values('.env');print(json.dumps({'username':v['SMOKE_USERNAME'],'password':v['SMOKE_PASSWORD']}))"], { cwd: root, encoding: 'utf8' }));
const evidence = { at: new Date().toISOString(), synthetic: false, model_calls: 0, model_config_writes: 0,
  checks: [], blocked_requests: [], api_responses: [], page_errors: [], directory_refresh_requests: 0 };
let browser, context, loggedIn = false;
try {
  const executablePath = [chromium.executablePath(), 'C:/Program Files/Google/Chrome/Application/chrome.exe', 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(existsSync);
  browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
  context = await browser.newContext({ viewport: { width: 1440, height: 1200 } });
  const login = await context.request.post('http://127.0.0.1:5100/api/auth/login', { headers: { Origin: 'http://127.0.0.1:5173' }, data: credentials });
  assert.equal(login.status(), 200); loggedIn = true; evidence.login_status = login.status();
  await context.addInitScript(() => localStorage.setItem('enterprise-rag-v2:session-present', '1'));
  const page = await context.newPage();
  page.on('pageerror', error => evidence.page_errors.push(error.message));
  page.on('response', response => { const url = new URL(response.url()); if (url.pathname.startsWith('/api/')) evidence.api_responses.push({ method: response.request().method(), path: url.pathname, status: response.status() }); });
  await page.route('**/*', async route => {
    const url = new URL(route.request().url()), method = route.request().method();
    const discovery = url.pathname === '/api/model-access/v1/catalog/refresh' && method === 'POST';
    if (discovery) evidence.directory_refresh_requests++;
    if (!['http://127.0.0.1:5173', 'http://127.0.0.1:5100'].includes(url.origin) ||
        (url.pathname.startsWith('/api/') && !['GET', 'HEAD', 'OPTIONS'].includes(method) && !(discovery && evidence.directory_refresh_requests <= 2))) {
      evidence.blocked_requests.push({ origin: url.origin, path: url.pathname, method });
      return route.abort();
    }
    return route.continue();
  });
  await page.goto('http://127.0.0.1:5173/admin/model-config');
  for (const [label, vision] of [['Pro', '不支持'], ['Flash', '支持']]) {
    if (label === 'Flash') await page.reload();
    const refreshed = page.waitForResponse(response => new URL(response.url()).pathname === '/api/model-access/v1/catalog/refresh', { timeout: 30000 });
    await page.getByRole('button', { name: new RegExp('^编辑 DeepSeek.*' + label) }).click();
    assert.equal((await refreshed).status(), 200);
    const dialog = page.getByRole('dialog');
    await expect(dialog.getByRole('button', { name: '应用目录建议值', exact: true })).toBeEnabled();
    const originalName = await dialog.getByRole('textbox', { name: '模型名称', exact: true }).inputValue();
    await dialog.getByRole('button', { name: '应用目录建议值', exact: true }).click();
    await expect(dialog.getByRole('spinbutton', { name: '上下文容量', exact: true })).toHaveValue('1048576');
    await expect(dialog.getByRole('spinbutton', { name: '最大输出', exact: true })).toHaveValue('393216');
    await expect(dialog.getByRole('combobox', { name: '模型类型', exact: true })).toHaveText('对话');
    await expect(dialog.getByRole('combobox', { name: '图片理解', exact: true })).toHaveText(vision);
    for (const name of ['流式输出', '结构化输出', '工具调用']) await expect(dialog.getByRole('combobox', { name, exact: true })).toHaveText('支持');
    await expect(dialog.getByRole('textbox', { name: '能力依据', exact: true })).not.toHaveValue('');
    await expect(dialog.getByRole('textbox', { name: '模型名称', exact: true })).toHaveValue(originalName);
    await dialog.screenshot({ path: path.join(output, `capability-shared-${label.toLowerCase()}.png`) });
    evidence.checks.push({ model: label, official_page: true, real_directory_response: true, defaults_applied_in_form_only: true, expected_values_passed: true, model_name_preserved: true, refresh_before_open: label === 'Flash' });
    await dialog.getByRole('button', { name: '取消', exact: true }).click();
  }
  assert.deepEqual(evidence.blocked_requests, []);
  assert.deepEqual(evidence.page_errors, []);
  assert.equal(evidence.directory_refresh_requests, 2);
  assert.equal(evidence.api_responses.filter(r => r.path.endsWith('/catalog/refresh') && r.status === 200).length, 2);
  evidence.gate = 'passed';
} catch (error) { evidence.gate = 'failed'; evidence.failure = String(error); throw error; }
finally {
  if (loggedIn) {
    const logout = await context.request.post('http://127.0.0.1:5100/api/auth/logout', { headers: { Origin: 'http://127.0.0.1:5173' }, data: {} });
    evidence.logout_status = logout.status();
  }
  if (browser) await browser.close();
  writeFileSync(path.join(output, 'capability-shared-page.json'), JSON.stringify(evidence, null, 2) + '\n');
  console.log(JSON.stringify({ gate: evidence.gate, checks: evidence.checks, directory_refresh_requests: evidence.directory_refresh_requests, model_calls: 0, model_config_writes: 0, logout_status: evidence.logout_status }));
}
