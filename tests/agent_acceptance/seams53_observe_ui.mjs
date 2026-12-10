import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import fs from 'node:fs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const require = createRequire(path.join(root, 'apps/web/package.json'));
const { chromium } = require('@playwright/test');
const output = path.join(root, 'docs/reports/agent-comprehensive-20261102/evidence');
const batch = process.argv[4] ?? 'seams53';
if (!['seams53', 'seams54', 'seams55'].includes(batch)) throw new Error('Unknown observation batch');
const phase = process.argv[2] ?? 'running';
if (!['running', 'final', 'capability'].includes(phase)) throw new Error('Unknown observation phase');
const attempt = process.argv[3] ?? 'initial';
if (!/^(?:initial|batch-feedback|coverage-feedback|fields-roles)$/.test(attempt)) throw new Error('Unknown observation attempt');
const windowPath = path.join(output, `dsh-comparison-${batch}-${attempt}-window.json`);
if (!fs.existsSync(windowPath)) throw new Error('Observation window file does not exist');
const prefix = `dsh-comparison-${batch}-${attempt}-ui-${phase}`;
const window = JSON.parse(fs.readFileSync(windowPath, 'utf8'));
const session = window.documents.original.session;
const credentials = JSON.parse(fs.readFileSync(path.join(root, 'tests/ca27/credentials.json'), 'utf8'));
const browser = await chromium.launch({ headless: true });
let observedPage;
const responseReads = [];
const evidence = { sessionId: session.session_id, observedAt: new Date().toISOString(), batch, phase, attempt,
  origin: 'Business request started through API; this page only restores its history and GET event stream.',
  uiStartedBusinessRequest: false, errors: [], blockedMutations: [], reads: [], capabilityResponses: [], screenshots: [] };
try {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1050 } });
  await context.route('**/api/**', async route => {
    const req = route.request(), url = new URL(req.url());
    if (['GET', 'HEAD', 'OPTIONS'].includes(req.method())) {
      evidence.reads.push({ method: req.method(), path: url.pathname });
      return route.continue();
    }
    if (req.method() === 'POST' && url.pathname === '/api/auth/login') return route.continue();
    evidence.blockedMutations.push({ method: req.method(), path: url.pathname });
    return route.abort('blockedbyclient');
  });
  const page = await context.newPage();
  observedPage = page;
  page.on('pageerror', error => evidence.errors.push(error.message));
  page.on('response', response => {
    if (response.status() >= 400) evidence.errors.push(`HTTP ${response.status()} ${new URL(response.url()).pathname}`);
    const url = new URL(response.url());
    if (url.pathname === '/api/chat/attachments/capability') {
      responseReads.push(response.text().then(body => {
        evidence.capabilityResponses.push({ url: response.url(), status: response.status(),
          sessionId: url.searchParams.get('session_id'), body });
      }).catch(error => evidence.capabilityResponses.push({ url: response.url(), status: response.status(), readError: String(error) })));
    }
  });
  await page.goto('http://127.0.0.1:5198/login', { waitUntil: 'domcontentloaded' });
  await page.getByPlaceholder('请输入账号').fill(credentials.username);
  await page.getByPlaceholder('请输入密码').fill(credentials.password);
  await page.getByRole('button', { name: '进入工作台' }).click();
  await page.waitForURL(url => !url.pathname.includes('/login'));
  await page.goto('http://127.0.0.1:5198/dialogue', { waitUntil: 'domcontentloaded' });
  async function openHistory() {
    // The selected session may already be restored and its generated title can
    // differ from the original API-created title. Prefer its actual read path.
    await page.locator('.message-anchor').first().waitFor({ timeout: 12000 }).catch(() => {});
    if (evidence.reads.some(item => item.path === `/api/sessions/${session.session_id}/messages`)
      && await page.locator('.message-anchor').count()) return;
    const expand = page.getByRole('button', { name: '展开对话历史', exact: true });
    if (await expand.isVisible()) await expand.click();
    await page.locator('button.session-main').filter({ has: page.getByText(session.title, { exact: true }) }).first().click();
    await page.locator('.message-anchor').last().waitFor({ timeout: 30000 });
  }
  await openHistory();
  const progress = page.locator('.execution-progress').last();
  await progress.waitFor({ timeout: 10000 }).catch(error => {
    if (phase !== 'final') throw error;
  });
  if (phase === 'final' && !await progress.count()) {
    evidence.progressAbsent = true;
    evidence.summary = 'No process summary exists in restored history.';
    evidence.body = await page.locator('body').innerText();
    evidence.beforeRefresh = evidence.body;
    for (const suffix of ['failed-history', 'failed-refreshed']) {
      if (suffix === 'failed-refreshed') {
        await page.reload({ waitUntil: 'domcontentloaded' });
        await openHistory();
        evidence.afterRefresh = await page.locator('body').innerText();
      }
      const name = `${prefix}-${suffix}.png`;
      await page.screenshot({ path: path.join(output, name), fullPage: false });
      evidence.screenshots.push(name);
    }
    evidence.collapseExpandUnavailable = 'No process component is present; no completion or expansion state fabricated.';
  } else {
  await progress.scrollIntoViewIfNeeded();
  const summary = progress.locator('.execution-progress__summary');
  evidence.summary = await summary.innerText();
  evidence.body = await page.locator('body').innerText();
  async function capture(suffix) {
    const name = `${prefix}-${suffix}.png`;
    await page.screenshot({ path: path.join(output, name), fullPage: false });
    evidence.screenshots.push(name);
  }
  if (phase === 'capability') {
    evidence.attachmentButtons = await page.getByRole('button', { name: '附件', exact: true }).evaluateAll(nodes =>
      nodes.map(node => ({ text: node.textContent, disabled: node.disabled, title: node.title })));
    await capture('observed');
  } else if (phase === 'running') {
    await capture('observed');
    if (await summary.getAttribute('aria-expanded') === 'false') await summary.click();
    evidence.expandedProgress = await progress.innerText();
    await capture('expanded');
  } else {
    if (await summary.getAttribute('aria-expanded') === 'true') await summary.click();
    await capture('collapsed');
    if (await summary.getAttribute('aria-expanded') === 'false') await summary.click();
    evidence.expandedProgress = await progress.innerText();
    await capture('expanded');
    evidence.beforeRefresh = await page.locator('body').innerText();
    await page.reload({ waitUntil: 'domcontentloaded' });
    await openHistory();
    await page.locator('.execution-progress').last().waitFor({ timeout: 30000 });
    await page.locator('.execution-progress').last().scrollIntoViewIfNeeded();
    evidence.afterRefresh = await page.locator('body').innerText();
    evidence.expandedAfterRefresh = await page.locator('.execution-progress__summary').last().getAttribute('aria-expanded');
    await capture('refreshed');
  }
  }
} catch (error) {
  evidence.observationError = String(error);
  if (observedPage) {
    evidence.body = await observedPage.locator('body').innerText();
    await observedPage.screenshot({ path: path.join(output, `${prefix}-observation-error.png`) });
  }
  throw error;
} finally {
  await Promise.all(responseReads);
  fs.writeFileSync(path.join(output, `${prefix}.json`), JSON.stringify(evidence, null, 2));
  await browser.close();
  console.log(JSON.stringify({ sessionId: evidence.sessionId, phase, summary: evidence.summary,
    screenshots: evidence.screenshots, errors: evidence.errors, blockedMutations: evidence.blockedMutations }));
}
