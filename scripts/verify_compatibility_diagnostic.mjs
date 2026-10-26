// Read the reported request in the shared UI; no chat, model test, or configuration writes.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { chromium, expect } from '../apps/web/node_modules/@playwright/test/index.mjs';

const root = path.resolve(import.meta.dirname, '..');
const output = path.join(root, 'logs/recording-compatibility-20261026');
mkdirSync(output, { recursive: true });
const requestId = 'dddaa18e-7bbf-43b9-880f-738e5ffefc4d';
const origin = 'http://127.0.0.1:5173';
const api = 'http://127.0.0.1:5100';
const result = { requestId, scope: 'shared UI, existing request only', checks: [], errors: [], blocked: [] };
let browser, context, page;
try {
  browser = await chromium.launch({ headless: true });
  context = await browser.newContext({ viewport: { width: 1440, height: 1100 } });
  // Existing credentials and session cookie stay in memory and are never logged.
  const cookies = JSON.parse(execFileSync(path.join(root, 'apps/api/.venv/Scripts/python.exe'), ['-B', '-c', `
import json,httpx
from dotenv import dotenv_values
env=dotenv_values('.env')
with httpx.Client(base_url='${api}',trust_env=False,timeout=20,headers={'Origin':'${origin}'}) as c:
 r=c.post('/api/auth/login',json={'username':env['SMOKE_USERNAME'],'password':env['SMOKE_PASSWORD']})
 r.raise_for_status()
 print(json.dumps([{'name':k,'value':v,'url':'${origin}','httpOnly':True,'sameSite':'Lax'} for k,v in c.cookies.items()]))
`], { cwd: root, encoding: 'utf8' }));
  await context.addCookies(cookies);
  await context.addInitScript(() => localStorage.setItem('enterprise-rag-v2:session-present', '1'));
  const snapshot = await context.request.get(`${api}/api/admin/operations/requests/${requestId}`);
  assert.equal(snapshot.status(), 200);
  const payload = await snapshot.json();
  writeFileSync(path.join(output, 'shared-snapshot.json'), JSON.stringify(payload, null, 2));
  result.checks.push('Authenticated snapshot GET: 200');
  page = await context.newPage();
  page.on('pageerror', error => result.errors.push(error.message));
  await page.route('**/*', route => {
    const request = route.request(), url = new URL(request.url());
    if ([origin, api].includes(url.origin) && request.method() === 'GET') return route.continue();
    result.blocked.push({ method: request.method(), path: url.pathname });
    return route.abort();
  });
  await page.goto(`${origin}/admin/traces`);
  await page.getByRole('button', { name: /^全部请求/ }).click();
  await page.getByPlaceholder('账号 / 部门 / 问题 / 回答 / 请求 ID').fill(requestId);
  await expect(page.locator('.request-row')).toHaveCount(1);
  await page.locator('.request-row').click();
  const analysis = page.locator('.stage-rail button').filter({ hasText: '分析' });
  await expect(analysis).toContainText('兼容回答已记录');
  await expect(analysis).not.toContainText('记录不完整');
  await analysis.click();
  await expect(page.locator('.stage-detail')).toContainText('兼容回答生成，非证据验证分析');
  await expect(page.locator('.snapshot-header')).toContainText('部分数据');
  await page.locator('.snapshot').screenshot({ path: path.join(output, 'shared-desktop.png') });
  result.checks.push('Original request renders compatibility label and retains partial/legacy semantics');
  await page.reload();
  await page.getByRole('button', { name: /^全部请求/ }).click();
  await page.getByPlaceholder('账号 / 部门 / 问题 / 回答 / 请求 ID').fill(requestId);
  await page.locator('.request-row').click();
  await expect(analysis).toContainText('兼容回答已记录');
  await page.setViewportSize({ width: 390, height: 844 });
  await analysis.click();
  await expect(analysis).toContainText('兼容回答已记录');
  await page.locator('.snapshot').screenshot({ path: path.join(output, 'shared-mobile.png') });
  assert.deepEqual(result.errors, []);
  result.checks.push('Reload and mobile render passed; no browser runtime errors');
} catch (error) {
  result.error = error.message;
  if (page) {
    result.pageUrl = page.url();
    result.pageText = (await page.locator('body').innerText()).slice(0, 1500);
    await page.screenshot({ path: path.join(output, 'browser-failure.png') });
  }
  throw error;
} finally {
  if (context) {
    const logout = await context.request.post(`${api}/api/auth/logout`, { data: {}, headers: { Origin: origin } });
    result.logoutStatus = logout.status();
  }
  await browser?.close();
  writeFileSync(path.join(output, 'browser-result.json'), JSON.stringify(result, null, 2));
  console.log(JSON.stringify(result));
}
