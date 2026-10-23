// Normal local login and one fresh conversation; no policy changes or data egress grants.
import assert from 'node:assert/strict';
import { mkdirSync, writeFileSync } from 'node:fs';
import { chromium } from '../apps/web/node_modules/@playwright/test/index.mjs';

process.loadEnvFile(new URL('../.env', import.meta.url));
assert(process.env.SMOKE_USERNAME && process.env.SMOKE_PASSWORD);
assert.equal(process.env.FF_V2_ANALYTICS_SUMMARY_EGRESS_V1, 'false');
const origin = 'http://127.0.0.1:5173';
const historyOnly = process.argv.includes('--history');
const brief = process.argv.includes('--brief');
const historySession = process.argv.find(arg => arg.startsWith('--session='))?.slice('--session='.length);
assert(!historySession || historyOnly, 'Specific sessions are read-only history checks');
const output = new URL(`../logs/analysis-composition-runtime/${brief ? 'brief' : 'full'}/`, import.meta.url);
mkdirSync(output, { recursive: true });
const browser = await chromium.launch({ headless: true, executablePath: 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1080 }, reducedMotion: 'no-preference' });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.addInitScript(() => {
    const original = window.fetch;
    window.fetch = async (...args) => {
      const response = await original(...args);
      if (!String(args[0]).endsWith('/api/chat') || !response.body || !response.headers.get('content-type')?.includes('text/event-stream')) return response;
      const [ui, probe] = response.body.tee();
      window.actualChatWire = { chunks: [], events: [], done: false };
      void (async () => {
        const reader = probe.getReader(), decoder = new TextDecoder();
        let buffer = '';
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          window.actualChatWire.chunks.push({ time: performance.now(), bytes: value.length });
          buffer += decoder.decode(value, { stream: true });
          let end;
          while ((end = buffer.indexOf('\n\n')) >= 0) {
            const frame = buffer.slice(0, end); buffer = buffer.slice(end + 2);
            const type = frame.match(/^event: ?([^\r\n]+)/m)?.[1];
            if (type) window.actualChatWire.events.push(type);
            if (type === 'start') window.actualChatWire.requestId = JSON.parse(frame.match(/^data: ?(.+)$/m)[1]).request_id;
          }
        }
        window.actualChatWire.done = true;
      })();
      return new Response(ui, { status: response.status, statusText: response.statusText, headers: response.headers });
    };
  });
  await page.goto(origin + '/login?redirect=/dialogue');
  await page.getByPlaceholder('请输入账号').fill(process.env.SMOKE_USERNAME);
  await page.getByPlaceholder('请输入密码').fill(process.env.SMOKE_PASSWORD);
  await page.locator('form button[type="submit"]').click();
  await page.locator('.dialogue-page.agent-report').waitFor();
  if (historyOnly) {
    if (historySession) {
      await page.evaluate(async id => {
        const sessions=(await import('/src/stores/sessions.ts')).useSessionsStore();
        const dialogue=(await import('/src/stores/dialogue.ts')).useDialogueStore();
        await sessions.ensureHydrated();
        if (!sessions.selectSession(id, false)) throw new Error('Owned session not available');
        dialogue.selectSession(id);
      }, historySession);
    } else {
    await page.locator('.session-main').first().click();
    }
  } else {
  const newSession = await page.evaluate(async () => {
    const { useDialogueStore } = await import('/src/stores/dialogue.ts');
    const { useSessionsStore } = await import('/src/stores/sessions.ts');
    const { fetchNetworkAvailability } = await import('/src/api/networkPolicy.ts');
    const sessions=useSessionsStore(), dialogue=useDialogueStore();
    await sessions.ensureHydrated();
    const availability=await fetchNetworkAvailability();
    const method=availability?.methods.find(item=>item.answer_method==='cloud' && item.available);
    if (!method) throw new Error('No normally authorized cloud conversation method');
    const model=method.answer_model_options?.find(item=>item.is_default) ?? method.answer_model_options?.[0];
    const target=await sessions.createNetworkSession({contract_version:'network-policy.v1',answer_method:'cloud',answer_model_entry_id:model?.model_entry_id,expected_availability_revision:availability.availability_revision});
    sessions.selectSession(target.id,false);
    dialogue.selectSession(target.id);
    await dialogue.loadNetworkAvailability();
    return target.id;
  });
  await page.waitForFunction(async id => {
    const d=(await import('/src/stores/dialogue.ts')).useDialogueStore();
    return d.sessionId===id && d.messages.length===0 && d.networkState==='ready' && !d.networkBlocked;
  }, newSession);
  const composer = page.getByRole('combobox', { name: '输入对话问题' });
  await composer.fill(brief ? '2025年销售总额是多少？请只要总额，用一句话回答。' : '我想看一下，2025年全年的销售额情况。');
  await composer.press('Enter');
  await page.waitForFunction(() => window.actualChatWire?.done, undefined, { timeout: 120000 });
  }
  const answer = historyOnly
    ? page.locator(`.message--assistant:has(.metric-block--${brief ? 'single' : 'monthly'})`).last()
    : page.locator('.message--assistant').last();
  await answer.getByRole('button', { name: '复制助手回答', exact: true }).waitFor({ timeout: 20000 });
  const wire = await page.evaluate(() => window.actualChatWire);
  const evidence = await answer.evaluate(el => {
    const metric = el.querySelector('.metric-block');
    const actions = el.querySelector('.answer-footer__right');
    const footer = el.querySelector('.answer-footer');
    return {
      summary: Boolean(el.querySelector('.summary-copy')),
      summaryHeading: el.querySelector('.narrative-block h2')?.textContent,
      coreMetrics: metric?.querySelector('dl')?.children.length,
      headings: [...el.querySelectorAll('.narrative-block h2')].map(h => h.textContent),
      charts: el.querySelectorAll('.chart-block').length,
      detailsInitiallyHidden: Boolean(el.querySelector('.delivery-section.document-disclosure:not([open])')),
      quarterInitiallyHidden: Boolean(metric?.querySelector('.metric-quarterly:not([open])')),
      actionsAtLeft: Boolean(actions && footer && Math.abs(actions.getBoundingClientRect().left - footer.getBoundingClientRect().left) < 2),
    };
  });
  writeFileSync(new URL(historyOnly ? 'diagnostics-history.json' : 'diagnostics.json', output), JSON.stringify({ wire, evidence, text: await answer.innerText() }, null, 2));
  if (wire?.requestId && !evidence.summary) {
    const spans = await page.evaluate(async id => (await fetch('/api/observability/spans/' + id)).json(), wire.requestId);
    writeFileSync(new URL('routing-spans.json', output), JSON.stringify(spans, null, 2));
  }
  if (!historyOnly) {
    assert(wire.events.includes('delivery_chunk'), 'The loaded API must emit negotiated structured SSE');
    assert(wire.events.includes('answer_view') && wire.events.at(-1) === 'done');
  }
  assert(evidence.summary && evidence.coreMetrics === (brief ? 1 : 4) && evidence.actionsAtLeft, JSON.stringify(evidence));
  if (!historyOnly) {
    assert(evidence.headings.includes('一句话结论'));
    assert.equal(evidence.charts, brief ? 0 : 1);
    if (!brief) assert(evidence.headings.includes('核心发现') && evidence.detailsInitiallyHidden && evidence.quarterInitiallyHidden);
  }
  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async text => { window.copiedRuntimeAnswer = text; } } }));
  await answer.getByRole('button', { name: '复制助手回答', exact: true }).click();
  const copied = await page.evaluate(() => window.copiedRuntimeAnswer);
  assert(copied.includes('14,204,779,443.75 元'), 'Copy must preserve the exact annual total');
  if (!brief) assert(copied.includes('2025-Q1') && copied.includes('2025-Q4'), 'Copy must preserve hidden quarterly facts');
  await answer.locator('.metric-block').screenshot({ path: new URL('monthly.png', output).pathname.slice(1) });
  if (!brief) {
    await answer.locator('.metric-quarterly > summary').click();
    await answer.locator('.metric-quarterly table').waitFor();
    await answer.locator('.metric-block').screenshot({ path: new URL('quarterly.png', output).pathname.slice(1) });
    await answer.locator('.metric-quarterly > summary').click();
  }
  // A tall answer must fit inside the scroll viewport for an unclipped element capture.
  const answerHeight = await answer.evaluate(el => el.getBoundingClientRect().height);
  await page.setViewportSize({ width: 1440, height: Math.max(1080, Math.ceil(answerHeight + 420)) });
  await answer.screenshot({ path: new URL('answer.png', output).pathname.slice(1) });
  for (const width of [1440, 1680, 1920, 3840]) {
    await page.setViewportSize({ width, height: 1080 });
    const metric = answer.locator('.metric-block');
    const layout = await metric.evaluate(el => {
      const cards = [...el.querySelectorAll('.metric-overview > div')].map(card => card.getBoundingClientRect());
      const bounds=el.getBoundingClientRect();
      const value=el.querySelector('dd strong');
      const range=document.createRange();
      if (value) range.selectNodeContents(value);
      return { ordered: cards.every(card => Math.abs(card.top - cards[0].top) < 1), left: bounds.left, right: bounds.right, valueLines: value ? range.getClientRects().length : 0 };
    });
    assert(layout.ordered && layout.left >= 0 && layout.right <= width && (!brief || layout.valueLines === 1), `Statistics must remain in aligned rows inside the viewport: ${JSON.stringify({ width, ...layout })}`);
    await metric.screenshot({ path: new URL(`statistics-${width}.png`, output).pathname.slice(1) });
  }
  await page.locator('.chat-scroll').evaluate(el => { el.scrollTop = el.scrollHeight; el.dispatchEvent(new Event('scroll')); });
  await page.waitForFunction(() => !document.querySelector('.scroll-bottom-btn'));
  assert.deepEqual(errors, []);
  writeFileSync(new URL(historyOnly ? 'checks-history.json' : 'checks.json', output), JSON.stringify({ scope: historyOnly ? 'normal local login, real owned conversation restored, no new chat/model request' : 'normal local login, one new owned conversation, actual 2025 monthly query, existing no-egress policy retained', wire, evidence, errors }, null, 2));
  console.log(JSON.stringify({ passed: true, events: wire?.events.length ?? 0, networkChunks: wire?.chunks.length ?? 0, evidence }));
} finally { await browser.close(); }
