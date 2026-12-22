import { expect, test, type Page } from "@playwright/test";
import type { ModelAccessDraftV1, ModelAccessDraftWriteV1, ModelAccessReleaseV1, ModelAccessStateV1 } from "../../../packages/shared-types/src/modelAccess";

async function setup(page: Page, conflict = false, seed?: ModelAccessDraftV1, released = false) {
  const writes: ModelAccessDraftWriteV1[] = [], probes: Record<string, unknown>[] = [], operations: string[] = [];
  let published: ModelAccessReleaseV1 | undefined;
  let draft: ModelAccessDraftV1 = { draft_id: "draft-test", revision: 0, connections: [], models: [], purpose_bindings: [], validation_state: "draft", updated_at: "2026-09-14T00:00:00Z" };
  let state: ModelAccessStateV1 = { activation_revision: 0, disabled_connection_ids: [] };
  if (seed) draft = structuredClone(seed);
  if (released) {
    published = { ...structuredClone(draft), release_id: "release-1", created_at: draft.updated_at, created_by: "test-admin", source_draft_revision: draft.revision, change_reason: "合成基线配置" };
    state = { ...state, activation_revision: 1, active_release_id: published.release_id };
  }
  await page.addInitScript(() => { localStorage.setItem("enterprise-rag-v2:session-present", "1"); localStorage.setItem("dhe.color-theme", "apricot"); });
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    const request = route.request(), path = new URL(request.url()).pathname;
    if (path === "/api/auth/me") return route.fulfill({ json: { user_id: "model-e2e", username: "tester", display_name: "模型配置测试", status: "ACTIVE", must_change_password: false } });
    if (path === "/api/auth/me/access-context") return route.fulfill({ json: { user_id: "model-e2e", status: "ACTIVE", roles: [], capabilities: ["model_access.read", "model_access.manage", "model_access.publish", "network.external_model.use"], authorization_revision: 1 } });
    if (path === "/api/auth/me/preferences") return route.fulfill({ json: { page_size: 20, streaming_output: true } });
    if (!path.startsWith("/api/model-access/v1")) return route.fulfill({ json: [] });
    const endpoint = path.replace("/api/model-access/v1", "");
    if (endpoint === "/environment") return route.fulfill({ json: { schema_version: "environment-models.v1", enabled: false, runtime_mode: null, models: [] } });
    if (endpoint === "/availability") return route.fulfill({ json: {
      contract_version: "model-access.v1", availability_revision: "eligibility-test",
      methods: ["cloud", "intranet", "web_search"].map(answer_method => ({
        answer_method, available: Boolean(published && answer_method === "cloud"),
        reason_code: "purpose_model_unavailable", recipients: [], model_summary: [],
      })),
    } });
    if (endpoint === "/providers") return route.fulfill({ json: [{ provider_key: "test-provider", display_name: "测试兼容服务", adapter_ids: ["openai_compatible"], catalog_discovery: "unsupported" }] });
    if (endpoint === "/destinations") return route.fulfill({ json: [{ destination_id: "test-destination", destination_revision: 1, display_name: "合成测试接收方", network_mode: "connected", base_url: "https://model.invalid/v1" }] });
    if (endpoint === "/state") return route.fulfill({ json: state });
    if (endpoint === "/catalog") return route.fulfill({ json: { catalog_version: "test", entries: [], refresh_state: "unsupported" } });
    if (endpoint === "/draft" && request.method() === "PUT") {
      const payload = request.postDataJSON() as ModelAccessDraftWriteV1; writes.push(payload);
      operations.push("save");
      if (conflict) return route.fulfill({ status: 409, json: { detail: { code: "MODEL_DRAFT_CONFLICT", message: "版本冲突" } } });
      draft = { ...draft, revision: draft.revision + 1,
        connections: payload.connections.map((item, i) => ({ ...item.input, connection_id: item.connection_id ?? `connection-${i}`, revision: 1, credential_configured: item.credential.action !== "remove", credential_source: "encrypted", state: "draft", updated_at: "2026-09-14T00:00:00Z" })),
        models: payload.connections.flatMap((item, i) => item.models.map((model, j) => ({ ...model, model_entry_id: model.model_entry_id ?? `model-${i}-${j}`, connection_id: item.connection_id ?? `connection-${i}`, revision: 1, metadata_provenance: { ...model.metadata_provenance, confirmed_at: "2026-09-14T00:00:00Z" }, catalog_presence: "manual", validation_state: "draft" }))),
        purpose_bindings: payload.purpose_bindings.map(item => ({ ...item, model_revision: 1, required_capabilities: [] })),
      };
      return route.fulfill({ json: draft });
    }
    if (endpoint === "/draft") return route.fulfill({ json: draft });
    if (endpoint === "/draft/validate") {
      operations.push("validate");
      const issues = draft.purpose_bindings.flatMap((binding, index) => {
        if (binding.purpose_id !== "answer" && binding.purpose_id !== "query_understanding") return [];
        const model = draft.models.find(item => item.model_entry_id === binding.model_entry_id);
        const passed = probes.some(probe => probe.model_id === model?.model_id &&
          probe.connection_id === model?.connection_id && probe.purpose_id === binding.purpose_id);
        return passed ? [] : [{ code: "MODEL_TEST_REQUIRED", field_path: `purpose_bindings.${index}` }];
      });
      return route.fulfill({ json: { status: issues.length ? "validation_failed" : "ready", draft_revision: draft.revision, issues } });
    }
    if (endpoint === "/connection-tests") { probes.push(request.postDataJSON()); operations.push("test"); return route.fulfill({ json: { test_id: "test-1", status: "passed", checked_at: "2026-09-14T00:00:00Z", expires_at: "2026-09-14T00:15:00Z", connection_fingerprint: "test-fingerprint" } }); }
    if (endpoint === "/releases" && request.method() === "POST") {
      operations.push("publish");
      published = { release_id: "release-1", created_at: "2026-09-14T00:00:00Z", created_by: "test-admin", source_draft_revision: draft.revision, connections: draft.connections, models: draft.models, purpose_bindings: draft.purpose_bindings, change_reason: request.postDataJSON().change_reason };
      state = { ...state, activation_revision: 1, active_release_id: published.release_id };
      return route.fulfill({ json: { release: published, state } });
    }
    if (endpoint === "/releases") return route.fulfill({ json: { items: published ? [published] : [], next_cursor: null } });
    if (endpoint === "/releases/release-1") return route.fulfill({ json: published });
    return route.fulfill({ status: 404, json: { detail: "TEST_ROUTE_NOT_CONFIGURED" } });
  });
  await page.setViewportSize({ width: 1600, height: 1050 });
  await page.goto("/admin/model-config");
  await expect(page.getByRole("heading", { name: "模型配置", exact: true })).toBeVisible();
  return { writes, probes, operations };
}

async function select(page: Page, label: string, option: string) {
  await page.getByRole("combobox", { name: label, exact: true }).click();
  await page.getByRole("option", { name: option, exact: true }).click();
}

for (const failSave of [false, true]) {
  test(`default selection persists on reload and reports save failures (${failSave})`, async ({ page }, testInfo) => {
    const seed = existingConfiguration();
    seed.models.push({ ...seed.models[0], model_entry_id: "alternate-chat", model_id: "alternate-chat", display_name: "新默认模型" });
    const { writes, probes, operations } = await setup(page, failSave, seed, true);
    await select(page, "默认文字模型 云端问答", "新默认模型 · alternate-chat");
    if (failSave) {
      await expect(page.getByRole("alert")).toContainText("当前输入已保留");
      await expect(page.locator(".default-model-field")).toContainText("有未保存的修改");
      await expect(page.getByRole("combobox", { name: "默认文字模型 云端问答" })).toContainText("新默认模型");
    } else {
      await expect(page.getByText("默认对话模型已保存为草稿。", { exact: true })).toBeVisible();
      expect(operations).toEqual(["save"]);
      expect(writes[0].purpose_bindings.find(binding => binding.purpose_id === "analysis_planning")?.model_entry_id).toBe("saved-chat");
      await page.reload();
      await expect(page.getByRole("combobox", { name: "默认文字模型 云端问答" })).toContainText("新默认模型");
      await expect(page.locator(".default-model-field")).toContainText("草稿已保存，待发布生效。");
      expect(probes).toHaveLength(0);
      await page.getByRole("button", { name: "发布配置", exact: true }).click();
      await expect(page.getByText("新配置已发布。", { exact: true })).toBeVisible();
      await page.reload();
      await expect(page.getByRole("combobox", { name: "默认文字模型 云端问答" })).toContainText("新默认模型");
      await expect(page.locator(".default-model-field")).not.toContainText("待发布");
    }
    for (const width of [1600]) {
      await page.setViewportSize({ width, height: 1000 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      await page.screenshot({ path: testInfo.outputPath(`default-${width}.png`) });
    }
  });
}
async function fillConnection(page: Page) {
  await openProvider(page, "测试兼容服务");
  await page.getByLabel("API Key", { exact: true }).fill("synthetic-not-a-secret");
  await page.getByRole("button", { name: "下一步：选择模型", exact: true }).click();
  await fillSelectedModel(page, 1, "synthetic-model");
}

test("publishing a default synchronizes the current conversation name and provider icon", async ({ page }, testInfo) => {
  const seed = existingConfiguration();
  seed.connections[0].provider_key = "glm";
  seed.models.push({ ...seed.models[0], model_entry_id: "new-model", model_id: "deepseek-flash", display_name: "DeepSeek Flash", connection_id: "deepseek-connection" });
  seed.connections.push({ ...seed.connections[0], connection_id: "deepseek-connection", provider_key: "deepseek", display_name: "DeepSeek" });
  const { writes, operations } = await setup(page, false, seed, true);
  const binding = { session_id: "current-chat", actor_id: "model-e2e", workspace_id: "test", data_profile_version: "test", answer_method: "cloud", answer_model_entry_id: "saved-chat", recipient_set_hash: "a".repeat(64), revision: 1, created_at: seed.updated_at };
  const remote = { session_id: "current-chat", session_type: "dialogue", title: "当前对话", message_revision: 0, created_at: seed.updated_at, updated_at: seed.updated_at, network_binding: binding };
  await page.route("**/api/sessions**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/network-binding")) {
      const input = route.request().postDataJSON();
      binding.answer_model_entry_id = input.network_preference.answer_model_entry_id;
      binding.revision += 1;
      return route.fulfill({ json: remote });
    }
    return route.fulfill({ json: path.endsWith("/messages") ? [] : path === "/api/sessions" ? [remote] : {} });
  });
  await page.route("**/api/model-access/v1/availability**", route => route.fulfill({ json: {
    contract_version: "model-access.v1", availability_revision: "published", default_answer_method: "cloud", methods: ["cloud", "intranet", "web_search"].map(answer_method => ({
      answer_method, available: answer_method === "cloud", recipients: [], model_summary: [],
      answer_model_options: answer_method === "cloud" ? [
        { model_entry_id: "saved-chat", model_id: "glm-5.1", display_name: "GLM-5.1", provider_key: "glm", is_default: !operations.includes("publish") },
        { model_entry_id: "new-model", model_id: "deepseek-flash", display_name: "DeepSeek Flash", provider_key: "deepseek", is_default: operations.includes("publish") },
      ] : [],
    })),
  } }));
  await page.evaluate(async remote => {
    // Use the running application's stores; only transport is replaced by the synthetic API above.
    const { useSessionsStore } = await import(/* @vite-ignore */ "/src/stores/sessions.ts");
    const { useDialogueStore } = await import(/* @vite-ignore */ "/src/stores/dialogue.ts");
    const sessions = useSessionsStore(), dialogue = useDialogueStore();
    sessions.sessions.push({ id: remote.session_id, type: "dialogue", title: remote.title, createdAt: remote.created_at, networkBinding: remote.network_binding });
    sessions.selectSession(remote.session_id, false);
    dialogue.sessionId = remote.session_id;
  }, remote);
  await select(page, "默认文字模型 云端问答", "DeepSeek Flash · deepseek-flash");
  await expect(page.getByText("默认对话模型已保存为草稿。", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "发布配置", exact: true }).click();
  await expect(page.getByText(/当前会话已同步默认模型/)).toBeVisible();
  expect(writes).toHaveLength(1);
  expect(binding.answer_model_entry_id).toBe("new-model");
  await page.getByRole("link", { name: "智能对话", exact: true }).click();
  const picker = page.getByRole("button", { name: "回答模型", exact: true });
  await expect(picker).toContainText("DeepSeek Flash");
  await expect(picker.locator("img")).toHaveAttribute("src", /deepseek/);
  await page.screenshot({ path: testInfo.outputPath("current-default-icon.png") });
});
async function openProvider(page: Page, provider: string) {
  await page.getByRole("button", { name: "添加模型服务", exact: true }).click();
  await select(page, "供应商", provider);
  await select(page, "获准接收方", "合成测试接收方");
}

async function fillSelectedModel(page: Page, index: number, id: string) {
  await page.getByRole("button", { name: `编辑模型 ${index}`, exact: true }).click();
  await page.getByLabel("模型 ID", { exact: true }).fill(id);
  await page.getByRole("button", { name: "返回模型列表", exact: true }).first().click();
}
async function expectSelectedModel(page: Page, index: number, id: string) {
  await page.getByRole("button", { name: `编辑模型 ${index}`, exact: true }).click();
  await expect(page.getByLabel("模型 ID", { exact: true })).toHaveValue(id);
  await page.getByRole("button", { name: "返回模型列表", exact: true }).first().click();
}

test("long catalogue keeps labels and selection icons inside each row", async ({ page }, testInfo) => {
  await setup(page);
  await page.route("**/api/model-access/v1/providers", route => route.fulfill({ json: [{ provider_key: "glm", display_name: "智谱 AI", adapter_ids: ["glm"], catalog_discovery: "unsupported" }] }));
  const ids = ["glm-5.3", "glm-5.2", "glm-5.1", "glm-5", "glm-5-turbo", "glm-4.7", "glm-4.7-flashx", "glm-4.7-flash", "glm-4.6", "glm-4.5", "glm-4.5-air", "glm-4.5-airx", "glm-4.5-flash", "glm-4-long", "glm-4-flashx-250414", "glm-4-flash-250414"];
  await page.route("**/api/model-access/v1/catalog?**", route => route.fulfill({ json: { catalog_version: "synthetic-long", refresh_state: "never", entries: ids.map(model_id => ({ provider_key: "glm", model_id, display_name: model_id, source: "builtin", account_listed: false, needs_review: true })) } }));
  await page.reload();
  await openProvider(page, "智谱 AI");
  await page.getByLabel("API Key", { exact: true }).fill("synthetic-not-a-secret");
  await page.getByRole("button", { name: "下一步：选择模型", exact: true }).click();
  const list = page.locator(".catalog-list");
  await expect(list.getByRole("button")).toHaveCount(16);
  await list.getByRole("button", { name: /GLM-5.1/ }).click();
  await select(page, "本次默认对话模型", "GLM-5.1");
  await expectSelectedModel(page, 1, "glm-5.1");
  for (const width of [1280, 1600]) {
    await page.setViewportSize({ width, height: 1050 });
    const rows = await list.getByRole("button").evaluateAll(buttons => buttons.map(button => {
      const row = button.getBoundingClientRect();
      const icon = button.querySelector("svg")!.getBoundingClientRect();
      const label = button.querySelector("span")!.getBoundingClientRect();
      return { height: row.height, centered: Math.abs(icon.top + icon.height / 2 - row.top - row.height / 2), labelInside: label.top >= row.top && label.bottom <= row.bottom, iconInside: icon.left >= row.left && icon.right <= row.right };
    }));
    expect(rows.every(row => row.height >= 64 && row.centered <= 1 && row.labelInside && row.iconInside)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`catalogue-${width}.png`) });
  }
});

for (const outcome of ["passed", "test-failed", "validation-failed"] as const) {
  test(`one-click activation: ${outcome}`, async ({ page }, testInfo) => {
    const { writes, probes, operations } = await setup(page);
    await page.route("**/api/model-access/v1/providers", route => route.fulfill({ json: [{ provider_key: "glm", display_name: "智谱 AI", adapter_ids: ["glm"], catalog_discovery: "unsupported" }] }));
    await page.route("**/api/model-access/v1/catalog?**", route => route.fulfill({ json: { catalog_version: "synthetic", refresh_state: "never", entries: ["glm-5.1", "glm-4.7", "glm-4.7-flash"].map(model_id => ({ provider_key: "glm", model_id, display_name: model_id, source: "builtin", account_listed: false, needs_review: true, metadata: { context_tokens: 200000, max_output_tokens: 128000, structured_output: true } })) } }));
    if (outcome === "test-failed") await page.route("**/api/model-access/v1/connection-tests", route => route.fulfill({ json: { status: "failed", error_code: "MODEL_PROVIDER_TIMEOUT" } }));
    if (outcome === "validation-failed") await page.route("**/api/model-access/v1/draft/validate", route => route.fulfill({ json: { status: "validation_failed", draft_revision: 2, issues: [{ code: "MODEL_NOT_CONFIGURED", field_path: "purpose_bindings.connected.embedding" }] } }));
    await page.reload();
    await openProvider(page, "智谱 AI");
    await page.getByRole("button", { name: "修改连接名称与地址" }).click();
    await expect(page.getByLabel("连接名称", { exact: true })).toHaveValue("智谱 AI");
    await expect(page.getByLabel("连接图标", { exact: true })).toHaveCount(0);
    await expect(page.getByLabel("服务地址", { exact: true })).toHaveValue("https://model.invalid/v1");
    await page.getByLabel("API Key", { exact: true }).fill("synthetic-not-a-secret");
    await page.screenshot({ path: testInfo.outputPath("connection-desktop.png") });
    await page.getByRole("button", { name: "下一步：选择模型", exact: true }).click();
    const catalogue = page.getByRole("region", { name: "模型目录", exact: true });
    await catalogue.getByRole("button", { name: /glm-5.1/ }).click();
    await catalogue.getByRole("button", { name: /glm-4.7-flash/ }).click();
    await catalogue.getByRole("button", { name: /glm-4.7-flash/ }).click();
    await expect(catalogue.getByRole("button", { name: /glm-4.7-flash/ })).toHaveAttribute("aria-pressed", "false");
    await page.getByLabel("筛选模型", { exact: true }).fill("5.1");
    await expect(catalogue.getByRole("button", { name: /glm-4.7/ })).toHaveCount(0);
    await page.getByLabel("筛选模型", { exact: true }).fill("");
    await catalogue.getByRole("button", { name: /glm-4.7-flash/ }).click();
    await select(page, "本次默认对话模型", "GLM-5.1");
    await expect(page.getByLabel("模型 ID 1", { exact: true })).not.toBeVisible();
    await page.screenshot({ path: testInfo.outputPath("models-desktop.png") });
    await page.getByRole("button", { name: "保存并启用", exact: true }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    expect(writes).toHaveLength(2);
    if (outcome === "passed") {
      await expect(page.locator(".notice-success")).toHaveText("新配置已发布。");
      expect(operations).toEqual(["save", "save", "validate", "test", "test", "validate", "test", "publish"]);
      expect(probes.filter(probe => probe.model_id === "glm-5.1" && probe.purpose_id === "answer")).toHaveLength(1);
      for (const width of [1280, 1600, 1920]) {
        await page.setViewportSize({ width, height: 1050 });
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
        await page.screenshot({ path: testInfo.outputPath(`configured-${width}.png`) });
      }
      await page.getByRole("button", { name: "连接设置", exact: true }).click();
      await expect(page.getByLabel("API Key", { exact: true })).toHaveValue("********");
      await page.getByRole("button", { name: "关闭面板" }).click();
      await expect(page.getByRole("combobox", { name: "默认文字模型 云端问答" })).toContainText("GLM-5.1");
    } else {
      await expect(page.getByRole("alert")).toContainText(outcome === "test-failed" ? "保存版本核验失败" : "暂不能发布");
      await expect(page.getByRole("alert")).toHaveClass("error");
      await expect(page.locator(".notice-success")).toHaveCount(0);
      expect(operations).not.toContain("publish");
      await expect(page.getByText("有待启用的修改", { exact: true })).toBeVisible();
      if (outcome === "validation-failed") expect(probes).toHaveLength(0);
    }
  });
}

test("two-step drawer preserves edits, traps keyboard focus and keeps actions visible on mobile", async ({ page }, testInfo) => {
  const { writes, probes } = await setup(page);
  await page.setViewportSize({ width: 390, height: 844 });
  const opener = page.getByRole("button", { name: "添加模型服务", exact: true });
  await openProvider(page, "测试兼容服务");
  const dialog = page.getByRole("dialog", { name: "添加模型服务" });
  await expect(page.getByRole("button", { name: "仅保存并测试", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "下一步：选择模型", exact: true }).click();
  await expect(dialog.getByRole("alert")).toContainText("密钥");
  await page.getByLabel("API Key", { exact: true }).fill("synthetic-not-a-secret");
  await expect(dialog.getByRole("alert")).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath("connection-mobile.png") });
  await page.getByRole("button", { name: "下一步：选择模型", exact: true }).click();
  await fillSelectedModel(page, 1, "manual-model");
  await page.getByRole("button", { name: "上一步", exact: true }).click();
  await expect(page.getByLabel("API Key", { exact: true })).toHaveValue("synthetic-not-a-secret");
  await page.getByRole("button", { name: "下一步：选择模型", exact: true }).click();
  await expectSelectedModel(page, 1, "manual-model");
  const save = dialog.getByRole("button", { name: "保存并启用", exact: true });
  const bounds = await save.boundingBox();
  expect(bounds!.y + bounds!.height).toBeLessThanOrEqual(844);
  expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(390);
  await expect(page.locator(".model-page")).toHaveAttribute("inert");
  await save.focus(); await page.keyboard.press("Tab");
  await expect(dialog.getByRole("button", { name: "关闭面板" })).toBeFocused();
  await page.screenshot({ path: testInfo.outputPath("selection-mobile.png") });
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "放弃修改" }).click();
  await expect(opener).toBeFocused();
  await opener.click();
  await expect(page.getByLabel("API Key", { exact: true })).toHaveValue("");
  expect(writes).toHaveLength(0); expect(probes).toHaveLength(0);
});

test("failed catalogue discovery allows a manual model and preserves the publish boundary", async ({ page }, testInfo) => {
  const { writes, probes, operations } = await setup(page);
  await page.route("**/api/model-access/v1/providers", route => route.fulfill({ json: [{ provider_key: "openai", display_name: "OpenAI", adapter_ids: ["openai_compatible"], catalog_discovery: "authenticated" }] }));
  await page.route("**/api/model-access/v1/catalog/refresh", route => route.fulfill({ status: 503, json: { detail: { code: "MODEL_PROVIDER_TIMEOUT", message: "模型目录暂不可用" } } }));
  await page.reload();
  await openProvider(page, "OpenAI");
  await page.getByLabel("API Key", { exact: true }).fill("synthetic-not-a-secret");
  await page.getByRole("button", { name: "下一步：选择模型", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "添加模型服务" });
  await expect(dialog.getByRole("alert")).toBeVisible();
  await expect(dialog.getByRole("alert")).toBeFocused();
  await fillSelectedModel(page, 1, "manual-after-failure");
  await page.screenshot({ path: testInfo.outputPath("catalogue-failure.png") });
  await dialog.getByRole("button", { name: "仅保存并测试", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  expect(writes).toHaveLength(1); expect(probes).toHaveLength(1);
  expect(operations).toEqual(["save", "test"]);
});

test("account discovery in model selection adds multiple models without automatic paid probes", async ({ page }, testInfo) => {
  const { writes, probes } = await setup(page);
  await page.route("**/api/model-access/v1/providers", route => route.fulfill({ json: [{ provider_key: "openai", display_name: "OpenAI", adapter_ids: ["openai_compatible"], catalog_discovery: "authenticated" }] }));
  const discoveryRequests: unknown[] = [];
  await page.route("**/api/model-access/v1/catalog/refresh", route => {
    discoveryRequests.push(route.request().postDataJSON());
    return route.fulfill({ json: { catalog_version: "account-test", refresh_state: "fresh", entries: ["test-chat-a", "test-chat-b"].map(model_id => ({ provider_key: "openai", model_id, display_name: model_id, source: "discovered", account_listed: true, needs_review: false })) } });
  });
  await page.reload();
  await openProvider(page, "OpenAI");
  await page.getByLabel("API Key", { exact: true }).fill("synthetic-not-a-secret");
  await page.getByRole("button", { name: "下一步：选择模型", exact: true }).click();
  const catalogue = page.getByRole("region", { name: "模型目录", exact: true });
  await expect(catalogue.getByRole("button", { name: /test-chat-a/ })).toBeVisible();
  expect(discoveryRequests).toHaveLength(1);
  expect(writes).toHaveLength(0); expect(probes).toHaveLength(0);
  await catalogue.getByRole("button", { name: /test-chat-a/ }).click();
  await catalogue.getByRole("button", { name: /test-chat-b/ }).click();
  await expectSelectedModel(page, 1, "test-chat-a");
  await expectSelectedModel(page, 2, "test-chat-b");
  await page.screenshot({ path: testInfo.outputPath("model-discovery.png"), fullPage: true });
  await page.getByRole("button", { name: "仅保存并测试", exact: true }).click();
  await expect(page.locator(".notice-success")).toHaveText("保存版本连接测试通过，尚未发布。");
  expect(writes[0].connections[0].models.map(model => model.model_id)).toEqual(["test-chat-a", "test-chat-b"]);
  expect(probes.map(probe => probe.model_id)).toEqual(["test-chat-a", "test-chat-b"]);
});

for (const [savedName, shownName] of [
  ["团队主模型", "团队主模型"],
  ["DeepSeek V4.1 Flash · 1017", "DeepSeek V4.1 Flash · 1214"],
]) {
test(`same model ID refreshes the version and displays ${shownName}`, async ({ page }, testInfo) => {
  const seed = existingConfiguration();
  Object.assign(seed.connections[0], { provider_key: "deepseek", display_name: "DeepSeek" });
  Object.assign(seed.models[0], { model_id: "deepseek-flash", display_name: savedName,
    recorded_version: savedName === shownName ? "DeepSeek-V4.1-Flash-1017" : null });
  const { writes, probes, operations } = await setup(page, false, seed, true);
  await page.route("**/api/model-access/v1/providers", route => route.fulfill({ json: [
    { provider_key: "deepseek", display_name: "DeepSeek", adapter_ids: ["openai_compatible"], catalog_discovery: "authenticated" },
  ] }));
  const entry = { provider_key: "deepseek", model_id: "deepseek-flash", display_name: "DeepSeek-V4.1-Flash",
    source: "discovered", account_listed: true, needs_review: false, last_seen_at: "2026-12-15T02:00:00Z",
    model_version: "DeepSeek-V4.1-Flash-1214", version_source: "deepseek_official" };
  await page.route("**/api/model-access/v1/catalog/refresh", route => route.fulfill({ json: {
    catalog_version: "current", refresh_state: "fresh", entries: [entry],
  } }));
  await page.reload();
  await page.getByLabel("搜索模型服务").fill("1214");
  const row = page.getByRole("row").filter({ has: page.getByText(shownName, { exact: true }) });
  await expect(row.getByRole("cell").first()).toHaveText(shownName);
  await expect(row.locator("[aria-expanded]")).toHaveCount(0);
  await expect(row).not.toContainText("1017");
  if (savedName === shownName) {
    await expect(page.getByText(/检测到版本变化/)).toBeVisible();
  } else {
    await expect(page.getByRole("combobox", { name: "默认文字模型 云端问答" })).toContainText(shownName);
  }
  await page.screenshot({ path: testInfo.outputPath("version.png"), fullPage: true, animations: "disabled" });
  expect(writes).toHaveLength(0);
  expect(probes).toHaveLength(0);
  await row.getByRole("button", { name: "重新测试" }).click();
  await expect.poll(() => probes.length).toBe(1);
  expect(probes[0]).toMatchObject({ model_id: "deepseek-flash", purpose_id: "answer" });
  await page.getByRole("button", { name: "管理模型" }).click();
  await expect(page.locator(".selected-model strong").first()).toHaveText(shownName);
  await expect(page.locator(".catalog-list")).toContainText("官方版本 · DeepSeek-V4.1-Flash-1214");
  if (savedName === shownName) {
    await expect(page.locator(".selected-model").first()).toContainText("记录版本 · DeepSeek-V4.1-Flash-1017");
  }
  await page.getByRole("button", { name: "编辑模型 1", exact: true }).click();
  await expect(page.getByLabel("模型名称", { exact: true })).toHaveValue(shownName);
  await page.getByRole("button", { name: "返回模型列表", exact: true }).first().click();
  await expect(page.getByLabel("筛选模型")).toHaveValue("1214");
  await page.getByLabel("筛选模型").fill("v4.1 flash 1214");
  await expect(page.locator(".catalog-list button")).toHaveCount(1);
  await page.getByRole("button", { name: /更新版本记录为/ }).click();
  expect(writes).toHaveLength(0);
  await page.getByRole("button", { name: "保存修改", exact: true }).click();
  await expect.poll(() => writes.length).toBe(1);
  expect(writes[0].connections[0].models[0]).toMatchObject({
    model_id: "deepseek-flash", display_name: shownName, recorded_version: entry.model_version,
  });
  expect(operations).not.toContain("publish");
});
}

for (const [provider, adapter] of [["glm", "glm"], ["openai", "openai_compatible"]]) {
  test(`page entry discovers a new ${provider} model before opening management`, async ({ page }, testInfo) => {
    const seed = existingConfiguration();
    Object.assign(seed.connections[0], { provider_key: provider, adapter_id: adapter, display_name: provider });
    const { writes, probes } = await setup(page, false, seed, true);
    await page.route("**/api/model-access/v1/providers", route => route.fulfill({ json: [{ provider_key: provider, display_name: provider, adapter_ids: [adapter], catalog_discovery: "authenticated" }] }));
    const builtin = { provider_key: provider, model_id: "builtin-candidate", display_name: "builtin-candidate", source: "builtin", account_listed: false, needs_review: true };
    const latest = { provider_key: provider, model_id: "synthetic-future", display_name: "synthetic-future", source: "discovered", account_listed: true, needs_review: false, metadata: { context_tokens: 1000000, max_output_tokens: 128000 } };
    let refreshes = 0;
    await page.route("**/api/model-access/v1/catalog/refresh", route => {
      refreshes++;
      expect(route.request().postDataJSON()).toMatchObject({ connection_id: "saved-connection", connection_revision: 1 });
      return route.fulfill({ json: { catalog_version: String(refreshes), refresh_state: "fresh", entries: [latest, builtin] } });
    });
    await page.reload();
    await expect(page.getByText(/待添加模型/)).toHaveCount(0);
    await page.getByRole("button", { name: "管理模型", exact: true }).click();
    const catalogue = page.getByRole("region", { name: "模型目录", exact: true });
    await expect(catalogue.getByRole("button", { name: /builtin-candidate/ })).toBeVisible();
    expect(refreshes).toBe(1);
    await catalogue.getByRole("button", { name: "重新获取" }).click();
    const candidate = catalogue.getByRole("button", { name: /synthetic-future/ });
    await expect(candidate).toContainText("接口已列出");
    await expect(catalogue.getByRole("button", { name: /builtin-candidate/ })).toContainText("官方候选");
    await candidate.click();
    await expectSelectedModel(page, 3, "synthetic-future");
    expect(refreshes).toBe(2);
    expect(writes).toHaveLength(0);
    expect(probes).toHaveLength(0);
    await page.screenshot({ path: testInfo.outputPath("glm-candidates.png"), fullPage: true });
    await page.getByRole("button", { name: "编辑模型 3", exact: true }).click();
    await expect(page.getByLabel("上下文容量", { exact: true })).toHaveValue("1000000");
    await expect(page.getByLabel("最大输出", { exact: true })).toHaveValue("128000");
    await page.getByLabel("模型 ID", { exact: true }).fill("manual-model");
    await expect(page.getByLabel("上下文容量", { exact: true })).toBeEmpty();
    await expect(page.getByLabel("模型名称", { exact: true })).toHaveValue("manual-model");
    await page.getByRole("button", { name: "返回模型列表", exact: true }).first().click();
    await expectSelectedModel(page, 3, "manual-model");
  });
}

test("environment models remain read-only alongside the editable provider directory", async ({ page }) => {
  const { writes, probes, operations } = await setup(page);
  await page.route("**/api/model-access/v1/environment", route => route.fulfill({ json: {
    schema_version: "environment-models.v1", enabled: true, runtime_mode: "compatibility",
    models: [{ provider_key: "glm", model_id: "glm-environment-test", role: "primary", credential_configured: true }],
  } }));
  await page.reload();
  const environmentCard = page.locator(".environment-card");
  await expect(environmentCard).toContainText("glm-environment-test");
  await expect(environmentCard).toContainText("未验证连通性");
  await expect(environmentCard.getByRole("button")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "添加模型服务", exact: true })).toBeVisible();
  expect(writes).toHaveLength(0);
  expect(probes).toHaveLength(0);
  expect(operations).toHaveLength(0);
});

test("simple model setup saves and tests once, then publishes the default model", async ({ page }, testInfo) => {
  const pageErrors: string[] = []; page.on("pageerror", error => pageErrors.push(error.message));
  const { writes, probes, operations } = await setup(page);
  const screenshot = async (name: string) => page.screenshot({ path: testInfo.outputPath(`${name}.png`), animations: "disabled", fullPage: true });
  await expect(page.getByRole("button", { name: "添加模型服务", exact: true })).toBeVisible();
  await expect(page.getByRole("table")).toHaveCount(0);
  await expect(page.getByRole('tab', { name: '模型服务', exact: true })).toHaveAttribute('aria-selected', 'true');
  const [purpose, service] = await Promise.all([
    page.locator('.purpose-panel').boundingBox(),
    page.locator('.service-panel').boundingBox(),
  ]);
  expect(purpose!.width).toBeGreaterThan(820);
  expect(service!.width).toBe(purpose!.width);
  expect(service!.x).toBe(purpose!.x);
  expect(service!.y - purpose!.y - purpose!.height).toBeGreaterThanOrEqual(16);
  await screenshot("empty");
  await fillConnection(page);
  await page.locator(".drawer-content").evaluate(element => { element.scrollTop = 0; });
  await expect(page.getByLabel("连接名称", { exact: true })).not.toBeVisible();
  await expect(page.getByRole("combobox", { name: "获准接收方", exact: true })).not.toBeVisible();
  const bounds = await page.getByRole("dialog", { name: "添加模型服务" }).boundingBox();
  expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(1600);
  await screenshot("drawer");
  await page.getByRole("button", { name: "仅保存并测试", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "添加模型服务" })).toHaveCount(0);
  await expect(page.getByText("保存版本连接测试通过，尚未发布。")).toBeVisible();
  expect(writes).toHaveLength(1); expect(probes).toHaveLength(1);
  expect(probes[0]).toMatchObject({ connection_id: "connection-0", connection_revision: 1, model_id: "synthetic-model" });
  expect(probes[0]).not.toHaveProperty("credential");
  await expect(page.getByText("草稿 · 尚未发布", { exact: false })).toBeVisible();
  const storage = await page.evaluate(() => JSON.stringify({ local: { ...localStorage }, session: { ...sessionStorage } }));
  expect(storage).not.toContain("synthetic-not-a-secret");
  await page.getByRole("combobox", { name: "默认文字模型 云端问答", exact: true }).click();
  await page.getByRole("option", { name: /synthetic-model/ }).click();
  await expect(page.getByRole("table")).toHaveCount(1);
  await page.getByRole("button", { name: "保存并发布", exact: true }).click();
  await expect(page.getByText("新配置已发布。")).toBeVisible();
  expect(writes).toHaveLength(2);
  expect(writes[1].purpose_bindings.length).toBeGreaterThan(1);
  expect(writes[1].purpose_bindings.every(binding => binding.network_mode === "connected" && binding.model_entry_id === "model-0-0")).toBe(true);
  expect(operations).toEqual(["save", "test", "save", "validate", "test", "publish"]);
  expect(new Set(probes.filter(probe => probe.purpose_id).map(probe => probe.purpose_id))).toEqual(new Set(["answer", "query_understanding"]));
  await expect(page.locator(".model-state").first()).toContainText("配置已发布");
  await expect(page.getByRole('button', { name: '保存并发布', exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: '仅保存草稿', exact: true })).toHaveCount(0);
  await screenshot("configured");
  await expect(page.locator(".model-page")).not.toContainText(/平台配置\s*\/\s*模型配置|管理模型连接和任务分配|自动保存，发布后对新会话生效|已有发布配置|知识库问答是否可用|\d+ 个模型 · 配置已发布|账号目录有 \d+ 个待添加模型|官方资料暂时无法核对/);
  await expect(page.getByRole('region', { name: '当前账号检查结果' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: '问答准入' })).toBeVisible();
  await expect(page.locator('.service-panel > .publish-panel')).toHaveCount(0);
  await page.getByRole('tab', { name: '用途分配', exact: true }).click();
  await screenshot("advanced");
  await page.reload();
  await expect(page.getByRole("heading", { name: writes[0].connections[0].input.display_name, exact: true })).toBeVisible();
  await expect(page.locator(".model-state").first()).toContainText("配置已发布");
  expect(pageErrors).toEqual([]);
});

test("conflict retains inputs only in the open form and restores focus on cancel", async ({ page }) => {
  await setup(page, true); await fillConnection(page);
  await page.getByRole("button", { name: "仅保存并测试", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "添加模型服务" }).getByRole("alert")).toContainText("当前输入已保留");
  await expectSelectedModel(page, 1, "synthetic-model");
  await page.getByRole("button", { name: "上一步", exact: true }).click();
  await expect(page.getByLabel("API Key", { exact: true })).toHaveValue("synthetic-not-a-secret");
  await page.getByLabel("API Key", { exact: true }).press("Escape");
  await page.getByRole("button", { name: "放弃修改" }).click();
  await expect(page.getByRole("dialog", { name: "添加模型服务" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "添加模型服务", exact: true }).first()).toBeFocused();
});

test("cancel discards purpose edits and Escape closes the model list first", async ({ page }) => {
  const { writes, probes } = await setup(page, false, existingConfiguration(), true);
  await page.getByRole("tab", { name: "用途分配" }).click();
  const opener = page.getByRole("button", { name: "分析规划 云端问答" });
  await opener.click();
  const selector = page.getByRole("combobox", { name: "分析规划 云端问答" });
  await selector.click();
  await page.keyboard.press("Escape");
  await expect(selector).toHaveAttribute("aria-expanded", "false");
  const timeout = page.getByLabel("超时（秒）", { exact: true });
  await timeout.fill("100");
  await page.getByRole("button", { name: "取消" }).click();
  const discard = page.getByRole("dialog", { name: "放弃尚未保存的修改？" });
  await discard.getByRole("button", { name: "取消" }).click();
  await expect(timeout).toHaveValue("100");
  await page.getByRole("button", { name: "取消" }).click();
  await discard.getByRole("button", { name: "放弃修改" }).click();
  await expect(opener).toBeFocused();
  await opener.click();
  await expect(timeout).toHaveValue("120");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "保存用途分配" })).toHaveCount(0);
  expect(writes).toHaveLength(0);
  expect(probes).toHaveLength(0);
});

test("restoring published embeddings leaves the planning model and live release intact", async ({ page }) => {
  const { writes, operations } = await setup(page, false, existingConfiguration(), true);
  await page.getByRole("tab", { name: "用途分配", exact: true }).click();
  const embedding = page.locator(".binding-row").filter({ hasText: "向量化" }).locator(".binding-model");
  const original = await embedding.textContent();
  await page.getByRole("button", { name: "向量化 云端问答" }).click();
  await select(page, "向量化 云端问答", "未配置");
  await page.getByRole("button", { name: "应用修改" }).click();
  await expect(embedding).toHaveText("未配置");
  await page.getByRole("button", { name: "恢复已发布的向量化分配" }).click();
  await expect(embedding).toHaveText(original!);
  await page.getByRole("button", { name: "保存用途分配", exact: true }).click();
  await expect.poll(() => writes.length).toBe(1);
  expect(writes[0].purpose_bindings.find(b => b.purpose_id === "analysis_planning")?.timeout_seconds).toBe(120);
  expect(writes[0].purpose_bindings.find(b => b.purpose_id === "embedding")?.model_entry_id).toBe("saved-embedding");
  expect(operations).not.toContain("publish");
});

test("viewing another scenario does not dirty configuration and publishing waits for the drawer to close", async ({ page }) => {
  const { writes } = await setup(page);
  await page.getByRole('tab', { name: '用途分配', exact: true }).click();
  await page.getByRole('button', { name: '内网问答', exact: true }).click();
  expect(writes).toHaveLength(0);
  await expect(page.getByRole('button', { name: '内网问答', exact: true })).toHaveAttribute("aria-pressed", "true");
  await fillConnection(page);
  const region = page.getByRole('dialog', { name: '添加模型服务' });
  await expect(region).toBeVisible();
  await expect(page.locator('.model-page')).toHaveAttribute('inert');
  await page.getByRole('button', { name: '仅保存并测试', exact: true }).click();
  await expect(region).toHaveCount(0);
  await expect(page.locator('.model-page')).not.toHaveAttribute('inert');
  await expect(page.getByRole('button', { name: '保存并发布', exact: true })).toBeVisible();
});

test("three tabs preserve all purpose bindings and isolated budgets across scenarios", async ({ page }, testInfo) => {
  const { writes, probes, operations } = await setup(page);
  const pageErrors: string[] = []; page.on("pageerror", error => pageErrors.push(error.message));
  await fillConnection(page);
  await page.getByRole("button", { name: "仅保存并测试", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.getByRole("tab", { name: "模型服务", exact: true }).press("ArrowRight");
  const tab = page.getByRole("tab", { name: "用途分配", exact: true });
  await expect(tab).toBeFocused();
  await page.getByRole("button", { name: "分析规划 云端问答" }).click();
  await select(page, "分析规划 云端问答", "synthetic-model");
  await page.getByLabel("超时（秒）", { exact: true }).fill("120");
  await page.getByLabel("输出上限（Token）", { exact: true }).fill("2048");
  await page.getByRole("button", { name: "应用修改", exact: true }).click();
  await expect(page.locator(".binding-row").filter({ hasText: "回答生成" }).locator(".binding-model")).toContainText("未配置");
  await page.getByRole("button", { name: "内网问答", exact: true }).click();
  await expect(page.locator(".binding-row").filter({ hasText: "分析规划" }).locator(".binding-model")).toContainText("未配置");
  await page.getByRole("button", { name: "云端问答", exact: true }).click();
  await tab.press("End"); await expect(page.getByRole("tab", { name: "搜索服务", exact: true })).toBeFocused();
  await page.getByRole("button", { name: "变更记录", exact: true }).click();
  await expect(page.getByRole("dialog")).toContainText("尚无发布记录");
  await page.getByRole("button", { name: "关闭面板" }).click();
  await tab.click();
  await page.getByRole("button", { name: "分析规划 云端问答", exact: true }).click();
  await expect(page.getByLabel("输出上限（Token）", { exact: true })).toHaveValue("2048");
  await expect(page.getByLabel("超时（秒）", { exact: true })).toHaveValue("120");
  await page.getByRole("button", { name: "关闭面板" }).click();
  for (const width of [1600,1280,390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 1050 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await expect(page.getByRole("tabpanel", { name: "用途分配" }).getByRole("combobox")).toHaveCount(0);
    await expect(page.locator(".binding-model")).toHaveCount(15);
    await page.screenshot({ path: testInfo.outputPath(`purposes-${width}.png`), fullPage: true });
  }
  await page.getByRole("button", { name: "保存用途分配", exact: true }).click();
  await expect(page.getByText("用途分配已保存为草稿，尚未发布。")).toBeVisible();
  expect(writes).toHaveLength(2);
  expect(writes[1].purpose_bindings).toEqual([{ purpose_id: "analysis_planning", network_mode: "connected", model_entry_id: "model-0-0", timeout_seconds: 120, max_output_tokens: 2048 }]);
  expect(probes).toHaveLength(1); expect(operations).not.toContain("publish"); expect(pageErrors).toEqual([]);
});

test("admission refresh preserves visible results with an explicit stale notice, including failure", async ({ page }, testInfo) => {
  const { writes, probes } = await setup(page);
  await page.getByRole("button", { name: "问答准入", exact: true }).click();
  const panel = page.getByRole("dialog", { name: "当前账号问答准入" });
  await expect(panel.getByRole("heading", { name: "当前账号问答准入" })).toHaveCount(1);
  await expect(panel).not.toContainText("准入检查不调用模型");
  await expect(panel.locator("dl > div")).toHaveCount(3);
  let finish!: () => void;
  const wait = new Promise<void>(resolve => { finish = resolve; });
  await page.route("**/api/model-access/v1/availability", async route => {
    await wait;
    await route.fulfill({ status: 503, json: { detail: "synthetic private error" } });
  });
  await page.getByRole("button", { name: "刷新状态", exact: true }).click();
  await expect(panel.getByRole("status")).toHaveText("正在更新，以下为上次检查结果。");
  await expect(panel.locator("dl > div")).toHaveCount(3);
  await expect(panel.getByRole("button", { name: "刷新中", exact: true })).toBeDisabled();
  finish();
  await expect(panel.getByRole("status")).toContainText("以下为上次检查结果。");
  await expect(page.getByRole("button", { name: "刷新状态", exact: true })).toBeEnabled();
  await expect(panel).not.toContainText("synthetic private error");
  await page.screenshot({ path: testInfo.outputPath("admission-refresh-error.png") });
  await page.route("**/api/model-access/v1/availability", route => route.fulfill({ json: {
    contract_version: "model-access.v1", availability_revision: "recovered", methods: ["cloud", "intranet", "web_search"].map(answer_method => ({ answer_method, available: answer_method === "cloud", reason_code: "purpose_model_unavailable", recipients: [], model_summary: [] })),
  } }));
  await page.getByRole("button", { name: "刷新状态", exact: true }).click();
  await expect(panel).toContainText("准入检查通过");
  await expect(panel).not.toContainText("上次检查结果");
  expect(writes).toHaveLength(0); expect(probes).toHaveLength(0);
});

test("read-only users can navigate settings without enabling editing or model calls", async ({ page }) => {
  const { writes, probes } = await setup(page);
  await page.route("**/api/auth/me/access-context", route => route.fulfill({ json: { user_id: "model-e2e", status: "ACTIVE", roles: [], capabilities: ["model_access.read"], authorization_revision: 2 } }));
  await page.reload();
  await page.getByRole("tab", { name: "用途分配", exact: true }).click();
  await expect(page.getByRole("button", { name: "分析规划 云端问答", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: "内网问答", exact: true }).click();
  await expect(page.getByRole("button", { name: "分析规划 内网问答", exact: true })).toBeDisabled();
  await expect(page.getByRole("button", { name: "添加模型服务", exact: true })).toBeDisabled();
  expect(writes).toHaveLength(0); expect(probes).toHaveLength(0);
});

test("search settings remain directly reachable and retain pending values across tabs", async ({ page }) => {
  const { writes, probes } = await setup(page);
  await page.route("**/api/model-access/v1/draft", route => route.request().method() !== "GET" ? route.fallback() : route.fulfill({ json: {
    draft_id: "draft-test", revision: 0, models: [], purpose_bindings: [], validation_state: "draft", updated_at: "2026-10-22T00:00:00Z",
    connections: [{ connection_id: "search-test", revision: 1, display_name: "合成搜索连接", provider_key: "brave", adapter_id: "brave_search", service_kind: "search", base_url: "https://search.invalid", destination_id: "test-destination", destination_revision: 1, credential_configured: true, credential_source: "encrypted", state: "ready", updated_at: "2026-10-22T00:00:00Z" }],
  } }));
  await page.reload();
  await page.getByRole("tab", { name: "搜索服务", exact: true }).click();
  const settings = page.getByRole("button", { name: "搜索设置", exact: true });
  await settings.click();
  await select(page, "搜索连接", "合成搜索连接");
  await page.getByLabel("最多结果数", { exact: true }).fill("7");
  await page.getByRole("button", { name: "应用修改" }).click();
  await page.getByRole("tab", { name: "模型服务", exact: true }).click();
  await page.getByRole("tab", { name: "搜索服务", exact: true }).click();
  await expect(page.locator(".search-summary")).toContainText("最多 7 条结果");
  await settings.click();
  await expect(page.getByLabel("最多结果数", { exact: true })).toHaveValue("7");
  await page.getByRole("button", { name: "取消" }).click();
  expect(writes).toHaveLength(0); expect(probes).toHaveLength(0);
  await page.getByRole("button", { name: "保存搜索配置", exact: true }).click();
  await expect(page.getByText("搜索配置已保存为草稿，尚未发布。")).toBeVisible();
  expect(writes[0].search_service).toMatchObject({ connection_id: "search-test", max_results: 7 });
  expect(probes).toHaveLength(0);
});

test("search connection names recover from legacy encoding and tests show explicit outcomes without publishing", async ({ page }, testInfo) => {
  const seed = existingConfiguration();
  const connection = { ...seed.connections[0], connection_id: "search-legacy", display_name: "360 ??????", provider_key: "so", adapter_id: "so_browser", service_kind: "search" as const, base_url: "https://www.so.com", credential_configured: false, credential_source: "none" as const };
  seed.connections.push(connection);
  seed.search_service = { connection_id: connection.connection_id, connection_revision: connection.revision, adapter_id: connection.adapter_id, timeout_seconds: 10, max_results: 5, max_pages: 0, max_page_bytes: 1048576, max_total_bytes: 5242880 };
  const { writes, probes, operations } = await setup(page, false, seed, true);
  await page.route("**/api/model-access/v1/providers", route => route.fulfill({ json: [{ provider_key: "so", display_name: "360 网页搜索", adapter_ids: ["so_browser"], catalog_discovery: "unsupported" }] }));
  await page.reload();
  await page.getByRole("tab", { name: "搜索服务", exact: true }).click();
  await expect(page.getByRole("heading", { name: "360 网页搜索" })).toBeVisible();
  await expect(page.locator(".search-summary")).toContainText("360 网页搜索");
  await page.getByRole("button", { name: "搜索设置" }).click();
  await expect(page.getByRole("combobox", { name: "搜索连接" })).toContainText("360 网页搜索");
  await expect(page.getByLabel("最多正文页数")).toHaveValue("0");
  await page.getByRole("button", { name: "取消" }).click();
  await expect(page.getByText("配置已发布 · 当前搜索连接", { exact: true })).toBeVisible();
  await expect(page.getByText("本次尚未测试连接", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "测试连接", exact: true }).click();
  await expect(page.getByText("本次连接测试通过 · 不代表持续可用", { exact: true })).toBeVisible();
  expect(probes).toEqual([{ schema_version: "model-access.v1", connection_id: connection.connection_id, connection_revision: connection.revision }]);
  await page.screenshot({ path: testInfo.outputPath("search-service-passed.png"), fullPage: true });
  await page.route("**/api/model-access/v1/connection-tests", route => route.fulfill({ json: { status: "failed", error_code: "SEARCH_VERIFICATION_REQUIRED" } }));
  await page.getByRole("button", { name: "测试连接", exact: true }).click();
  await expect(page.getByText("搜索站点要求验证，本次测试未通过。", { exact: true })).toBeVisible();
  await expect(page.getByText("本次连接测试通过 · 不代表持续可用", { exact: true })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath("search-service-failed.png"), fullPage: true });
  await page.getByRole("button", { name: "连接设置", exact: true }).click();
  await expect(page.getByLabel("连接名称", { exact: true })).toHaveValue("360 网页搜索");
  await page.getByRole("button", { name: "取消", exact: true }).click();
  expect(writes).toHaveLength(0); expect(operations).not.toContain("publish");
});

function existingConfiguration(): ModelAccessDraftV1 {
  const connection = { connection_id: "saved-connection", revision: 1, display_name: "已配置的合成服务", provider_key: "test-provider", adapter_id: "openai_compatible", service_kind: "model" as const, base_url: "https://model.invalid/v1", destination_id: "test-destination", destination_revision: 1, credential_configured: true, credential_source: "encrypted" as const, state: "ready" as const, updated_at: "2026-10-22T00:00:00Z" };
  const model = { model_entry_id: "saved-chat", revision: 1, connection_id: connection.connection_id, model_id: "synthetic-chat", display_name: "合成对话模型", model_kind: "chat" as const, capabilities: { context_tokens: 32000, max_output_tokens: 4096, structured_output: true, streaming: true, vision: false, tool_calls: true }, metadata_provenance: { source: "official" as const, source_ref: "approved-synthetic-reference", confirmed_at: connection.updated_at }, catalog_presence: "manual" as const, validation_state: "ready" as const };
  return { draft_id: "saved-draft", revision: 1, connections: [connection], models: [model, { ...model, model_entry_id: "saved-embedding", model_id: "synthetic-embedding", display_name: "用于长名称对齐检查的合成向量化模型名称—this-is-a-long-model-name", model_kind: "embedding", capabilities: { context_tokens: 8192, embedding_dimensions: 1024, embedding_space_id: "existing-index-space", streaming: false } }], purpose_bindings: [
    { purpose_id: "answer", network_mode: "connected", model_entry_id: "saved-chat", model_revision: 1, required_capabilities: [], timeout_seconds: 60 },
    { purpose_id: "embedding", network_mode: "connected", model_entry_id: "saved-embedding", model_revision: 1, required_capabilities: [], timeout_seconds: 90 },
    { purpose_id: "analysis_planning", network_mode: "connected", model_entry_id: "saved-chat", model_revision: 1, required_capabilities: [], timeout_seconds: 120, max_output_tokens: 2048 },
  ], validation_state: "ready", updated_at: connection.updated_at };
}

test("reasoning default is editable and saved without publishing", async ({ page }, testInfo) => {
  const seed = existingConfiguration();
  seed.models[0].reasoning_effort = "low";
  const { writes, operations } = await setup(page, false, seed, true);
  await page.route("**/api/model-access/v1/catalog?**", route => route.fulfill({ json: {
    catalog_version: "reasoning", refresh_state: "unsupported", entries: [{
      provider_key: "test-provider", model_id: seed.models[0].model_id, display_name: seed.models[0].display_name,
      source: "builtin", account_listed: false, needs_review: false, metadata: seed.models[0].capabilities, reasoning_levels: ["low", "high", "max"],
    }],
  } }));
  await page.getByRole("button", { name: "编辑 合成对话模型", exact: true }).click();
  const selector = page.getByRole("combobox", { name: "默认推理等级", exact: true });
  await expect(selector).toContainText("轻量 Low");
  await selector.click();
  await page.getByRole("option", { name: "深度 Max", exact: true }).click();
  await page.screenshot({ path: testInfo.outputPath("reasoning-default.png") });
  await page.getByRole("dialog", { name: "编辑模型", exact: true }).getByRole("button", { name: "保存修改", exact: true }).click();
  await expect.poll(() => writes.length).toBe(1);
  expect(writes[0].connections[0].models[0].reasoning_effort).toBe("max");
  expect(operations).toEqual(["save"]);
});

test("existing model edits preserve identity, hidden parameters, key references, bindings and list position", async ({ page }, testInfo) => {
  const seed = existingConfiguration();
  const { writes, probes, operations } = await setup(page, false, seed, true);
  await page.evaluate(() => document.documentElement.setAttribute("data-color-theme", "pine"));
  for (const width of [1280,390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
    // Wait for the media query change before finishing animations and measuring the list.
    if (width === 390) await expect(page.locator(".compact-viewport .sidebar.collapsed")).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath(`services-${width}.png`), fullPage: true, animations: "disabled" });
    const cells = await page.locator(".model-table tr td:last-child").evaluateAll(items => items.map(item => ({ x: item.getBoundingClientRect().x, right: item.getBoundingClientRect().right })));
    expect(cells[0]).toEqual(cells[1]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  }
  const edit = page.getByRole("button", { name: "编辑 合成对话模型", exact: true });
  await edit.scrollIntoViewIfNeeded();
  const scroll = await page.locator(".route-stage").evaluate(element => element.scrollTop);
  await edit.click();
  const dialog = page.getByRole("dialog", { name: "编辑模型", exact: true });
  await expect(dialog).toBeVisible(); await expect(page.getByRole("dialog")).toHaveCount(1);
  await expect(page.locator("#app")).toHaveAttribute("inert");
  const save = dialog.getByRole("button", { name: "保存修改", exact: true });
  const bounds = await save.boundingBox(); expect(bounds!.y + bounds!.height).toBeLessThanOrEqual(844);
  await page.screenshot({ path: testInfo.outputPath("model-edit-390.png") });
  await page.getByLabel("模型名称", { exact: true }).fill("修改后的合成模型名称");
  await save.click(); await expect(dialog).toHaveCount(0);
  expect(writes).toHaveLength(1); expect(probes).toHaveLength(0); expect(operations).toEqual(["save"]);
  const saved = writes[0].connections[0];
  expect(saved.connection_id).toBe("saved-connection"); expect(saved.credential).toEqual({ action: "retain" });
  expect(saved.models[0]).toMatchObject({ model_entry_id: "saved-chat", model_id: "synthetic-chat", display_name: "修改后的合成模型名称", capabilities: seed.models[0].capabilities, metadata_provenance: { source: "official", source_ref: "approved-synthetic-reference" } });
  expect(saved.models[1]).toMatchObject({ model_entry_id: "saved-embedding", capabilities: seed.models[1].capabilities });
  expect(writes[0].purpose_bindings).toEqual(seed.purpose_bindings.map(binding => ({ purpose_id: binding.purpose_id, network_mode: binding.network_mode, model_entry_id: binding.model_entry_id, timeout_seconds: binding.timeout_seconds, max_output_tokens: binding.max_output_tokens })));
  await expect(page.getByRole("button", { name: "编辑 修改后的合成模型名称" })).toBeFocused();
  expect(Math.abs(await page.locator(".route-stage").evaluate(element => element.scrollTop) - scroll)).toBeLessThan(4);
  await page.setViewportSize({ width: 1280, height: 1000 });
  await page.getByRole("button", { name: "编辑 修改后的合成模型名称" }).click();
  await page.screenshot({ path: testInfo.outputPath("model-edit-1280.png") });
  await page.getByRole("button", { name: "取消", exact: true }).click();
  await page.getByRole("button", { name: "连接设置", exact: true }).click();
  await expect(page.getByLabel("API Key", { exact: true })).toHaveValue("********");
  await page.getByLabel("连接名称", { exact: true }).fill("仅修改连接名称");
  await page.getByRole("button", { name: "保存修改", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(writes[1].connections[0].credential).toEqual({ action: "retain" });
  expect(writes[1].connections[0].models).toEqual(saved.models);
});

test("model edit cancellation and failed tests never replace the active release", async ({ page }) => {
  const seed = existingConfiguration();
  const { writes, probes, operations } = await setup(page, false, seed, true);
  await page.getByRole("button", { name: "编辑 合成对话模型", exact: true }).click();
  await page.getByLabel("模型名称", { exact: true }).fill("不会保存的名称");
  await page.getByRole("button", { name: "取消", exact: true }).click();
  await page.getByRole("button", { name: "放弃修改" }).click();
  expect(writes).toHaveLength(0);
  await expect(page.getByRole("button", { name: "编辑 合成对话模型", exact: true })).toBeFocused();
  await page.route("**/api/model-access/v1/connection-tests", route => route.fulfill({ json: { status: "failed", error_code: "MODEL_PROVIDER_TIMEOUT" } }));
  await page.getByRole("button", { name: "编辑 合成对话模型", exact: true }).click();
  await page.getByRole("button", { name: "保存并测试", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("保存版本核验失败");
  expect(writes).toHaveLength(1); expect(operations).not.toContain("publish"); expect(probes).toHaveLength(0);
  await page.getByRole("button", { name: "变更记录", exact: true }).click();
  await expect(page.getByRole("dialog")).toContainText("release-1 · 当前发布版本");
});

test("manual entries survive catalogue refresh and wizard details never stack dialogs", async ({ page }, testInfo) => {
  const { writes, probes } = await setup(page);
  await page.route("**/api/model-access/v1/providers", route => route.fulfill({ json: [{ provider_key: "openai", display_name: "OpenAI", adapter_ids: ["openai_compatible"], catalog_discovery: "authenticated" }] }));
  let refreshes = 0;
  await page.route("**/api/model-access/v1/catalog/refresh", route => { refreshes++; return route.fulfill({ json: { catalog_version: String(refreshes), refresh_state: "fresh", entries: [{ provider_key: "openai", model_id: `candidate-${refreshes}`, display_name: `Candidate ${refreshes}`, source: "discovered", account_listed: true, needs_review: false }] } }); });
  await page.reload(); await openProvider(page, "OpenAI");
  await expect(page.getByRole("button", { name: "无需密钥", exact: true })).toHaveCount(0);
  await page.getByLabel("API Key", { exact: true }).fill("synthetic-key");
  const initialBounds = await page.getByRole("dialog").boundingBox();
  expect(initialBounds!.width).toBeLessThanOrEqual(640); expect(initialBounds!.height).toBeLessThan(700);
  await page.screenshot({ path: testInfo.outputPath("add-connection.png") });
  await page.getByRole("button", { name: "下一步：选择模型", exact: true }).click();
  await page.getByRole("button", { name: "手动添加模型", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(1);
  await page.getByLabel("模型 ID", { exact: true }).fill("manual-retained");
  await page.getByRole("button", { name: "返回模型列表", exact: true }).first().click();
  await page.getByRole("button", { name: "重新获取", exact: true }).click();
  await expect(page.locator(".selected-list")).toContainText("manual-retained");
  await expect(page.locator(".catalog-list button[aria-pressed=true]")).toHaveCount(0);
  await page.getByRole("button", { name: "选择当前结果", exact: true }).click();
  await expect(page.locator(".selected-model")).toHaveCount(2);
  await page.screenshot({ path: testInfo.outputPath("add-models.png") });
  expect(writes).toHaveLength(0); expect(probes).toHaveLength(0);
});
