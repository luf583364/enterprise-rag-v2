/** UI replay of saved real task_progress events. Never invokes a model or business API. */
import assert from "node:assert/strict";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "../apps/web/node_modules/@playwright/test/index.mjs";
import { createServer } from "../apps/web/node_modules/vite/dist/node/index.js";

const root = fileURLToPath(new URL("../", import.meta.url));
const report = path.join(root, "docs/reports/agent-comprehensive-20261102");
const prefix = process.env.PROGRESS_UI_PREFIX ?? "progress-actual";
const captures = process.argv.slice(2).flatMap(file => {
  const state = JSON.parse(readFileSync(path.resolve(root, file), "utf8"));
  let answer = "";
  return (state.events ?? []).flatMap((event, index) => {
    if (event.type === "answer_delta") answer += event.content;
    return event.type === "task_progress" && event.progress.operations?.length
      ? [{ file, index, sessionId: state.session_id, question: state.payload?.message ?? "", answer, progress: event.progress }] : [];
  });
});
const selected = {
  running: captures.find(x => x.progress.status === "running" && x.progress.operations.some(op => op.status === "running" && op.detail))
    ?? captures.find(x => x.progress.status === "running" && x.progress.operations.some(op => op.status === "running")),
  completed: [...captures].reverse().find(x => x.progress.status === "completed"),
  failed: [...captures].reverse().find(x => x.progress.status === "failed") ?? captures.find(x => x.progress.operations.some(op => op.status === "failed")),
};
const missingStates = Object.entries(selected).filter(([, record]) => !record).map(([state]) => state);
assert.ok(selected.running, 'Missing real running operation snapshot');
let current = selected.running;
const entry = `
import {createApp,h,ref} from 'vue';
import {createPinia} from 'pinia';
import MessageBubble from '/src/components/MessageBubble.vue';
import '/src/styles/tokens.css';
import '/src/styles/themes.css';
import '/src/styles/agentConversation.css';
const record=ref(await (await fetch('/__record')).json());
window.progressReplay={set(value){record.value=value;}};
createApp({setup(){return()=>h('main',{class:'dialogue-page agent-report',style:'max-width:760px;margin:48px auto;padding:24px'},[
  h(MessageBubble,{reportMode:true,message:{id:'user',role:'user',content:record.value.question,status:'complete',citations:[]}}),
  h(MessageBubble,{reportMode:true,sessionId:record.value.sessionId,active:record.value.progress.status==='running',message:{id:record.value.progress.request_id,requestId:record.value.progress.request_id,
    role:'assistant',status:record.value.progress.status==='running'?'streaming':record.value.progress.status==='completed'?'complete':'error',
    content:record.value.answer,citations:[],executionProgress:record.value.progress}})
]);}}).use(createPinia()).mount('#app');`;
const virtual = "\0actual-progress-replay";
const server = await createServer({ root: path.join(root, "apps/web"), server: { host: "127.0.0.1", port: 0 }, plugins: [{
  name: "actual-progress-replay", resolveId(id) { if (id === "/__replay.js") return virtual; },
  load(id) { if (id === virtual) return entry; },
  configureServer(vite) {
    vite.middlewares.use('/__record', (_req, res) => { res.setHeader('Content-Type', 'application/json'); res.end(JSON.stringify(current)); });
    vite.middlewares.use('/__progress', (_req, res) => { res.setHeader('Content-Type', 'text/html'); res.end('<html><meta charset="utf-8"><body style="margin:0;background:var(--c-bg);color:var(--c-text)"><div id="app"></div><script type="module" src="/__replay.js"></script></body></html>'); });
  },
}] });
let browser;
const evidence = { kind: "UI replay from real events including actual dialogue parent styles; not a new end-to-end run", missing_states: missingStates, cases: {}, errors: [] };
try {
  await server.listen();
  const port = server.httpServer.address().port;
  browser = await chromium.launch({ headless: true, executablePath: existsSync(chromium.executablePath()) ? chromium.executablePath() : "C:/Program Files/Google/Chrome/Application/chrome.exe" });
  const page = await browser.newPage({ viewport: { width: 1100, height: 860 }, reducedMotion: "reduce" });
  page.on('pageerror', error => evidence.errors.push(error.message));
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.hostname !== '127.0.0.1' || url.port !== String(port) || url.pathname.startsWith('/api/')) return route.abort();
    return route.continue();
  });
  for (const [name, record] of Object.entries(selected)) {
    if (!record) continue;
    current = record;
    await page.goto(`http://127.0.0.1:${port}/__progress`);
    const summary = page.locator('.execution-progress__summary');
    await summary.waitFor();
    if (await summary.getAttribute('aria-expanded') === 'true') await summary.click();
    const collapsedImage = `${prefix}-${name}-collapsed.png`;
    await page.screenshot({ path: path.join(report, collapsedImage), fullPage: true });
    if (await summary.getAttribute('aria-expanded') !== 'true') await summary.click();
    const operations = page.locator('.execution-progress__operation');
    assert.equal(await operations.count(), record.progress.operations.length);
    const failedIndex = record.progress.operations.findIndex(op => op.status === 'failed');
    if (failedIndex >= 0 && await operations.nth(failedIndex).getAttribute('aria-expanded') !== 'true') await operations.nth(failedIndex).click();
    const appearance = await page.locator('.execution-progress').evaluate(el => {
      const s = getComputedStyle(el); return { background: s.backgroundColor, border: s.borderWidth, radius: s.borderRadius, shadow: s.boxShadow };
    });
    const rows = await page.locator('.execution-progress__records > li').evaluateAll(items => items.map(el => {
      const s = getComputedStyle(el), box = el.getBoundingClientRect();
      return { x: box.x, y: box.y, border: s.borderWidth, background: s.backgroundColor, radius: s.borderRadius, shadow: s.boxShadow };
    }));
    const columns = await page.locator('.execution-progress__records').evaluate(el => getComputedStyle(el).gridTemplateColumns);
    const image = `${prefix}-${name}.png`;
    await page.screenshot({ path: path.join(report, image), fullPage: true });
    evidence.cases[name] = { file: record.file, sequence: record.progress.sequence, appearance, rows, columns, image, collapsed_image: collapsedImage };
    assert.ok(rows.every((row, index) => row.x === rows[0].x && (!index || row.y > rows[index - 1].y)), 'Operation records must form one sequential column');
    assert.ok(rows.every(row => row.border === '0px' && row.background === 'rgba(0, 0, 0, 0)' && row.radius === '0px' && row.shadow === 'none'), 'Operation rows must have no card or separator decoration');
    assert.equal(appearance.border, '0px'); assert.equal(appearance.shadow, 'none');
    assert.equal(appearance.background, 'rgba(0, 0, 0, 0)'); assert.equal(appearance.radius, '0px');
    await summary.click();
    await page.evaluate(value => window.progressReplay.set(value), record);
    assert.equal(await summary.getAttribute('aria-expanded'), 'false');
    await page.reload(); await summary.waitFor();
    assert.equal(await summary.getAttribute('aria-expanded'), 'false');
    const first = await summary.innerText();
    if (record.progress.status !== 'running') {
      await page.waitForTimeout(1100);
      assert.equal(await summary.innerText(), first);
    }
    evidence.cases[name] = { file: record.file, event_index: record.index, request_id: record.progress.request_id,
      sequence: record.progress.sequence, status: record.progress.status, operations: record.progress.operations.length,
      image, collapsed_image: collapsedImage, appearance, rows, columns, manual_collapse_survives_update_and_reload: true, terminal_timer_frozen: record.progress.status !== 'running' };
  }
  assert.deepEqual(evidence.errors, []);
  writeFileSync(path.join(report, `${prefix}-ui-check.json`), JSON.stringify(evidence, null, 2));
  console.log(JSON.stringify(evidence));
} catch (error) {
  evidence.failure = error.message;
  writeFileSync(path.join(report, `${prefix}-ui-check.json`), JSON.stringify(evidence, null, 2));
  throw error;
} finally { if (browser) await browser.close(); await server.close(); }
