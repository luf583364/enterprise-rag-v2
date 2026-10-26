/** Actual shared UI, approved maintenance login; no key entry, save, test or publication. */
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { existsSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
const root = process.cwd(), output = path.join(root, 'docs/reports/model-destination-20261025');
const { chromium, expect } = await import(pathToFileURL(path.join(root, 'apps/web/node_modules/@playwright/test/index.mjs')));
// Credentials stay in memory; browser traces/storage state/request bodies are not recorded.
const credentials = JSON.parse(execFileSync(path.join(root, 'apps/api/.venv/Scripts/python.exe'), ['-B', '-c',
  "import json;from dotenv import dotenv_values;v=dotenv_values('.env');print(json.dumps({'username':v['SMOKE_USERNAME'],'password':v['SMOKE_PASSWORD']}))"], { cwd: root, encoding: 'utf8' }));
const evidence = { at: new Date().toISOString(), synthetic: false, model_calls: 0, model_config_writes: 0, checks: [], blocked_requests: [], api_responses: [], page_errors: [] };
let browser, context, loggedIn = false;
try {
  const executablePath = [chromium.executablePath(), 'C:/Program Files/Google/Chrome/Application/chrome.exe', 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(existsSync);
  browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
  context = await browser.newContext({ viewport: { width: 1440, height: 1100 } });
  const login = await context.request.post('http://127.0.0.1:5100/api/auth/login', { headers: { Origin: 'http://127.0.0.1:5173' }, data: credentials });
  assert.equal(login.status(), 200); loggedIn = true;
  await context.addInitScript(() => localStorage.setItem('enterprise-rag-v2:session-present', '1'));
  const page = await context.newPage();
  page.on('pageerror', error => evidence.page_errors.push(error.message));
  page.on('response', response => { const url = new URL(response.url()); if (url.pathname.startsWith('/api/')) evidence.api_responses.push({ method: response.request().method(), path: url.pathname, status: response.status() }); });
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (!['http://127.0.0.1:5173', 'http://127.0.0.1:5100'].includes(url.origin) ||
        (url.pathname.startsWith('/api/') && !['GET', 'HEAD', 'OPTIONS'].includes(route.request().method()))) {
      evidence.blocked_requests.push({ origin: url.origin, path: url.pathname, method: route.request().method() });
      return route.abort();
    }
    return route.continue();
  });
  await page.goto('http://127.0.0.1:5173/admin/model-config');
  await page.getByRole('button', { name: '添加模型服务', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('combobox', { name: '供应商', exact: true }).click();
  await page.getByRole('option', { name: 'DeepSeek', exact: true }).click();
  await expect(dialog.getByRole('textbox', { name: 'API Key', exact: true })).toHaveValue('');
  await expect(dialog.getByRole('button', { name: '下一步：选择模型' })).toBeVisible();
  await dialog.getByRole('button', { name: '修改连接名称与地址' }).click();
  await expect(dialog.getByRole('textbox', { name: '服务地址', exact: true })).toHaveValue('https://api.deepseek.com');
  await dialog.getByRole('combobox', { name: '获准接收方', exact: true }).click();
  await expect(page.getByRole('option')).toHaveCount(1);
  await expect(page.getByRole('option')).toHaveText('DeepSeek 官方 API');
  await dialog.screenshot({ path: path.join(output, 'shared-deepseek-ready.png') });
  await page.keyboard.press('Escape');
  assert.deepEqual(evidence.blocked_requests, []);
  assert.deepEqual(evidence.page_errors, []);
  evidence.checks.push('Real shared UI and formal maintenance login', 'DeepSeek approved address auto-selected', 'Only DeepSeek destination offered', 'Empty Key remains empty; next step not submitted', 'No config writes or provider calls');
  const state = await context.request.get('http://127.0.0.1:5100/api/model-access/v1/state');
  assert.equal(state.status(), 200);
  assert.equal((await state.json()).active_release_id, 'b208a92474084ae497554a70959c4958');
  evidence.active_release_unchanged = true;
  evidence.gate = 'passed';
} catch (error) { evidence.gate = 'failed'; evidence.failure = String(error); throw error; }
finally {
  if (loggedIn) {
    const logout = await context.request.post('http://127.0.0.1:5100/api/auth/logout', { headers: { Origin: 'http://127.0.0.1:5173' }, data: {} });
    evidence.logout_status = logout.status();
  }
  if (browser) await browser.close();
  writeFileSync(path.join(output, 'shared-page.json'), JSON.stringify(evidence, null, 2) + '\n');
  console.log(JSON.stringify({ gate: evidence.gate, checks: evidence.checks, model_calls: 0, model_config_writes: 0, logout_status: evidence.logout_status }));
}
