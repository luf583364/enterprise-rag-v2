# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: chat.spec.ts >> simplified welcome keeps recipients and history accessible at 1440px
- Location: e2e\chat.spec.ts:1229:3

# Error details

```
Error: expect(locator).toHaveAttribute(expected) failed

Locator:  getByRole('button', { name: '历史记录', exact: true })
Expected: "false"
Received: "true"
Timeout:  5000ms

Call log:
  - Expect "toHaveAttribute" with timeout 5000ms
  - waiting for getByRole('button', { name: '历史记录', exact: true })
    14 × locator resolved to <button type="button" data-v-a5e3cee9="" aria-expanded="true" class="dialogue-header-button" aria-controls="dialogue-history">…</button>
       - unexpected value "true"

```

```yaml
- button "历史记录" [expanded]:
  - img
  - text: 历史记录
```

# Test source

```ts
  1152 |       return;
  1153 |     }
  1154 |     if (path === "/api/business/analytics/capabilities") {
  1155 |       analyticsCapabilityRequests += 1;
  1156 |       await route.fulfill({ status: 403, json: { detail: "CAPABILITY_DENIED" } });
  1157 |       return;
  1158 |     }
  1159 |     if (path === "/api/auth/me/preferences") {
  1160 |       await route.fulfill({
  1161 |         json: { default_kb_id: null, page_size: 20, streaming_output: true, updated_at: null },
  1162 |       });
  1163 |       return;
  1164 |     }
  1165 |     await route.fulfill({ json: [] });
  1166 |   });
  1167 | 
  1168 |   await page.goto("/dialogue");
  1169 | 
  1170 |   await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  1171 |   await expect(page.getByRole("heading", { name: "开始新的对话", exact: true })).toBeVisible();
  1172 |   await expect(page.locator(".empty-card .subtitle")).toBeVisible();
  1173 |   await expect(page.getByLabel("输入对话问题")).toHaveAttribute(
  1174 |     "placeholder",
  1175 |     "输入问题，或上传文件…",
  1176 |   );
  1177 |   await expect(page.getByText(/销售|订单|经营数据/)).toHaveCount(0);
  1178 |   expect(analyticsCapabilityRequests).toBe(0);
  1179 | });
  1180 | 
  1181 | async function mockGovernedAnswerModelBinding(
  1182 |   page: Page,
  1183 |   models: AnswerModelOptionV1[],
  1184 | ): Promise<{ expected_binding_revision: number; network_preference: { answer_model_entry_id?: string } }[]> {
  1185 |   const writes: { expected_binding_revision: number; network_preference: { answer_model_entry_id?: string } }[] = [];
  1186 |   await page.route("**/api/model-access/v1/availability**", async (route) => {
  1187 |     await route.fulfill({ json: {
  1188 |       contract_version: "model-access.v1", availability_revision: "availability-e2e",
  1189 |       default_answer_method: "cloud",
  1190 |       methods: [
  1191 |         { answer_method: "intranet", available: false, reason_code: "purpose_model_unavailable", recipients: [], model_summary: [] },
  1192 |         { answer_method: "cloud", available: true, reason_code: null,
  1193 |           recipients: [{ destination_id: "glm", destination_revision: 1, display_name: "智谱 GLM",
  1194 |             service_host: "open.bigmodel.cn", purposes: ["answer"] }],
  1195 |           model_summary: [{ purpose_id: "answer", display_name: "glm-5.1" }], answer_model_options: models },
  1196 |         { answer_method: "web_search", available: false, reason_code: "web_search_unavailable", recipients: [], model_summary: [] },
  1197 |       ],
  1198 |     } });
  1199 |   });
  1200 |   await page.route("**/api/sessions/session-e2e/network-binding", async (route) => {
  1201 |     expect(route.request().method()).toBe("PUT");
  1202 |     const body = route.request().postDataJSON();
  1203 |     expect(body.network_preference).toMatchObject({
  1204 |       contract_version: "network-policy.v1", answer_method: "cloud",
  1205 |       expected_availability_revision: "availability-e2e",
  1206 |     });
  1207 |     expect(models.some((model) => model.model_entry_id === body.network_preference.answer_model_entry_id)).toBe(true);
  1208 |     expect(body.expected_binding_revision).toBe(writes.length);
  1209 |     writes.push(body);
  1210 |     await route.fulfill({ json: {
  1211 |       session_id: "session-e2e", session_type: "dialogue", title: "测试会话", message_revision: 0,
  1212 |       created_at: "2026-09-11T08:00:00Z", updated_at: "2026-09-11T08:01:00Z",
  1213 |       network_binding: {
  1214 |         session_id: "session-e2e", actor_id: "user-e2e", workspace_id: "workspace-default",
  1215 |         data_profile_version: "profile-e2e", answer_method: "cloud", revision: writes.length,
  1216 |         answer_model_entry_id: body.network_preference.answer_model_entry_id,
  1217 |         recipient_set_hash: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  1218 |         created_at: "2026-09-11T08:01:00Z",
  1219 |       },
  1220 |     } });
  1221 |   });
  1222 |   await page.route("**/api/business/analytics/capabilities", async (route) => {
  1223 |     await route.fulfill({ json: { recommended_questions: [] } });
  1224 |   });
  1225 |   return writes;
  1226 | }
  1227 | 
  1228 | for (const width of [1440, 768, 390]) {
  1229 |   test(`simplified welcome keeps recipients and history accessible at ${width}px`, async ({ page }, testInfo) => {
  1230 |     await mockAuthenticatedUser(page);
  1231 |     await page.addInitScript(() => localStorage.setItem('app_color_theme', 'butter'));
  1232 |     await mockGovernedAnswerModelBinding(page, [{ model_entry_id: 'deepseek', model_id: 'deepseek-flash', display_name: 'DeepSeek Flash', provider_key: 'deepseek', is_default: true, reasoning_levels: ['none', 'low', 'high', 'max'] }]);
  1233 |     await page.setViewportSize({ width, height: 900 });
  1234 |     await page.goto('/dialogue');
  1235 |     await expect(page.getByRole('heading', { name: '今天有什么需要一起完成？' })).toBeVisible();
  1236 |     await expect(page.getByRole('group', { name: '提问起点' })).toHaveCount(0);
  1237 |     await expect(page.locator('.attachment-policy-notice')).toHaveCount(0);
  1238 |     await expect(page.getByRole('region', { name: '会话列表', exact: true })).toHaveCount(0);
  1239 |     await expect(page.getByLabel('回答方式', { exact: true })).toContainText('云端 · 1 个服务');
  1240 |     await page.screenshot({ path: testInfo.outputPath('welcome.png') });
  1241 |     await page.getByLabel('回答方式', { exact: true }).click();
  1242 |     await expect(page.getByText('将发送至 智谱 GLM', { exact: true })).toBeVisible();
  1243 |     await expect(page.getByText('智谱 GLM · open.bigmodel.cn', { exact: true })).toBeVisible();
  1244 |     await page.screenshot({ path: testInfo.outputPath('recipients.png') });
  1245 |     await page.getByLabel('回答方式', { exact: true }).press('Escape');
  1246 |     const history = page.getByRole('button', { name: '历史记录', exact: true });
  1247 |     await history.click();
  1248 |     await expect(page.getByRole('region', { name: '会话列表', exact: true })).toBeVisible();
  1249 |     await page.screenshot({ path: testInfo.outputPath('history.png') });
  1250 |     await page.keyboard.press('Escape');
  1251 |     await expect(history).toBeFocused();
> 1252 |     await expect(history).toHaveAttribute('aria-expanded', 'false');
       |                           ^ Error: expect(locator).toHaveAttribute(expected) failed
  1253 |     await page.getByLabel('输入对话问题', { exact: true }).fill('保留的草稿');
  1254 |     await history.click();
  1255 |     await history.click();
  1256 |     await expect(page.getByLabel('输入对话问题', { exact: true })).toHaveValue('保留的草稿');
  1257 |     expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  1258 |   });
  1259 | }
  1260 | 
  1261 | test("reasoning selection is sent with the next chat request", async ({ page }, testInfo) => {
  1262 |   await mockAuthenticatedUser(page);
  1263 |   const writes = await mockGovernedAnswerModelBinding(page, [
  1264 |     { model_entry_id: "model-a", display_name: "DeepSeek", model_id: "deepseek-flash", is_default: true,
  1265 |       reasoning_levels: ["none", "low", "high", "max"], reasoning_effort: "low" },
  1266 |   ]);
  1267 |   let submitted: Record<string, unknown> | undefined;
  1268 |   await page.route("**/api/sessions/*/memory-capability", route => route.fulfill({ json: {
  1269 |     session_id: "session-e2e", enabled: true, mode: "primary", session_revision: 0, turn_state: "ready",
  1270 |     client_history_required: false, client_message_writes_allowed: false, expected_revision_required: true,
  1271 |   } }));
  1272 |   await page.route("**/api/chat", async route => {
  1273 |     submitted = route.request().postDataJSON();
  1274 |     await route.fulfill({ status: 503, json: { detail: "Synthetic transport capture" } });
  1275 |   });
  1276 |   await page.goto("/dialogue");
  1277 |   await expect.poll(() => writes.length).toBe(1);
  1278 |   await page.getByRole("button", { name: "回答模型", exact: true }).click();
  1279 |   const selector = page.getByRole("menuitem", { name: /推理等级/ });
  1280 |   await expect(selector).toContainText("轻量 Low");
  1281 |   await selector.click();
  1282 |   await page.getByRole("menuitemradio", { name: "深度 Max", exact: true }).click();
  1283 |   await expect(selector).toContainText("深度 Max");
  1284 |   await page.screenshot({ path: testInfo.outputPath("reasoning-picker.png") });
  1285 |   await page.keyboard.press("Escape");
  1286 |   await page.getByLabel("输入对话问题", { exact: true }).fill("Synthetic reasoning selection");
  1287 |   await page.getByRole("button", { name: "发送消息", exact: true }).click();
  1288 |   await expect.poll(() => submitted?.reasoning_effort).toBe("max");
  1289 | });
  1290 | 
  1291 | for (const width of [1440, 390]) {
  1292 |   test(`compact model and reasoning menu stays within the viewport at ${width}px`, async ({ page }, testInfo) => {
  1293 |     await page.setViewportSize({ width, height: 900 });
  1294 |     await mockAuthenticatedUser(page);
  1295 |     const writes = await mockGovernedAnswerModelBinding(page, [
  1296 |       { model_entry_id: 'deepseek', model_id: 'deepseek-flash', display_name: 'DeepSeek V4.1 Flash · 1017', provider_key: 'deepseek', provider_display_name: 'DeepSeek', is_default: true, reasoning_levels: ['none', 'low', 'high', 'max'], reasoning_effort: 'high' },
  1297 |       ...['5.1', '5.3', '5.2', '5'].map(version => ({ model_entry_id: `glm-${version}`, model_id: `glm-${version}`, display_name: `GLM-${version}`, provider_key: 'glm', provider_display_name: '智谱 AI', is_default: false, reasoning_levels: [] })),
  1298 |     ]);
  1299 |     await page.goto('/dialogue');
  1300 |     await expect.poll(() => writes.length).toBe(1);
  1301 |     const picker = page.getByRole('button', { name: '回答模型', exact: true });
  1302 |     await picker.click();
  1303 |     const menu = page.locator('.answer-model-menu');
  1304 |     await expect(page.getByRole('menuitem')).toHaveCount(2);
  1305 |     await expect(page.getByRole('menuitemradio')).toHaveCount(0);
  1306 |     const bounds = await menu.boundingBox();
  1307 |     expect(bounds!.height).toBeLessThan(160);
  1308 |     expect(bounds!.x).toBeGreaterThanOrEqual(0);
  1309 |     expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(width);
  1310 |     expect(bounds!.y).toBeGreaterThanOrEqual(0);
  1311 |     await page.screenshot({ path: testInfo.outputPath('compact-summary.png') });
  1312 |     await page.getByRole('menuitem', { name: /推理等级/ }).click();
  1313 |     await expect(page.getByRole('menuitemradio', { name: /默认/ })).toHaveAttribute('aria-checked', 'true');
  1314 |     await page.screenshot({ path: testInfo.outputPath('compact-reasoning.png') });
  1315 |     await page.getByRole('menuitemradio', { name: '深度 Max', exact: true }).click();
  1316 |     await expect(picker).toContainText('Max');
  1317 |     await expect(page.getByRole('menuitem', { name: /推理等级/ })).toBeFocused();
  1318 |     await page.getByRole('menuitem', { name: /推理等级/ }).click();
  1319 |     await page.getByRole('menuitemradio', { name: /默认/ }).click();
  1320 |     await expect(picker).toContainText('High');
  1321 |     await page.getByRole('menuitem', { name: /模型 DeepSeek/ }).click();
  1322 |     await expect(page.getByRole('textbox', { name: '搜索模型' })).toBeFocused();
  1323 |     await page.screenshot({ path: testInfo.outputPath('compact-models.png') });
  1324 |     await page.keyboard.press('Escape');
  1325 |     await expect(page.getByRole('menuitem', { name: /模型 DeepSeek/ })).toBeFocused();
  1326 |     await page.keyboard.press('Escape');
  1327 |     await expect(picker).toBeFocused();
  1328 |     await expect(menu).toHaveCount(0);
  1329 |     await picker.click();
  1330 |     await page.locator('.app-topbar').click({ position: { x: 5, y: 5 } });
  1331 |     await expect(menu).toHaveCount(0);
  1332 |     expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  1333 |   });
  1334 | }
  1335 | 
  1336 | test("shared dropdown renders governed answer models and supports keyboard selection", async ({ page }) => {
  1337 |   await mockAuthenticatedUser(page);
  1338 |   const writes = await mockGovernedAnswerModelBinding(page, [
  1339 |     { model_entry_id: "model-a", display_name: "Model A", model_id: "a", is_default: true },
  1340 |     { model_entry_id: "model-b", display_name: "Model B", model_id: "b", is_default: false },
  1341 |   ]);
  1342 |   await page.goto("/dialogue");
  1343 |   await expect.poll(() => writes.length).toBe(1);
  1344 |   const modelPicker = page.getByRole("button", { name: "回答模型", exact: true });
  1345 |   await expect(modelPicker).toHaveText(/Model A/);
  1346 |   await modelPicker.click();
  1347 |   await expect(page.getByRole('menuitem', { name: /推理等级/ })).toHaveCount(0);
  1348 |   await page.getByRole('menuitem', { name: /模型 Model A/ }).click();
  1349 |   const selectedOption = page.getByRole("menuitemradio", { name: /Model A/ });
  1350 |   await expect(selectedOption).toHaveAttribute("aria-checked", "true");
  1351 |   await expect(selectedOption.locator("svg").first()).toBeVisible();
  1352 |   await page.keyboard.press("ArrowDown");
```