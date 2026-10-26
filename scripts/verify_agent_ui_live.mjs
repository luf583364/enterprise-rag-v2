// Current local frontend + normal login. Read-only page inspection; no chat/model request.
import assert from 'node:assert/strict';
import { mkdirSync, writeFileSync } from 'node:fs';
import { chromium } from '../apps/web/node_modules/@playwright/test/index.mjs';

process.loadEnvFile(new URL('../.env', import.meta.url));
assert(process.env.SMOKE_USERNAME && process.env.SMOKE_PASSWORD, 'Local smoke login is not configured');
const origin = 'http://127.0.0.1:5173';
const output = new URL(`../logs/agent-ui-handoff-20261020/live-${Date.now()}/`, import.meta.url);
mkdirSync(output, { recursive: true });
const browser = await chromium.launch({ headless: true, executablePath: 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1080 }, reducedMotion: 'reduce' });
  page.setDefaultTimeout(15000);
  const errors = [], blockedWrites = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', route => {
    const request = route.request(), url = new URL(request.url());
    if (url.origin !== origin) return route.abort();
    if (!['GET', 'HEAD'].includes(request.method()) && url.pathname !== '/api/auth/login') {
      blockedWrites.push(request.method() + ' ' + url.pathname);
      return route.abort();
    }
    return route.continue();
  });
  await page.goto(origin + '/login?redirect=/dialogue');
  await page.getByPlaceholder('请输入账号').fill(process.env.SMOKE_USERNAME);
  await page.getByPlaceholder('请输入密码').fill(process.env.SMOKE_PASSWORD);
  const loggedIn = page.waitForResponse(response => new URL(response.url()).pathname === '/api/auth/login');
  await page.locator('form button[type="submit"]').click();
  assert.equal((await loggedIn).status(), 200, 'Normal UI login must succeed; credentials/response are not logged');
  try { await page.locator('.dialogue-page.agent-report').waitFor(); }
  catch (error) {
    console.log(JSON.stringify({ page: await page.evaluate(() => ({ url: location.href, title: document.title, root: document.getElementById('app')?.childElementCount, visibleHeadings: [...document.querySelectorAll('h1,h2')].map(el => el.textContent), mainClasses: document.querySelector('.app-shell')?.className })), errors }));
    throw error;
  }
  await page.waitForFunction(() => !document.querySelector('.history-sync-notice'));
  const geometry = await page.evaluate(() => ({
    width: innerWidth, scrollWidth: document.documentElement.scrollWidth,
    main: document.querySelector('.dialogue-main').getBoundingClientRect().toJSON(),
    composer: document.querySelector('.composer-card').getBoundingClientRect().toJSON(),
    textarea: document.querySelector('.composer-card textarea').getBoundingClientRect().toJSON(),
    send: document.querySelector('.send-btn').getBoundingClientRect().toJSON(),
    oneSidebar: document.querySelectorAll('.sidebar').length === 1,
    historySeparate: Boolean(document.querySelector('.dialogue-page > .session-rail')),
    composerFont: getComputedStyle(document.querySelector('.composer-card textarea')).fontSize,
    navigationFont: getComputedStyle(document.querySelector('.menu-item')).fontSize,
    paletteInherited: getComputedStyle(document.documentElement).getPropertyValue('--c-brand').trim() === getComputedStyle(document.querySelector('.dialogue-page')).getPropertyValue('--c-brand').trim(),
  }));
  assert(geometry.scrollWidth <= geometry.width && geometry.oneSidebar && geometry.historySeparate && geometry.paletteInherited);
  assert(geometry.textarea.height >= 64 && geometry.send.width === 44, 'Original empty composer presentation must be restored');
  await page.screenshot({ path: new URL('dialogue-current.png', output).pathname.replace(/^\/([A-Z]:)/, '$1') });
  assert.deepEqual(errors, []); assert.deepEqual(blockedWrites, []);
  writeFileSync(new URL('checks.json', output), JSON.stringify({ scope: 'actual current local app and normal cookie login; no model/business requests or service reload', geometry, errors, blockedWrites }, null, 2));
  console.log(JSON.stringify({ passed: true, output: output.href, authenticated: true, chatRequests: 0 }));
} finally { await browser.close(); }
