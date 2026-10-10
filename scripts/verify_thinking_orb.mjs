import assert from 'node:assert/strict';
import { existsSync, mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { chromium } from '../apps/web/node_modules/@playwright/test/index.mjs';
import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = path.join(root, 'artifacts/thinking-orb');
const entry = `
import { createApp, h, ref } from 'vue';
import { createPinia } from 'pinia';
import MessageBubble from '/src/components/MessageBubble.vue';
import ThinkingOrb from '/src/components/ThinkingOrb.vue';
import { useColorTheme } from '/src/composables/useColorTheme.ts';
import '/src/styles/tokens.css';
import '/src/styles/themes.css';
const message = ref({ id: 'orb-preview', role: 'assistant', status: 'streaming', content: '', citations: [] });
const standalone = ref(false);
const orbProps = ref({ state: 'working', size: 64, paused: false, dark: false });
window.orbPreview = { message, standalone, orbProps, processing: 0, setTheme: useColorTheme().setColorTheme };
createApp({ setup() { return () => h('main', { style: 'max-width:720px;margin:64px auto;padding:20px' }, [
  h('p', { style: 'color:var(--c-text-sub);font-size:13px' }, 'Agent 动效预览'),
  h(MessageBubble, { message: message.value, onOpenProcessing: () => window.orbPreview.processing++ }),
  standalone.value ? h(ThinkingOrb, orbProps.value) : null,
]); } }).use(createPinia()).mount('#app');
`;
const server = await createServer({
  root: path.join(root, 'apps/web'), configFile: path.join(root, 'apps/web/vite.config.ts'),
  server: { host: '127.0.0.1', port: 0, open: false },
  plugins: [{ name: 'orb-check', resolveId(id) { if (id === '/orb-check.js') return '\0orb-check'; },
    load(id) { if (id === '\0orb-check') return entry; },
    configureServer(server) { server.middlewares.use('/__orb', (_req, res) => {
      res.setHeader('Content-Type', 'text/html');
      res.end('<!doctype html><html lang="zh-CN"><meta charset="UTF-8"><body style="margin:0;background:var(--c-bg);font-family:system-ui"><div id="app"></div><script type="module" src="/orb-check.js"></script></body></html>');
    }); },
  }],
});
let browser;
try {
  await server.listen();
  const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
  const edge = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
  browser = await chromium.launch({ headless: true, ...(existsSync(edge) ? { executablePath: edge } : {}) });
  const page = await browser.newPage({ viewport: { width: 1000, height: 450 }, deviceScaleFactor: 2 });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', route => route.request().url().startsWith(origin + '/')
    && !new URL(route.request().url()).pathname.startsWith('/api/') ? route.continue() : route.abort());
  await page.goto(origin + '/__orb');
  const orb = page.locator('canvas.thinking-orb');
  await orb.waitFor();
  const pixels = () => orb.evaluate(canvas => canvas.toDataURL());
  const first = await pixels();
  await page.waitForTimeout(220);
  assert.notEqual(await pixels(), first, 'Particle frames must move');
  assert(await orb.evaluate(canvas => canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height)
    .data.some((value, index) => index % 4 === 3 && value > 0)), 'Particles must actually be painted');
  assert.equal(await page.locator('.message').count(), 0, 'Waiting must not create a message bubble');
  assert.equal(await page.locator('.assistant-thinking').innerText(), '助手');
  await page.getByRole('button', { name: '查看本次处理过程' }).click();
  assert.equal(await page.evaluate(() => window.orbPreview.processing), 1, 'Waiting row emits the existing processing event');
  assert.equal(await orb.evaluate(canvas => canvas.clientWidth), 20, 'The orb sits inline after the assistant label');
  assert.equal(await orb.evaluate(canvas => canvas.width), 40, 'The inline preset honors a 2x display');
  mkdirSync(output, { recursive: true });
  await page.screenshot({ path: path.join(output, 'working.png') });
  await page.evaluate(() => { window.orbPreview.message.value.activity = 'retrieving'; });
  await page.waitForFunction(() => document.querySelector('canvas').dataset.orbState === 'searching');
  await page.screenshot({ path: path.join(output, 'searching.png') });
  await page.evaluate(() => window.orbPreview.setTheme('slate'));
  await page.waitForFunction(() => document.documentElement.dataset.colorTheme === 'slate');
  await page.setViewportSize({ width: 390, height: 450 });
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'No mobile overflow');
  await page.screenshot({ path: path.join(output, 'mobile.png') });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.waitForTimeout(100);
  const reduced = await pixels();
  await page.waitForTimeout(220);
  assert.equal(await pixels(), reduced, 'Reduced motion must stop animation');
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.waitForTimeout(100);
  const resumed = await pixels();
  await page.waitForTimeout(220);
  assert.notEqual(await pixels(), resumed, 'Animation must resume when reduced motion is disabled');
  await page.evaluate(() => { window.orbPreview.message.value.content = '这是已到达的回答。'; });
  await page.waitForFunction(() => !document.querySelector('.assistant-thinking'));
  assert.equal(await page.locator('.message--assistant').count(), 1, 'Answer content replaces the waiting row with a bubble');
  assert((await page.locator('.message--assistant').innerText()).includes('这是已到达的回答。'));
  await page.screenshot({ path: path.join(output, 'answer.png') });
  await page.evaluate(() => { window.orbPreview.message.value.status = 'complete'; });
  await page.waitForFunction(() => !document.querySelector('canvas.thinking-orb'));
  await page.evaluate(() => { window.orbPreview.standalone.value = true; });
  await orb.waitFor();
  await page.waitForTimeout(100);
  await page.evaluate(() => { window.orbPreview.orbProps.value.paused = true; });
  await page.waitForTimeout(50);
  const paused = await pixels();
  await page.waitForTimeout(220);
  assert.equal(await pixels(), paused, 'Explicit paused must freeze the particle frame');
  for (const state of ['working', 'searching', 'solving', 'listening', 'connecting', 'weaving', 'composing', 'breathing', 'shaping']) {
    await page.evaluate(state => { window.orbPreview.orbProps.value = { state, size: 20, paused: true, dark: true }; }, state);
    await page.waitForFunction(state => document.querySelector('canvas').dataset.orbState === state, state);
    assert.equal(await orb.evaluate(canvas => canvas.width), 40, '20px preset must scale correctly on a 2x display');
  }
  await page.evaluate(() => { window.orbPreview.standalone.value = false; });
  await page.waitForFunction(() => !document.querySelector('canvas.thinking-orb'));
  assert.deepEqual(errors, []);
  console.log('PASS: inline assistant row without bubble, live particles, search state, theme, reduced motion, resume, answer transition, completion, pause, nine inline dark states');
  console.log(output);
} finally {
  await browser?.close();
  await server.close();
}
