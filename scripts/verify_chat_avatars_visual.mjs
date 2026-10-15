/** Synthetic identity/message smoke. No real accounts or backend requests. */
import assert from "node:assert/strict";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "../apps/web/node_modules/@playwright/test/index.mjs";
import { createServer } from "../apps/web/node_modules/vite/dist/node/index.js";

const root = fileURLToPath(new URL("../", import.meta.url));
const output = path.join(root, "logs/thinking-routing-20261015/visual");
mkdirSync(output, { recursive: true });
const entryId = "\0chat-avatar-fixture";
const entry = `
import { createApp, h, ref } from 'vue';
import { createPinia } from 'pinia';
import ChatContainer from '/src/components/ChatContainer.vue';
import { useAuthStore } from '/src/stores/auth';
import '/src/styles/tokens.css';
import '/src/styles/themes.css';
const app = createApp({ setup() {
  const auth = useAuthStore();
  const history = () => [
    {id:'u1', role:'user', status:'complete', content:'请介绍合成样本公司，并列出资料来源。', citations:[]},
    {id:'a1', role:'assistant', status:'complete', content:'这是用于检查头像和布局的合成回答。\\n\\n| 属性 | 内容 |\\n| --- | --- |\\n| 公司 | 合成样本公司 |\\n| 资料 | 本地演示内容 |', citations:[]},
    {id:'u2', role:'user', status:'complete', content:'那法定代表人是谁？', citations:[]},
    {id:'a2', role:'assistant', status:'complete', content:'当前为界面验证示例，不包含真实业务资料。', citations:[]},
  ];
  const messages = ref(history());
  const running = ref(false);
  let serial = 0;
  window.fixture = {
    opened:0,
    user(display_name, username='fixture-user', role='viewer') {
      auth.user = { user_id:'fixture-identity', display_name, username, role, status:'ACTIVE' };
    },
    reset() { running.value = false; messages.value = history(); },
    prepare() { running.value = true; },
    start() {
      running.value = true;
      messages.value.push({id:'u'+(++serial+10), role:'user', status:'complete', content:'请继续核对来源。', citations:[]});
      messages.value.push({id:'a'+(serial+10), role:'assistant', status:'streaming', content:'', citations:[]});
    },
    patch(patch) {
      Object.assign(messages.value[messages.value.length-1], patch);
      if (patch.status === 'complete' || patch.status === 'error') running.value = false;
    },
    stale() { messages.value[1].status='streaming'; messages.value[1].activity='retrieving'; },
  };
  window.fixture.user('张三');
  return () => h('main', {style:'height:100dvh;display:flex;flex-direction:column'}, [
    h('header', {style:'padding:20px 32px;border-bottom:1px solid var(--c-border)'}, '智能对话 · 头像验证（合成资料）'),
    h(ChatContainer, {messages:messages.value, submitting:running.value,onOpenProcessing:()=>{window.fixture.opened++;}}),
  ]);
} });
app.use(createPinia()); app.mount('#fixture');
`;
const server = await createServer({
  root: path.join(root, "apps/web"), configFile: path.join(root, "apps/web/vite.config.ts"),
  logLevel: "error", server: { host: "127.0.0.1", port: 0, open: false },
  plugins: [{ name: "chat-avatar-fixture",
    resolveId(id) { return id === "/__avatar-entry.js" ? entryId : null; },
    load(id) { return id === entryId ? entry : null; },
    configureServer(vite) { vite.middlewares.use("/__avatar-smoke", (_request, response) => {
      response.setHeader("Content-Type", "text/html; charset=utf-8");
      response.end('<!doctype html><html lang="zh-CN"><meta name="viewport" content="width=device-width,initial-scale=1"><title>聊天头像验证</title><body><div id="fixture"></div><script type="module" src="/__avatar-entry.js"></script></body></html>');
    }); },
  }],
});

let browser;
const checks = [];
try {
  await server.listen();
  const port = server.httpServer.address().port;
  browser = await chromium.launch({ headless: true, executablePath: existsSync(chromium.executablePath())
    ? chromium.executablePath() : "C:/Program Files/Google/Chrome/Application/chrome.exe" });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errors = [];
  const apiRequests = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/*", route => {
    const url = new URL(route.request().url());
    if (url.hostname !== "127.0.0.1" || url.port !== String(port)) return route.abort();
    if (url.pathname.startsWith("/api/")) { apiRequests.push(url.pathname); return route.abort(); }
    return route.continue();
  });
  await page.goto(`http://127.0.0.1:${port}/__avatar-smoke`);
  await page.locator(".user-avatar").first().waitFor();
  assert.equal(await page.locator('[data-avatar-state="default"]').count(), 2);
  for (const [display, username, role, expected] of [
    ["Shuker", "fixture-user", "viewer", "S"], ["admin", "admin", "admin", "A"],
    ["张三", "zhang", "viewer", "张"], ["李明", "li", "viewer", "李"],
    ["", "admin", "admin", "A"], ["", "", "viewer", "用"],
    ["person@example.com", "person@example.com", "viewer", "用"],
  ]) {
    await page.evaluate(args => window.fixture.user(...args), [display, username, role]);
    await page.waitForFunction(value => [...document.querySelectorAll(".user-avatar")].every(el => el.textContent === value), expected);
  }
  checks.push("Authenticated store: English/Chinese names, username fallback, admin/viewer, safe default/email");
  await page.evaluate(() => window.fixture.user("张三"));
  await page.waitForFunction(() => [...document.querySelectorAll(".assistant-avatar")].every(image => image.complete && image.naturalWidth > 0));
  const geometry = await page.evaluate(() => {
    const user = document.querySelector(".user-avatar");
    const assistant = document.querySelector(".assistant-avatar");
    const bubble = document.querySelector(".message--user");
    const image = document.createElement("canvas");
    image.width = assistant.naturalWidth; image.height = assistant.naturalHeight;
    const ctx = image.getContext("2d"); ctx.drawImage(assistant, 0, 0);
    return { user: [user.offsetWidth, user.offsetHeight], assistant: [assistant.offsetWidth, assistant.offsetHeight],
      color: getComputedStyle(user).color, background: getComputedStyle(user).backgroundColor,
      userAnimation: getComputedStyle(user).animationName,
      rightAligned: user.getBoundingClientRect().left >= bubble.getBoundingClientRect().right,
      gap: user.getBoundingClientRect().left - bubble.getBoundingClientRect().right,
      imageLoaded: assistant.complete && assistant.naturalWidth > 0,
      originalCornerAlpha: ctx.getImageData(0, 0, 1, 1).data[3] };
  });
  assert.deepEqual(geometry.user, [26, 26]);
  assert.deepEqual(geometry.assistant, [28, 28]);
  assert.equal(geometry.background, "rgb(84, 124, 207)");
  assert.equal(geometry.color, "rgb(255, 255, 255)");
  assert.equal(geometry.userAnimation, "none");
  assert.equal(geometry.rightAligned, true);
  assert.equal(geometry.gap, 12);
  assert.equal(geometry.imageLoaded, true);
  checks.push("Original image loaded; exact sizes/colors/gap and right alignment; static user");

  await page.evaluate(() => window.fixture.start());
  const active = page.locator(".assistant-avatar").last();
  await page.waitForFunction(() => document.querySelectorAll('[data-avatar-state="thinking"]').length === 1);
  assert.equal(await page.locator('[data-avatar-state="default"]').count(), 2);
  assert.equal(await page.locator('.thinking-orb[data-orb-state="working"]').count(),1);
  await page.waitForFunction(()=>document.querySelector('.assistant-thinking .message__duration')?.textContent==='1 秒');
  await page.screenshot({path:path.join(output,'thinking-seconds.png'),fullPage:true});
  await page.evaluate(() => window.fixture.patch({activity: "retrieving"}));
  await page.waitForFunction(() => document.querySelectorAll('[data-avatar-state="retrieving"]').length === 1);
  assert.match(await active.evaluate(el => getComputedStyle(el).animationName), /^avatar-retrieving/);
  assert.equal(await page.locator('.thinking-orb[data-orb-state="searching"]').count(),1);
  await page.locator(".assistant-thinking").click();
  assert.equal(await page.evaluate(()=>window.fixture.opened),1);
  for(const [phase,state] of [['evidence','weaving'],['analysis','solving'],['delivery','composing']]){
    await page.evaluate(phase=>window.fixture.patch({activity:undefined,executionProgress:{schema_version:'execution-task-progress.v2',request_id:'fixture',agent_run_id:null,sequence:1,phase,status:'running',nodes:[],plan_revision:1}}),phase);
    await page.locator(`.thinking-orb[data-orb-state="${state}"]`).waitFor();
  }
  await page.evaluate(() => window.fixture.patch({activity: undefined, content: "正在形成合成回答。"}));
  await page.waitForFunction(() => document.querySelectorAll('[data-avatar-state="thinking"]').length === 1);
  await page.evaluate(() => window.fixture.patch({status: "complete"}));
  await page.waitForFunction(() => document.querySelectorAll('[data-avatar-state="done"]').length === 1);
  await page.waitForFunction(() => document.querySelectorAll('[data-avatar-state="default"]').length === 3);
  assert.equal(await page.locator('.thinking-orb').count(),0);
  const completedTime=await page.locator('.message__duration').last().textContent();
  await page.waitForTimeout(1100);assert.equal(await page.locator('.message__duration').last().textContent(),completedTime);
  await page.evaluate(() => { window.fixture.start(); window.fixture.patch({status: "error", content: "合成失败，可查看处理详情。"}); });
  await page.waitForFunction(() => document.querySelectorAll('[data-avatar-state="default"]').length === 4);
  assert.equal(await page.locator('[data-avatar-state="done"]').count(), 0);
  const failedTime=await page.locator('.message__duration').last().textContent();
  await page.waitForTimeout(1100);assert.equal(await page.locator('.message__duration').last().textContent(),failedTime);
  await page.evaluate(()=>window.fixture.patch({traceSnapshot:{startedAt:1,latencyMs:17719}}));
  assert.equal(await page.locator('.message__duration').last().textContent(),'用时 17.72 秒');
  await page.screenshot({path:path.join(output,'failed-seconds.png'),fullPage:true});
  await page.evaluate(() => { window.fixture.reset(); window.fixture.start(); });
  await page.waitForFunction(() => document.querySelectorAll('[data-avatar-state="thinking"]').length === 1);
  await page.evaluate(() => window.fixture.patch({status: "complete", content: "合成完成。"}));
  await page.waitForFunction(() => document.querySelectorAll('[data-avatar-state="done"]').length === 1);
  await page.evaluate(() => window.fixture.prepare());
  await page.waitForFunction(() => document.querySelectorAll('[data-avatar-state="done"]').length === 0);
  await page.evaluate(() => { window.fixture.reset(); window.fixture.stale(); });
  await page.waitForFunction(() => document.querySelectorAll('[data-avatar-state="default"]').length === 2);
  await page.evaluate(() => window.fixture.patch({status: "streaming", activity: "retrieving"}));
  assert.equal(await page.locator('[data-avatar-state="retrieving"]').count(), 0);
  checks.push("Only active message animates: thinking/retrieving/output/done/reset/error/stale history");
  checks.push("Original ThinkingOrb restored across phases; seconds update only for active request, freeze on completion/failure, prefer recorded server duration, no invented history timing; processing click preserved");

  await page.evaluate(() => { window.fixture.reset(); window.fixture.start(); });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.waitForFunction(() => document.querySelectorAll('[data-avatar-state="thinking"]').length === 1);
  assert.equal(await active.evaluate(el => getComputedStyle(el).animationName), "none");
  await page.evaluate(() => window.fixture.reset());
  // The app currently has palette themes only; simulate a dark host through its existing surface tokens.
  for (const theme of ["light", "dark"]) {
    await page.evaluate(dark => {
      const style = document.documentElement.style;
      for (const [key, value] of Object.entries({"--c-bg":"#191c22", "--c-surface-soft":"#242832", "--c-text":"#f3f4f6", "--c-text-sub":"#c5cbd7", "--c-brand-soft":"#263a52", "--c-border":"#39424e"})) {
        if (dark) style.setProperty(key, value); else style.removeProperty(key);
      }
    }, theme === "dark");
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 900 });
      await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
      const overflow = await page.locator(".message-row").evaluateAll(rows => rows.filter(row => row.scrollWidth > row.clientWidth).map(row => ({
        width: row.clientWidth, scroll: row.scrollWidth, rowDisplay: getComputedStyle(row).display,
        flex: [...row.children].map(el => ({class: el.className, flex: getComputedStyle(el).flex, min: getComputedStyle(el).minWidth, max: getComputedStyle(el).maxWidth})),
        children: [...row.querySelectorAll('*')].filter(el => el.getBoundingClientRect().right > row.getBoundingClientRect().right + 1).map(el => ({class: el.className, width: el.clientWidth})),
      })));
      assert.deepEqual(overflow, [], JSON.stringify({ theme, width, overflow }));
      await page.screenshot({ path: path.join(output, `${theme}-${width}.png`), fullPage: true });
    }
  }
  assert.deepEqual(errors, []);
  assert.deepEqual(apiRequests, []);
  checks.push("Desktop/mobile light + simulated dark host, reduced motion, no overflow/browser errors/API calls");
  writeFileSync(path.join(output, "visual-checks.json"), JSON.stringify({ checks, geometry, errors, apiRequests }, null, 2));
  console.log(checks.join("\n"));
} finally {
  if (browser) await browser.close();
  await server.close();
}
