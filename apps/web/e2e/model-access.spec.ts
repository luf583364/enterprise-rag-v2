import { expect, test, type Page } from "@playwright/test";
import type { ModelAccessDraftV1, ModelAccessDraftWriteV1, ModelAccessReleaseV1, ModelAccessStateV1 } from "../../../packages/shared-types/src/modelAccess";

async function setup(page: Page, conflict = false) {
  const writes: ModelAccessDraftWriteV1[] = [], probes: Record<string, unknown>[] = [], operations: string[] = [];
  let published: ModelAccessReleaseV1 | undefined;
  let draft: ModelAccessDraftV1 = { draft_id: "draft-test", revision: 0, connections: [], models: [], purpose_bindings: [], validation_state: "draft", updated_at: "2026-09-14T00:00:00Z" };
  let state: ModelAccessStateV1 = { activation_revision: 0, disabled_connection_ids: [] };
  await page.addInitScript(() => { localStorage.setItem("enterprise-rag-v2:session-present", "1"); localStorage.setItem("dhe.color-theme", "apricot"); });
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    const request = route.request(), path = new URL(request.url()).pathname;
    if (path === "/api/auth/me") return route.fulfill({ json: { user_id: "model-e2e", username: "tester", display_name: "模型配置测试", status: "ACTIVE", must_change_password: false } });
    if (path === "/api/auth/me/access-context") return route.fulfill({ json: { user_id: "model-e2e", status: "ACTIVE", roles: [], capabilities: ["model_access.read", "model_access.manage", "model_access.publish"], authorization_revision: 1 } });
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
    if (endpoint === "/draft/validate") { operations.push("validate"); return route.fulfill({ json: { status: "ready", draft_revision: draft.revision, issues: [] } }); }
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
  await expect(page.getByRole("heading", { name: "模型", exact: true })).toBeVisible();
  return { writes, probes, operations };
}

async function select(page: Page, label: string, option: string) {
  await page.getByRole("combobox", { name: label, exact: true }).click();
  await page.getByRole("option", { name: option, exact: true }).click();
}
async function fillConnection(page: Page) {
  await page.getByRole("button", { name: "添加模型服务", exact: true }).first().click();
  await select(page, "供应商", "测试兼容服务");
  await page.getByLabel("API Key", { exact: true }).fill("synthetic-not-a-secret");
  await page.getByLabel("模型 ID 1", { exact: true }).fill("synthetic-model");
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
  await expect(page.getByRole("list", { name: "可配置模型服务商" })).toContainText("测试兼容服务");
  expect(writes).toHaveLength(0);
  expect(probes).toHaveLength(0);
  expect(operations).toHaveLength(0);
});

test("simple model setup saves and tests once, then publishes the default model", async ({ page }, testInfo) => {
  const pageErrors: string[] = []; page.on("pageerror", error => pageErrors.push(error.message));
  const { writes, probes, operations } = await setup(page);
  const screenshot = async (name: string) => page.screenshot({ path: testInfo.outputPath(`${name}.png`), animations: "disabled", fullPage: true });
  await expect(page.getByRole("list", { name: "可配置模型服务商" })).toContainText("测试兼容服务");
  await expect(page.getByRole("table")).toHaveCount(0);
  await expect(page.locator('.service-panel .advanced-settings')).not.toHaveAttribute('open');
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
  const bounds = await page.getByRole("region", { name: "添加模型连接" }).boundingBox();
  expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(1600);
  await screenshot("drawer");
  await page.getByRole("button", { name: "保存并测试", exact: true }).click();
  await expect(page.getByRole("region", { name: "添加模型连接" })).toHaveCount(0);
  await expect(page.getByText("保存版本连接测试通过，尚未发布。")).toBeVisible();
  expect(writes).toHaveLength(1); expect(probes).toHaveLength(1);
  expect(probes[0]).toMatchObject({ connection_id: "connection-0", connection_revision: 1, model_id: "synthetic-model" });
  expect(probes[0]).not.toHaveProperty("credential");
  await expect(page.getByText("草稿 · 尚未发布", { exact: false })).toBeVisible();
  const storage = await page.evaluate(() => JSON.stringify({ local: { ...localStorage }, session: { ...sessionStorage } }));
  expect(storage).not.toContain("synthetic-not-a-secret");
  await page.getByRole("combobox", { name: "默认文字模型 云端问答", exact: true }).click();
  await page.getByRole("option", { name: /synthetic-model/ }).click();
  await expect(page.getByRole("table")).toHaveCount(0);
  await page.getByRole("button", { name: "保存并发布", exact: true }).click();
  await expect(page.getByText("新配置已发布；网络服务开放后，新会话将使用该版本。")).toBeVisible();
  expect(writes).toHaveLength(2);
  expect(writes[1].purpose_bindings.length).toBeGreaterThan(1);
  expect(writes[1].purpose_bindings.every(binding => binding.network_mode === "connected" && binding.model_entry_id === "model-0-0")).toBe(true);
  expect(operations).toEqual(["save", "test", "save", "validate", "test", "test", "publish"]);
  expect(new Set(probes.filter(probe => probe.purpose_id).map(probe => probe.purpose_id))).toEqual(new Set(["answer", "query_understanding"]));
  await expect(page.locator(".connection-state")).toContainText("配置已发布");
  await expect(page.getByRole('button', { name: '保存并发布', exact: true })).toBeDisabled();
  await expect(page.getByRole('button', { name: '仅保存草稿', exact: true })).toHaveCount(0);
  await screenshot("configured");
  await page.locator('.runtime-availability > summary').click();
  await expect(page.getByRole('group', { name: '当前账号问答准入' })).toContainText('准入检查通过');
  const [card, footer] = await Promise.all([
    page.locator('.service-panel').boundingBox(),
    page.locator('.service-panel > .publish-panel').boundingBox(),
  ]);
  expect(footer!.x).toBeGreaterThan(card!.x);
  expect(footer!.x + footer!.width).toBeLessThan(card!.x + card!.width);
  expect(footer!.y + footer!.height).toBeLessThanOrEqual(card!.y + card!.height);
  await page.locator('.advanced-settings > summary').click();
  await screenshot("advanced");
  await page.reload();
  await expect(page.getByRole("heading", { name: writes[0].connections[0].input.display_name, exact: true })).toBeVisible();
  await expect(page.locator(".connection-state")).toContainText("配置已发布");
  expect(pageErrors).toEqual([]);
});

test("conflict retains non-sensitive fields, clears the submitted secret, and restores focus on cancel", async ({ page }) => {
  await setup(page, true); await fillConnection(page);
  await page.getByRole("button", { name: "保存并测试", exact: true }).click();
  await expect(page.getByRole("region", { name: "添加模型连接" }).getByRole("alert")).toContainText("当前输入已保留");
  await expect(page.getByLabel("模型 ID 1", { exact: true })).toHaveValue("synthetic-model");
  await expect(page.getByLabel("API Key", { exact: true })).toHaveValue("");
  await page.getByLabel("API Key", { exact: true }).press("Escape");
  await expect(page.getByRole("region", { name: "添加模型连接" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "添加模型服务", exact: true }).first()).toBeFocused();
});

test("mobile inline editor fits and viewing another scenario does not dirty configuration", async ({ page }, testInfo) => {
  const { writes } = await setup(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator('.advanced-settings > summary').click();
  await page.getByRole('button', { name: '内网问答', exact: true }).click();
  expect(writes).toHaveLength(0);
  await expect(page.getByText('当前查看：内网问答', { exact: true })).toBeVisible();
  await fillConnection(page);
  await expect(page.getByRole('dialog')).toHaveCount(0);
  const region = page.getByRole('region', { name: '添加模型连接' });
  await expect(region).toBeVisible();
  const bounds = await region.boundingBox();
  expect(bounds!.x).toBeGreaterThanOrEqual(0);
  expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(390);
  await page.screenshot({ path: testInfo.outputPath('mobile-inline.png'), fullPage: true });
  await page.getByRole('button', { name: '保存并测试', exact: true }).click();
  await expect(region).toHaveCount(0);
  const footer = await page.locator('.service-panel > .publish-panel').boundingBox();
  expect(footer!.x).toBeGreaterThanOrEqual(0);
  expect(footer!.x + footer!.width).toBeLessThanOrEqual(390);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await expect(page.getByRole('button', { name: '保存并发布', exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('mobile-configured.png'), fullPage: true });
});
