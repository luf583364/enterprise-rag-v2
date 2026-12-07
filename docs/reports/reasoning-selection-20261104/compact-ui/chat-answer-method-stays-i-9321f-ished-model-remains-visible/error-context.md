# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: chat.spec.ts >> answer method stays independent and a single published model remains visible
- Location: e2e\chat.spec.ts:1326:1

# Error details

```
Error: expect(locator).toBeEnabled() failed

Locator: getByTitle('新建业务对话')
Expected: enabled
Timeout: 5000ms
Error: element(s) not found

Call log:
  - Expect "toBeEnabled" with timeout 5000ms
  - waiting for getByTitle('新建业务对话')

```

```yaml
- complementary:
  - button "DHE 品牌标识":
    - img "DHE 品牌标识"
  - button "展开侧边栏":
    - img
  - navigation "一级导航":
    - region "工作区":
      - link "工作台":
        - /url: /
      - link "智能对话":
        - /url: /dialogue
    - region "知识与数据":
      - link "企业知识库":
        - /url: /knowledge
      - link "销售数据库":
        - /url: /sales-bi
      - link "物流数据库":
        - /url: /logistics-bi
    - region "报告中心":
      - link "报告导出":
        - /url: /admin/exports
      - link "报告通知":
        - /url: /admin/report-notifications
    - region "管理控制台":
      - button "运行与质量"
      - button "平台配置"
  - link "个人中心：测试用户":
    - /url: /admin/profile
- main:
  - button "选择配色，当前：原始配色": 配色
  - button "报告通知":
    - img
  - region "会话列表":
    - button "展开对话历史":
      - img
    - button "新建对话"
  - separator "调整对话历史栏宽度"
  - main:
    - heading "今天有什么需要一起完成？" [level=1]
    - paragraph: 从一个问题开始，让知识与数据为工作提供帮助。
    - text: 按 Enter 发送，Shift + Enter 换行；输入 / 查看可用技能。
    - combobox "输入对话问题"
    - button "Choose File"
    - button "上传图片或文件":
      - img
      - text: 上传
    - group:
      - img
      - text: 云端问答
    - button "回答模型":
      - text: glm-5.1
      - img
    - button "发送消息" [disabled]
    - paragraph: 将发送至 智谱 GLM
    - status
    - group "提问起点":
      - button "查企业知识":
        - strong: 查企业知识
        - text: 制度、流程与企业资料
      - button "阅读文件":
        - strong: 阅读文件
        - text: 内容梳理与重点提取
      - button "分析业务":
        - strong: 分析业务
        - text: 业务提问与变化分析
    - paragraph: 选择一个起点，补充你的问题；也可以直接输入。
```

# Test source

```ts
  1233 |   ]);
  1234 |   let submitted: Record<string, unknown> | undefined;
  1235 |   await page.route("**/api/sessions/*/memory-capability", route => route.fulfill({ json: {
  1236 |     session_id: "session-e2e", enabled: true, mode: "primary", session_revision: 0, turn_state: "ready",
  1237 |     client_history_required: false, client_message_writes_allowed: false, expected_revision_required: true,
  1238 |   } }));
  1239 |   await page.route("**/api/chat", async route => {
  1240 |     submitted = route.request().postDataJSON();
  1241 |     await route.fulfill({ status: 503, json: { detail: "Synthetic transport capture" } });
  1242 |   });
  1243 |   await page.goto("/dialogue");
  1244 |   await expect.poll(() => writes.length).toBe(1);
  1245 |   await page.getByRole("button", { name: "回答模型", exact: true }).click();
  1246 |   const selector = page.getByRole("menuitem", { name: /推理等级/ });
  1247 |   await expect(selector).toContainText("轻量 Low");
  1248 |   await selector.click();
  1249 |   await page.getByRole("menuitemradio", { name: "深度 Max", exact: true }).click();
  1250 |   await expect(selector).toContainText("深度 Max");
  1251 |   await page.screenshot({ path: testInfo.outputPath("reasoning-picker.png") });
  1252 |   await page.keyboard.press("Escape");
  1253 |   await page.getByLabel("输入对话问题", { exact: true }).fill("Synthetic reasoning selection");
  1254 |   await page.getByRole("button", { name: "发送消息", exact: true }).click();
  1255 |   await expect.poll(() => submitted?.reasoning_effort).toBe("max");
  1256 | });
  1257 | 
  1258 | for (const width of [1440, 390]) {
  1259 |   test(`compact model and reasoning menu stays within the viewport at ${width}px`, async ({ page }, testInfo) => {
  1260 |     await page.setViewportSize({ width, height: 900 });
  1261 |     await mockAuthenticatedUser(page);
  1262 |     const writes = await mockGovernedAnswerModelBinding(page, [
  1263 |       { model_entry_id: 'deepseek', model_id: 'deepseek-flash', display_name: 'DeepSeek V4.1 Flash · 1017', provider_key: 'deepseek', provider_display_name: 'DeepSeek', is_default: true, reasoning_levels: ['none', 'low', 'high', 'max'], reasoning_effort: 'high' },
  1264 |       ...['5.1', '5.3', '5.2', '5'].map(version => ({ model_entry_id: `glm-${version}`, model_id: `glm-${version}`, display_name: `GLM-${version}`, provider_key: 'glm', provider_display_name: '智谱 AI', is_default: false, reasoning_levels: [] })),
  1265 |     ]);
  1266 |     await page.goto('/dialogue');
  1267 |     await expect.poll(() => writes.length).toBe(1);
  1268 |     const picker = page.getByRole('button', { name: '回答模型', exact: true });
  1269 |     await picker.click();
  1270 |     const menu = page.locator('.answer-model-menu');
  1271 |     await expect(page.getByRole('menuitem')).toHaveCount(2);
  1272 |     await expect(page.getByRole('menuitemradio')).toHaveCount(0);
  1273 |     const bounds = await menu.boundingBox();
  1274 |     expect(bounds!.height).toBeLessThan(160);
  1275 |     expect(bounds!.x).toBeGreaterThanOrEqual(0);
  1276 |     expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(width);
  1277 |     expect(bounds!.y).toBeGreaterThanOrEqual(0);
  1278 |     await page.screenshot({ path: testInfo.outputPath('compact-summary.png') });
  1279 |     await page.getByRole('menuitem', { name: /推理等级/ }).click();
  1280 |     await expect(page.getByRole('menuitemradio', { name: /默认/ })).toHaveAttribute('aria-checked', 'true');
  1281 |     await page.screenshot({ path: testInfo.outputPath('compact-reasoning.png') });
  1282 |     await page.getByRole('menuitemradio', { name: '深度 Max', exact: true }).click();
  1283 |     await expect(picker).toContainText('Max');
  1284 |     await expect(page.getByRole('menuitem', { name: /推理等级/ })).toBeFocused();
  1285 |     await page.getByRole('menuitem', { name: /推理等级/ }).click();
  1286 |     await page.getByRole('menuitemradio', { name: /默认/ }).click();
  1287 |     await expect(picker).toContainText('High');
  1288 |     await page.getByRole('menuitem', { name: /模型 DeepSeek/ }).click();
  1289 |     await expect(page.getByRole('textbox', { name: '搜索模型' })).toBeFocused();
  1290 |     await page.screenshot({ path: testInfo.outputPath('compact-models.png') });
  1291 |     await page.keyboard.press('Escape');
  1292 |     await expect(page.getByRole('menuitem', { name: /模型 DeepSeek/ })).toBeFocused();
  1293 |     await page.keyboard.press('Escape');
  1294 |     await expect(picker).toBeFocused();
  1295 |     await expect(menu).toHaveCount(0);
  1296 |     await picker.click();
  1297 |     await page.getByLabel('输入对话问题', { exact: true }).click();
  1298 |     await expect(menu).toHaveCount(0);
  1299 |     expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  1300 |   });
  1301 | }
  1302 | 
  1303 | test("shared dropdown renders governed answer models and supports keyboard selection", async ({ page }) => {
  1304 |   await mockAuthenticatedUser(page);
  1305 |   const writes = await mockGovernedAnswerModelBinding(page, [
  1306 |     { model_entry_id: "model-a", display_name: "Model A", model_id: "a", is_default: true },
  1307 |     { model_entry_id: "model-b", display_name: "Model B", model_id: "b", is_default: false },
  1308 |   ]);
  1309 |   await page.goto("/dialogue");
  1310 |   await expect.poll(() => writes.length).toBe(1);
  1311 |   const modelPicker = page.getByRole("button", { name: "回答模型", exact: true });
  1312 |   await expect(modelPicker).toHaveText(/Model A/);
  1313 |   await modelPicker.click();
  1314 |   await page.getByRole('menuitem', { name: /模型 Model A/ }).click();
  1315 |   const selectedOption = page.getByRole("menuitemradio", { name: /Model A/ });
  1316 |   await expect(selectedOption).toHaveAttribute("aria-checked", "true");
  1317 |   await expect(selectedOption.locator("svg").first()).toBeVisible();
  1318 |   await page.keyboard.press("ArrowDown");
  1319 |   await page.keyboard.press("Enter");
  1320 |   await expect.poll(() => writes.length).toBe(2);
  1321 |   expect(writes[1].network_preference.answer_model_entry_id).toBe("model-b");
  1322 |   await expect(modelPicker).toHaveText(/Model B/);
  1323 |   await expect(page.getByRole("menu", { name: "选择回答模型" })).toHaveCount(0);
  1324 | });
  1325 | 
  1326 | test("answer method stays independent and a single published model remains visible", async ({ page }, testInfo) => {
  1327 |   await mockAuthenticatedUser(page);
  1328 |   const writes = await mockGovernedAnswerModelBinding(page, [
  1329 |     { model_entry_id: "model-a", display_name: "glm-5.1", model_id: "glm-5.1", is_default: true },
  1330 |   ]);
  1331 |   await page.goto("/dialogue");
  1332 |   await expect.poll(() => writes.length).toBe(1);
> 1333 |   await expect(page.getByTitle("新建业务对话")).toBeEnabled();
       |                                           ^ Error: expect(locator).toBeEnabled() failed
  1334 |   const composer = page.locator(".dialogue-composer");
  1335 |   const methodPicker = composer.locator(".answer-method-picker > summary");
  1336 |   await expect(composer.getByRole("button", { name: "截图", exact: true })).toHaveCount(0);
  1337 |   await expect(composer.locator(".attachment-actions")).toHaveCount(0);
  1338 |   await expect(composer.getByRole("button", { name: "回答模型", exact: true })).toHaveText(/glm-5.1/);
  1339 |   const uploadButton = composer.getByRole("button", { name: "上传图片或文件" });
  1340 |   await expect(composer.getByLabel("输入对话问题", { exact: true })).toBeEnabled();
  1341 |   await expect(uploadButton).toBeVisible();
  1342 |   await expect(uploadButton).toBeEnabled();
  1343 |   await expect(methodPicker).toContainText("云端问答");
  1344 |   await expect(composer.getByRole("button", { name: "发送消息" })).toBeVisible();
  1345 |   await expect(composer.getByText("将发送至 智谱 GLM", { exact: true })).toBeVisible();
  1346 |   await methodPicker.click();
  1347 |   const menu = composer.getByLabel("选择回答方式");
  1348 |   await expect(menu.getByRole("button")).toHaveCount(3);
  1349 |   await expect(menu.getByText("内网问答", { exact: true })).toBeVisible();
  1350 |   await expect(menu.getByRole("button", { name: /内网问答/ })).toBeDisabled();
  1351 |   await expect(menu.getByText("云端问答", { exact: true })).toBeVisible();
  1352 |   await expect(menu.getByRole("button", { name: /云端问答/ })).toBeEnabled();
  1353 |   await expect(menu.getByText("联网搜索", { exact: true })).toBeVisible();
  1354 |   await expect(menu.getByRole("button", { name: /联网搜索/ })).toBeDisabled();
  1355 |   await expect(menu.getByText("模型由管理员配置，按任务自动选择。", { exact: true })).toBeVisible();
  1356 |   await page.screenshot({
  1357 |     path: testInfo.outputPath('answer-method.png'),
  1358 |     animations: "disabled",
  1359 |   });
  1360 | });
  1361 | 
  1362 | test("model menu searches and returns focus without exposing administration", async ({ page }, testInfo) => {
  1363 |   await mockAuthenticatedUser(page);
  1364 |   const writes = await mockGovernedAnswerModelBinding(page, Array.from({ length: 6 }, (_, index) => ({
  1365 |     model_entry_id: `model-${index}`, model_id: `test-${index}`, display_name: `测试模型 ${index}`,
  1366 |     is_default: index === 0, provider_key: 'glm', provider_display_name: '测试模型服务',
  1367 |     logo_asset_id: index === 0 ? 'a'.repeat(32) : null,
  1368 |   })));
  1369 |   await page.setViewportSize({ width: 1440, height: 1000 });
  1370 |   await page.route('**/api/sessions/session-e2e/messages', route => route.fulfill({ json: [
  1371 |     { message_id: 'question-preview', session_id: 'session-e2e', role: 'user', content: '请说明模型服务接入后的使用方式。', citations: [], request_id: null, ordinal: 1, session_revision: 1, idempotent_replay: false, delivery_status: 'complete', error_code: null, created_at: '2026-10-16T00:00:00Z' },
  1372 |     { message_id: 'answer-preview', session_id: 'session-e2e', role: 'assistant', content: '选择回答方式后，可以在输入框右下角查看当前模型。切换模型会从下一次发送开始生效。\n\n模型连接、测试和发布由管理员管理，当前对话仍遵守既有的资料授权范围。', citations: [], request_id: null, ordinal: 2, session_revision: 2, idempotent_replay: false, delivery_status: 'complete', error_code: null, created_at: '2026-10-16T00:00:01Z' },
  1373 |   ] }));
  1374 |   await page.goto('/dialogue');
  1375 |   await expect.poll(() => writes.length).toBe(1);
  1376 |   const picker = page.getByRole('button', { name: '回答模型', exact: true });
  1377 |   await expect(picker.locator('img')).toHaveCount(0); // Missing uploaded image uses the neutral fallback.
  1378 |   await picker.click();
  1379 |   await page.getByRole('menuitem', { name: /模型 测试模型 0/ }).click();
  1380 |   await expect(page.getByRole('textbox', { name: '搜索模型' })).toBeFocused();
  1381 |   await page.getByRole('textbox', { name: '搜索模型' }).fill('不存在的型号');
  1382 |   await expect(page.getByText('没有匹配的模型', { exact: true })).toBeVisible();
  1383 |   await page.getByRole('textbox', { name: '搜索模型' }).fill('测试模型 4');
  1384 |   await expect(page.getByRole('menuitemradio')).toHaveCount(1);
  1385 |   await page.keyboard.press('ArrowDown');
  1386 |   await page.keyboard.press('Enter');
  1387 |   await expect.poll(() => writes.length).toBe(2);
  1388 |   expect(writes[1].network_preference.answer_model_entry_id).toBe('model-4');
  1389 |   await expect(picker).toBeFocused();
  1390 |   await picker.click();
  1391 |   await expect(page.getByRole('link', { name: '管理模型' })).toHaveCount(0);
  1392 |   await page.screenshot({ path: testInfo.outputPath('dialogue-model-menu.png') });
  1393 |   await page.keyboard.press('Escape');
  1394 |   await expect(picker).toBeFocused();
  1395 | });
  1396 | 
  1397 | test("model menu Tab navigation reaches the authorized settings link", async ({ page }) => {
  1398 |   await mockAuthenticatedUser(page);
  1399 |   await page.route('**/api/auth/me/access-context', route => route.fulfill({ json: {
  1400 |     user_id: 'user-e2e', status: 'ACTIVE', roles: ['super_admin'],
  1401 |     capabilities: ['knowledge.query.execute', 'knowledge.kb.read', 'model_access.read'], authorization_revision: 1,
  1402 |   } }));
  1403 |   await mockGovernedAnswerModelBinding(page, [{ model_entry_id: 'only', model_id: 'only', display_name: '唯一模型', is_default: true }]);
  1404 |   await page.goto('/dialogue');
  1405 |   const picker = page.getByRole('button', { name: '回答模型', exact: true });
  1406 |   await expect(picker).toBeEnabled();
  1407 |   await picker.click();
  1408 |   await expect(page.getByRole('menuitem', { name: /模型 唯一模型/ })).toBeFocused();
  1409 |   await page.keyboard.press('Tab');
  1410 |   await expect(page.getByRole('link', { name: '管理模型' })).toBeFocused();
  1411 |   await page.keyboard.press('Escape');
  1412 |   await expect(picker).toBeFocused();
  1413 | });
  1414 | 
  1415 | test("workspace identity actions stay in the shared shell across home and console", async ({ page }) => {
  1416 |   await mockAuthenticatedUser(page);
  1417 |   await page.route("**/api/admin/overview", async (route) => {
  1418 |     await route.fulfill({
  1419 |       json: {
  1420 |         metrics: [],
  1421 |         trend: [],
  1422 |         routeShare: [],
  1423 |         anomalies: [],
  1424 |         pendingBadCases: [],
  1425 |         kbHealth: [],
  1426 |       },
  1427 |     });
  1428 |   });
  1429 | 
  1430 |   await page.goto("/");
  1431 | 
  1432 |   const topbar = page.locator(".app-topbar");
  1433 |   const sidebar = page.locator(".app-shell > .sidebar");
```