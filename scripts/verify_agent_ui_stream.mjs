// Real HTTP SSE + actual DialogueView/store. All content is synthetic and gates are test-controlled.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync, unlinkSync } from 'node:fs';

const harness = readFileSync(new URL('./verify_theme_suite.mjs', import.meta.url), 'utf8');
const boundary = harness.indexOf('const checks = [];');
assert(boundary > 0);
const temporary = new URL(`./.agent-ui-stream-${process.pid}.mjs`, import.meta.url);
const middleware = String.raw`
      vite.middlewares.use('/api/chat', async (req, res) => {
        let raw = ''; for await (const chunk of req) raw += chunk;
        const request = JSON.parse(raw);
        assert.equal(request.stream, true);
        const send = (type, body) => res.write('event: ' + type + '\ndata: ' + JSON.stringify({ type, ...body }) + '\n\n');
        res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no' });
        send('start', { request_id: request.message, session_id: request.session_id, timestamp: '2026-10-20T13:00:00Z' });
        streams.set(request.message, { send, res, session: request.session_id, closed: false });
        res.on('close', () => { streams.get(request.message).closed = true; });
      });
`;
writeFileSync(temporary, harness.slice(0, boundary)
  .replace('logs/theme-suite-ui-20260911', `logs/agent-ui-handoff-20261020/stream-${Date.now()}`)
  .replace("      vite.middlewares.use('/__theme-suite'", middleware + "      vite.middlewares.use('/__theme-suite'") + String.raw`
const streams = new Map(), errors = [], writes = [], checks = [];
const structuredCases = JSON.parse(readFileSync(path.join(root, 'apps/web/src/utils/__fixtures__/delivery-stream-v1.json'), 'utf8'));
try {
  await server.listen();
  const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
  browser = await chromium.launch({ headless: true, executablePath: 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, reducedMotion: 'reduce' });
  page.setDefaultTimeout(15000);
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const url = new URL(route.request().url()), method = route.request().method();
    if (url.origin !== origin) return route.abort();
    if (url.pathname === '/api/chat') return route.continue();
    if (!url.pathname.startsWith('/api/')) return route.continue();
    if (!['GET', 'HEAD'].includes(method)) { writes.push(method + ' ' + url.pathname); return route.abort(); }
    if (url.pathname === '/api/model-access/v1/availability') return route.fulfill({ status: 503, json: { detail: 'feature disabled: FF_V2_NETWORK_MODES_V1' } });
    if (url.pathname.endsWith('/pending-task')) return route.fulfill({ json: { enabled: true, status: 'none', task: null } });
    if (url.pathname.endsWith('/memory-capability')) return route.fulfill({ json: { session_id: url.pathname.split('/')[3], enabled: true, mode: 'primary', session_revision: 2, turn_state: 'ready', client_history_required: false, client_message_writes_allowed: false, expected_revision_required: true } });
    const data = url.pathname.endsWith('/messages') ? [] : fixtureFor(url.pathname + url.search, method);
    return route.fulfill({ status: data === undefined ? 404 : 200, json: data ?? { detail: 'Synthetic fixture unavailable' } });
  });
  mkdirSync(output, { recursive: true });
  await page.goto(origin + '/__theme-suite?route=/dialogue');
  await page.waitForFunction(() => window.themeTest?.dialogue.networkState === 'off' && window.themeTest.sessions.activeDialogueSessionId.startsWith('example-session-'));
  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async text => { window.copiedAnswer = text; } } }));
  const activeSession = await page.evaluate(() => window.themeTest.dialogue.sessionId);
  const start = async name => {
    const previous = await page.evaluate(() => window.themeTest.dialogue.messages.at(-1)?.id);
    await page.evaluate(name => { window.themeTest.dialogue.sendMessage(name); }, name);
    await page.waitForFunction(({ name, previous }) => { const message = window.themeTest.dialogue.messages.at(-1); return message?.id !== previous && message?.requestId === name && message.status === 'streaming'; }, { name, previous });
    assert(streams.has(name));
    return streams.get(name);
  };
  const waitText = async text => page.waitForFunction(text => window.themeTest.dialogue.messages.at(-1)?.content.includes(text), text);
  const scrollTop = async () => page.locator('.chat-scroll').evaluate(el => el.scrollTop);
  const stream = await start('synthetic-stream-reading');
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.locator('.message--assistant .thinking-orb').last().waitFor();
  const moving = await page.locator('.message--assistant .thinking-orb').last().evaluate(async canvas => {
    const before = canvas.toDataURL();
    for (let i = 0; i < 12; i++) await new Promise(requestAnimationFrame);
    return before !== canvas.toDataURL();
  });
  assert(moving, 'The active report-mode thinking orb must animate');
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const paragraph = '这是隔离的界面测试内容，使用真实 HTTP SSE 分块传输，不包含任何企业业务数据。';
  stream.send('answer_delta', { content: Array(18).fill(paragraph).join('\n\n') });
  await waitText(paragraph);
  await page.waitForFunction(() => { const el = document.querySelector('.chat-scroll'); return el.scrollTop > 100; });
  const input = page.getByRole('combobox', { name: '输入对话问题' });
  await input.fill('尚未发送的中文草稿');
  await input.focus();
  await input.evaluate(el => { window.stableComposer = el; el.setSelectionRange(2, 5); el.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true })); });
  stream.send('answer_delta', { content: '\n\n第二块真实到达。' });
  await waitText('第二块真实到达。');
  assert.deepEqual(await input.evaluate(el => ({ same: el === window.stableComposer, draft: el.value, start: el.selectionStart, end: el.selectionEnd, focused: el === document.activeElement })), { same: true, draft: '尚未发送的中文草稿', start: 2, end: 5, focused: true });
  await input.dispatchEvent('keydown', { key: 'Enter', isComposing: true });
  assert.equal(streams.size, 1, 'IME Enter must not submit');
  await input.dispatchEvent('compositionend');
  await page.locator('.chat-scroll').dispatchEvent('wheel', { deltaY: -1 });
  const pausedAt = await scrollTop();
  stream.send('answer_delta', { content: '\n\n' + Array(4).fill(paragraph).join('\n\n') + '\n阅读暂停。' });
  await waitText('阅读暂停。');
  assert(Math.abs((await scrollTop()) - pausedAt) < 2, 'An upward reading gesture near bottom must latch pause');
  await page.getByRole('button', { name: '回到最新输出' }).click();
  await page.waitForFunction(() => { const el = document.querySelector('.chat-scroll'); return el.scrollHeight - el.clientHeight - el.scrollTop < 3; });
  await page.locator('.message--assistant .safe-markdown').last().evaluate(el => { const range = document.createRange(); range.selectNodeContents(el); const selection = getSelection(); selection.removeAllRanges(); selection.addRange(range); });
  await page.waitForFunction(() => Boolean(getSelection().toString()));
  const selectionAt = await scrollTop();
  stream.send('answer_delta', { content: '\n\n选区保持期间新增。' });
  await waitText('选区保持期间新增。');
  assert(Math.abs((await scrollTop()) - selectionAt) < 2, 'Selecting content must pause follow');
  await page.evaluate(() => getSelection().removeAllRanges());
  await page.locator('.chat-scroll').evaluate(el => { el.scrollTop = el.scrollHeight; el.dispatchEvent(new Event('scroll')); });
  await page.waitForFunction(() => !document.querySelector('.scroll-bottom-btn'));
  stream.send('answer_delta', { content: '\n\n手动到底后恢复跟随。' });
  await waitText('手动到底后恢复跟随。');
  await page.waitForFunction(() => { const el = document.querySelector('.chat-scroll'); return el.scrollHeight - el.clientHeight - el.scrollTop < 4 && !document.querySelector('.scroll-bottom-btn'); });
  checks.push({ case: 'real HTTP text chunks; stable composer, draft, focus, selection and IME; reading pause', passed: true });
  console.log('Reading and composer checks passed');

  const other = await page.evaluate(() => window.themeTest.sessions.sessions.find(s => s.type === 'dialogue' && s.id !== window.themeTest.dialogue.sessionId).id);
  await page.evaluate(other => { window.themeTest.sessions.selectSession(other, false); window.themeTest.dialogue.selectSession(other); }, other);
  await page.waitForFunction(other => window.themeTest.dialogue.sessionId === other, other);
  console.log(JSON.stringify(await page.evaluate(() => ({ session: window.themeTest.dialogue.sessionId, active: window.themeTest.sessions.activeDialogueSessionId, count: window.themeTest.dialogue.messages.length }))));
  stream.send('answer_delta', { content: '\n\n旧会话仍在后台接收。' });
  await page.waitForFunction(session => window.themeTest.dialogue.messagesBySession[session].at(-1).content.includes('旧会话仍在后台接收。'), activeSession);
  await page.waitForFunction(() => !document.querySelector('.message-list')?.textContent.includes('这是隔离的界面测试内容'));
  assert.equal(await page.locator('.message-list').innerText().catch(() => ''), '', 'Another session must not render background deltas');
  stream.send('done', { request_id: 'synthetic-stream-reading', latency_ms: 500 }); stream.res.end();
  await page.evaluate(session => { window.themeTest.sessions.selectSession(session, false); window.themeTest.dialogue.selectSession(session); }, activeSession);
  await page.waitForFunction(() => window.themeTest.dialogue.messages.at(-1).status === 'complete');
  checks.push({ case: 'session switch isolates background stream and restores completed output', passed: true });

  const stopped = await start('synthetic-stop');
  stopped.send('answer_delta', { content: '这段内容在停止前已真实接收。' });
  await waitText('停止前');
  await page.getByRole('button', { name: '停止回答', exact: true }).click();
  await page.waitForFunction(() => window.themeTest.dialogue.messages.at(-1).status === 'error');
  stopped.send('answer_delta', { content: '不可出现的迟到片段' }); stopped.res.end();
  const stoppedMessage = await page.evaluate(() => window.themeTest.dialogue.messages.at(-1));
  assert(stoppedMessage.content.includes('停止前'));
  assert(stoppedMessage.content.includes('当前内容可能不完整'));
  assert(!stoppedMessage.content.includes('不可出现'));
  checks.push({ case: 'stop keeps partial output; late data ignored; not complete', passed: true });

  const broken = await start('synthetic-eof');
  broken.send('answer_delta', { content: '连接结束前的部分内容。' });
  await waitText('连接结束前'); broken.res.end();
  await page.waitForFunction(() => window.themeTest.dialogue.messages.at(-1).status === 'error');
  const failure = await page.evaluate(() => window.themeTest.dialogue.messages.at(-1));
  assert(failure.content.includes('连接结束前'));
  assert(failure.traceSnapshot.error.includes('stream_incomplete'));
  checks.push({ case: 'EOF without done remains failed and retains received content', passed: true });

  for (const { view, chunks } of structuredCases) {
    const result = await start(view.request_id);
    await input.evaluate(el => { window.stableStructuredInput = el; });
    let chartRemembered = false, openedDetails = false;
    for (const event of chunks) {
      const payload = event.payload;
      result.send('delivery_chunk', Object.fromEntries(Object.entries(event).filter(([key]) => key !== 'type')));
      await page.waitForFunction(sequence => window.themeTest.dialogue.messages.at(-1)?.deliveryDraft?.sequence === sequence, event.sequence);
      const block = await page.evaluate(() => window.themeTest.dialogue.messages.at(-1).deliveryDraft.blocks.at(-1));
      if (payload.operation === 'block_start' && payload.header.kind === 'metric_grid') {
        assert.equal(await page.locator('.delivery-draft [aria-label="待接收"]').count(), payload.header.items.length);
        await page.screenshot({ path: path.join(output, view.schema_version + '-metric-waiting.png') });
      }
      if (payload.operation === 'metric') {
        const waiting = block.header.items.length - block.metrics.length;
        assert.equal(await page.locator('.delivery-draft [aria-label="待接收"]').count(), waiting);
        const localized = await page.evaluate(async item => (await import('/src/components/delivery/businessDisplay.ts')).businessDisplayValue(item.formatted_value, item.metric_id), payload.item);
        assert.equal(await page.locator('[data-metric-id="' + payload.item.metric_id + '"] dd strong').last().textContent(), localized);
      }
      if (payload.operation === 'block_start' && payload.header.kind !== 'citations' && payload.header.visibility === 'details' && !openedDetails) {
        await page.locator('.delivery-draft details').last().locator('summary').first().click();
        await page.locator('.delivery-draft details').last().evaluate(el => { window.stableStructuredDetails = el; });
        openedDetails = true;
      }
      if (payload.operation === 'row') assert.equal(block.rows.at(-1).cells.length, block.header.columns.length);
      if (payload.operation === 'chart_period') {
        assert.equal(block.periods.at(-1).length, block.header.series.length);
        const waitingRows = await page.locator('.chart-receiving tbody tr').evaluateAll(rows => rows.filter(row => row.textContent.includes('待接收')).length);
        assert.equal(waitingRows, block.header.categories.length - block.periods.length);
        if (block.periods.length === 1) await page.screenshot({ path: path.join(output, view.schema_version + '-chart-first-period.png') });
      }
      if (payload.operation === 'block_end' && block.header.kind === 'chart') {
        await page.locator('.message--assistant').last().locator('.delivery-draft .chart-block').waitFor();
        await page.locator('.message--assistant').last().locator('.delivery-draft .chart-block').evaluate(el => { window.stableStructuredChart = el; });
        chartRemembered = true;
      }
    }
    result.send('answer_view', { view_model: view });
    result.send('done', { request_id: view.request_id, latency_ms: 1 }); result.res.end();
    await page.waitForFunction(() => window.themeTest.dialogue.messages.at(-1).status === 'complete');
    assert.equal(await input.evaluate(el => el === window.stableStructuredInput), true);
    if (chartRemembered) assert.equal(await page.locator('.message--assistant').last().locator('.delivery-draft .chart-block').evaluate(el => el === window.stableStructuredChart), true, 'Final sealing must not replace the chart DOM');
    if (openedDetails) assert.equal(await page.evaluate(() => window.stableStructuredDetails.isConnected && window.stableStructuredDetails.open), true);
    await page.locator('.message--assistant').last().getByRole('button', { name: '复制助手回答', exact: true }).click();
    const copied = await page.evaluate(() => window.copiedAnswer);
    assert(view.citations.every(c => copied.includes(c.citation_id)), 'Copy must retain canonical citation references');
    assert(!copied.includes('正在接收'), 'Final copy must not contain reception status');
    const footer = await page.locator('.message--assistant').last().locator('.answer-footer').evaluate(el => ({
      left: el.getBoundingClientRect().left, actions: el.querySelector('.answer-footer__right').getBoundingClientRect().left,
    }));
    assert(Math.abs(footer.left - footer.actions) < 2, 'Answer actions must start at the left edge');
    checks.push({ case: view.schema_version + ': true structured SSE; no future values; atomic rows/periods; stable final DOM', events: chunks.length, passed: true });
  }
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  const chart = page.locator('.message--assistant').last().locator('.chart-block .chart').first();
  await chart.locator('canvas').waitFor();
  const themeResults = [];
  for (const theme of ['original', 'slate', 'apricot', 'violet']) {
    await page.evaluate(async theme => {
      (await import('/src/composables/useColorTheme.ts')).useColorTheme().setColorTheme(theme);
      await new Promise(requestAnimationFrame);
    }, theme);
    const actual = await chart.evaluate(el => {
      const option = el.__vueParentComponent.exposed.getOption();
      const css = getComputedStyle(document.documentElement);
      return { color: option.color[0], brand: css.getPropertyValue('--c-brand').trim(),
        font: option.textStyle.fontFamily, expectedFont: css.getPropertyValue('--font-sans').trim(),
        values: option.series.map(series => series.data) };
    });
    themeResults.push({ theme, ...actual });
  }
  writeFileSync(path.join(output, 'chart-theme-checks.json'), JSON.stringify(themeResults, null, 2));
  for (const actual of themeResults) {
    assert.equal(actual.color, actual.brand, actual.theme + ': chart must follow system brand');
    assert.equal(actual.font, actual.expectedFont, actual.theme + ': chart must follow system font');
    assert.deepEqual(actual.values, themeResults[0].values, 'Theme switching must preserve verified data');
  }
  await chart.scrollIntoViewIfNeeded();
  await page.screenshot({ path: path.join(output, 'answer-view-v2-violet-theme.png') });
  checks.push({ case: 'structured chart follows all four system palettes and fonts without changing verified data', passed: true });
  const { view: burstView, chunks: burstChunks } = structuredCases[0];
  const burst = await start(burstView.request_id);
  await page.evaluate(() => {
    window.burstSnapshots = [];
    window.burstObserver = new MutationObserver(() => {
      const answer = [...document.querySelectorAll('.message--assistant')].at(-1);
      const text = answer?.querySelector('.delivery-draft .summary-copy')?.textContent.trim() ?? '';
      window.burstSnapshots.push({ length: text.length, actions: Boolean(answer?.querySelector('.answer-footer')) });
    });
    window.burstObserver.observe(document.querySelector('.message-list'), { subtree: true, childList: true, characterData: true });
  });
  for (const event of burstChunks) burst.send('delivery_chunk', Object.fromEntries(Object.entries(event).filter(([key]) => key !== 'type')));
  burst.send('answer_view', { view_model: burstView });
  burst.send('done', { request_id: burstView.request_id, latency_ms: 1 }); burst.res.end();
  await page.locator('.message--assistant').last().getByRole('button', { name: '复制助手回答', exact: true }).waitFor();
  const reveal = await page.evaluate(() => { window.burstObserver.disconnect(); return window.burstSnapshots; });
  const summaryLength = burstView.blocks.find(block => block.kind === 'summary').body.length;
  assert(reveal.some(state => state.length > 0 && state.length < summaryLength && !state.actions), 'A network burst must still reveal the received summary progressively before final actions');
  checks.push({ case: 'structured SSE burst retains verified state immediately and reveals summary with the existing text writer', passed: true });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  for (const mode of ['stop', 'eof']) {
    const { view, chunks } = structuredCases[0];
    const partial = await start(view.request_id);
    for (const event of chunks) {
      partial.send('delivery_chunk', Object.fromEntries(Object.entries(event).filter(([key]) => key !== 'type')));
      await page.waitForFunction(sequence => window.themeTest.dialogue.messages.at(-1)?.deliveryDraft?.sequence === sequence, event.sequence);
      if (event.payload.operation === 'metric') break;
    }
    if (mode === 'stop') await page.getByRole('button', { name: '停止回答', exact: true }).click();
    partial.res.end();
    await page.waitForFunction(() => window.themeTest.dialogue.messages.at(-1).status === 'error');
    const kept = await page.evaluate(() => window.themeTest.dialogue.messages.at(-1));
    assert(kept.deliveryDraft && !kept.answerView, 'A partial draft cannot become a sealed result');
    assert(kept.deliveryDraft.blocks.some(b => b.metrics.length > 0), 'Received metrics must survive stop and EOF');
    assert.equal(await page.locator('.message--assistant').last().locator('.resource-block button:not(:disabled)').count(), 0);
    await page.locator('.message--assistant').last().getByRole('button', { name: '复制助手回答', exact: true }).click();
    assert((await page.evaluate(() => window.copiedAnswer)).includes('本次回答未完成'));
    checks.push({ case: 'structured ' + mode + ': retained received facts, disabled formal artifacts and marked partial copy', passed: true });
  }
  assert.deepEqual(errors, []); assert.deepEqual(writes, []);
  await page.screenshot({ path: path.join(output, 'stream-error-retained.png') });
  writeFileSync(path.join(output, 'checks.json'), JSON.stringify({ scope: 'technical browser acceptance using synthetic real HTTP SSE; not real business/model acceptance', checks, errors, writes }, null, 2));
  console.log(JSON.stringify({ passed: true, output, checks: checks.length }));
} finally {
  for (const stream of streams.values()) stream.res.end();
  if (browser) await browser.close();
  await server.close();
}
`);
try { await import(temporary.href); } finally { unlinkSync(temporary); }
