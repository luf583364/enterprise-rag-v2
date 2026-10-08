import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from '../apps/web/node_modules/@playwright/test/index.mjs';
import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';

const root = fileURLToPath(new URL('../', import.meta.url));
let server;
let browser;
let passes = 0;
let verdict;

function check(condition, code) {
  if (!condition) throw new Error(code);
}

function safeHeaders(headers, artifactId, download = false) {
  const csp = headers['content-security-policy'] ?? '';
  check(csp.includes("default-src 'none'") && csp.includes("script-src 'none'"), 'P6_SAFE_CSP');
  check((headers['cache-control'] ?? '').includes('no-store'), 'P6_CACHE_CONTROL');
  check(headers['x-content-type-options'] === 'nosniff', 'P6_NOSNIFF');
  check((headers['content-type'] ?? '').startsWith('text/html'), 'P6_HTML_CONTENT_TYPE');
  if (download) {
    const disposition = headers['content-disposition'] ?? '';
    check(disposition.startsWith('attachment;') && disposition.includes(`filename="${artifactId}.html"`), 'P6_DOWNLOAD_DISPOSITION');
  }
}

async function apiStatus(page, url, method = 'GET', credentials = undefined) {
  return page.evaluate(async ({ url, method, credentials }) => {
    const response = await fetch(url, {
      method, credentials: 'include',
      ...(credentials ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(credentials) } : {}),
    });
    return response.status;
  }, { url, method, credentials });
}

async function verify() {
  check(Boolean(process.argv[2]), 'P6_INPUT_REQUIRED');
  const input = JSON.parse(readFileSync(process.argv[2], 'utf8'));
  const api = new URL(input.api_origin);
  check(['http:', 'https:'].includes(api.protocol) && ['127.0.0.1', 'localhost', '[::1]'].includes(api.hostname)
    && !api.username && !api.password && api.pathname === '/' && !api.search && !api.hash, 'P6_API_ORIGIN_INVALID');
  check(/^goal-report-[0-9a-f]{32}$/.test(input.artifact_id) && /^[0-9a-f]{64}$/.test(input.expected_html_sha256), 'P6_ARTIFACT_INPUT_INVALID');
  check(typeof input.content === 'string' && Array.isArray(input.citations), 'P6_PUBLIC_MESSAGE_INVALID');
  check(Array.isArray(input.expected_order_numbers) && input.expected_order_numbers.length > 0
    && input.expected_order_numbers.every((number) => /^RD\d{8,16}$/.test(number)), 'P6_SYNTHETIC_ORDERS_REQUIRED');
  check(['username', 'password', 'other_username', 'other_password'].every((key) => typeof input[key] === 'string' && input[key]), 'P6_SYNTHETIC_CREDENTIALS_REQUIRED');
  const output = path.resolve(input.output_dir);
  const relative = path.relative(root, output);
  check(relative && !relative.startsWith('..') && !path.isAbsolute(relative), 'P6_OUTPUT_DIRECTORY_INVALID');
  mkdirSync(output, { recursive: true });
  const publicMessage = { id: 'synthetic-p6-report', role: 'assistant', status: 'complete',
    content: input.content, citations: input.citations, table: null };
  const entry = `
import { createApp, h } from 'vue';
import { createPinia } from 'pinia';
import MessageBubble from '/src/components/MessageBubble.vue';
import '/src/styles/tokens.css';
const message = ${JSON.stringify(publicMessage)};
window.p6PublicMessage = message;
createApp({ render() { return h('main', {}, [h(MessageBubble, { message })]); } }).use(createPinia()).mount('#app');
`;
  server = await createServer({ root: path.join(root, 'apps/web'),
    server: { host: '127.0.0.1', port: 0, open: false, proxy: { '/api': { target: api.origin, changeOrigin: true } } },
    plugins: [{ name: 'p6-report-browser-fixture',
      resolveId(id) { if (id === 'virtual:p6-report') return '\0p6-report'; },
      load(id) { if (id === '\0p6-report') return entry; },
      configureServer(vite) {
        vite.middlewares.use('/__p6_report', async (_req, response) => {
          response.setHeader('Content-Type', 'text/html');
          response.end(await vite.transformIndexHtml('/__p6_report', '<!doctype html><html lang="zh-CN"><meta name="viewport" content="width=device-width, initial-scale=1"><style>body{margin:0;background:#f3f2e9;font-family:system-ui}main{max-width:980px;margin:24px auto;padding:16px}</style><div id="app"></div><script type="module" src="/@id/virtual:p6-report"></script></html>'));
        });
      },
    }],
  });
  await server.listen();
  const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
  const edge = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
  browser = await chromium.launch({ headless: true, ...(existsSync(edge) ? { executablePath: edge } : {}) });
  const context = await browser.newContext({ acceptDownloads: true, viewport: { width: 1440, height: 1100 }, serviceWorkers: 'block' });
  const blocked = [];
  await context.route('**/*', (route) => {
    const url = new URL(route.request().url());
    if ([origin, api.origin].includes(url.origin)) return route.continue();
    blocked.push(true);
    return route.abort();
  });
  await context.routeWebSocket('**/*', (route) => {
    const url = new URL(route.url());
    const httpOrigin = `${url.protocol === 'wss:' ? 'https:' : 'http:'}//${url.host}`;
    if ([origin, api.origin].includes(httpOrigin)) return route.connectToServer();
    blocked.push(true);
    return route.close();
  });
  const page = await context.newPage();
  let pageErrors = 0;
  page.on('pageerror', () => { pageErrors += 1; });
  const chatUrl = `${origin}/__p6_report`;
  const base = `/api/reports/goal-artifacts/${input.artifact_id}`;
  await page.goto(chatUrl);
  await page.locator('.message--assistant').waitFor();
  check(await page.evaluate((original) => JSON.stringify(window.p6PublicMessage) === JSON.stringify(original), publicMessage), 'P6_MESSAGE_MUTATED');
  const preview = page.locator(`a[href="${base}/preview"]`);
  const htmlExport = page.locator(`a[href="${base}/export?format=html"]`);
  check(await preview.count() === 1 && await htmlExport.count() === 1, 'P6_RENDERED_LINKS_MISSING');
  const chatScreenshot = path.join(output, 'p6-report-chat.png');
  await page.screenshot({ path: chatScreenshot, fullPage: true });
  passes += 1;
  check(await apiStatus(page, '/api/auth/login', 'POST', { username: input.username, password: input.password }) === 200, 'P6_OWNER_LOGIN_FAILED');
  const [previewResponse] = await Promise.all([
    page.waitForResponse((response) => response.url() === `${origin}${base}/preview`),
    preview.click(),
  ]);
  check(previewResponse.status() === 200, 'P6_PREVIEW_STATUS');
  safeHeaders(await previewResponse.allHeaders(), input.artifact_id);
  await page.waitForLoadState('domcontentloaded');
  const reportText = await page.locator('body').innerText();
  check(input.expected_order_numbers.every((number) => reportText.includes(number)), 'P6_REPORT_ORDERS_MISSING');
  check(/报告级统一业务时点[^\n]*未知/.test(reportText), 'P6_REPORT_DATE_NOT_UNKNOWN');
  const previewScreenshot = path.join(output, 'p6-report-preview.png');
  await page.screenshot({ path: previewScreenshot, fullPage: true });
  passes += 1;
  await page.goto(chatUrl);
  const [download, exportResponse] = await Promise.all([
    page.waitForEvent('download'),
    page.waitForResponse((response) => response.url() === `${origin}${base}/export?format=html`),
    page.locator(`a[href="${base}/export?format=html"]`).click(),
  ]);
  check(exportResponse.status() === 200, 'P6_EXPORT_STATUS');
  safeHeaders(await exportResponse.allHeaders(), input.artifact_id, true);
  check(download.suggestedFilename() === `${input.artifact_id}.html`, 'P6_DOWNLOAD_FILENAME');
  const downloadFile = path.join(output, `${input.artifact_id}.html`);
  await download.saveAs(downloadFile);
  check(createHash('sha256').update(readFileSync(downloadFile)).digest('hex') === input.expected_html_sha256, 'P6_DOWNLOAD_HASH_MISMATCH');
  passes += 1;
  check(await apiStatus(page, `${base}/export?format=pdf`) === 503, 'P6_PDF_NOT_EXPLICITLY_UNAVAILABLE');
  passes += 1;
  check(await apiStatus(page, '/api/auth/logout', 'POST') === 200, 'P6_LOGOUT_FAILED');
  check(await apiStatus(page, `${base}/preview`) === 401, 'P6_UNAUTHENTICATED_PREVIEW_NOT_DENIED');
  passes += 1;
  check(await apiStatus(page, '/api/auth/login', 'POST', { username: input.other_username, password: input.other_password }) === 200, 'P6_OTHER_LOGIN_FAILED');
  check(await apiStatus(page, `${base}/preview`) === 404, 'P6_OTHER_ACTOR_PREVIEW_NOT_HIDDEN');
  passes += 1;
  check(blocked.length === 0 && pageErrors === 0, 'P6_BROWSER_NETWORK_OR_PAGE_ERROR');
  verdict = { outcome: 'PASS', checks: passes, chat_screenshot: chatScreenshot,
    preview_screenshot: previewScreenshot, download_file: downloadFile, downloaded_html_hash_matches: true,
    preview_status: 200, html_export_status: 200, pdf_status: 503, logout_preview_status: 401, other_actor_preview_status: 404,
    remote_requests: blocked.length };
}

try {
  await verify();
} catch (error) {
  const reason = /^P6_[A-Z_]+$/.test(error?.message ?? '') ? error.message : 'P6_BROWSER_VERIFICATION_UNAVAILABLE';
  verdict = { outcome: 'FAIL', checks: passes, reason };
  process.exitCode = 1;
} finally {
  const cleanup = await Promise.allSettled([browser?.close(), server?.close()]);
  if (cleanup.some((result) => result.status === 'rejected')) {
    verdict = { outcome: 'FAIL', checks: passes, reason: 'P6_BROWSER_CLEANUP_FAILED' };
    process.exitCode = 1;
  }
}
console.log(JSON.stringify(verdict));
