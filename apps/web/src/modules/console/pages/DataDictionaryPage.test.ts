import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(
  fileURLToPath(new URL("./DataDictionaryPage.vue", import.meta.url)),
  "utf-8",
);
const editorSource = readFileSync(
  fileURLToPath(new URL("../components/entity-registry/EntityDraftEditor.vue", import.meta.url)),
  "utf-8",
);
const batchSource = readFileSync(
  fileURLToPath(
    new URL("../components/entity-registry/EntityBatchImportDialog.vue", import.meta.url),
  ),
  "utf-8",
);
const refreshButtonSource = readFileSync(
  fileURLToPath(new URL("../components/ConsoleRefreshButton.vue", import.meta.url)),
  "utf-8",
);

describe("DataDictionaryPage entity registry runtime", () => {
  it("loads the versioned registry instead of displaying planned static content", () => {
    expect(source).toContain("getEntityRegistryOverview");
    expect(source).toContain("listEntityDrafts");
    expect(source).toContain("listEntityRegistryBindingOptions");
    expect(source).toContain("listEntityRegistryBindingSources");
    expect(source).toContain("listEntityRegistryReleases");
    expect(source).toContain("数据字典 · 实体治理");
    expect(source).not.toContain("PLANNED CAPABILITY");
    expect(source).not.toContain("尚未接入运行时");
  });

  it("covers loading, permission, error and truthful empty states", () => {
    expect(source).toContain("pageState === 'loading'");
    expect(source).toContain("pageState === 'permission-denied'");
    expect(source).toContain("pageState === 'error'");
    expect(source).toContain("还没有实体草稿");
    expect(source).toContain("尚无发布版本");
    expect(source).toContain('role="alert"');
    expect(source).toContain('aria-live="polite"');
  });

  it("keeps the reviewed-field boundary visible and removes fake examples", () => {
    expect(source).toContain("仅可选择已批准的逻辑字段");
    expect(source).toContain("不会显示数据库表、列或 SQL");
    expect(source).toContain("字段目录保持 fail-closed");
    expect(source).not.toContain("CUST_TYPE");
    expect(source).not.toContain("const groups");
    expect(source).not.toContain("const entries");
  });

  it("renders deterministic blockers and prevents bypassing the publication gate", () => {
    expect(source).toContain("blocking_issues");
    expect(source).toContain("issue.code");
    expect(source).toContain("issue.path");
    expect(source).toContain(':disabled="!canPublish"');
    expect(source).toContain("请先处理发布阻断项");
    expect(source).toContain("validateEntityRegistry");
  });

  it("publishes with exact revisions, idempotency and the active pointer CAS", () => {
    expect(source).toContain("publishEntityRegistry");
    expect(source).toContain("expected_draft_revisions");
    expect(source).toContain("expected_active_release_id");
    expect(source).toContain("newIdempotencyKey");
    expect(source).toContain('data-testid="confirm-publish"');
  });

  it("requires a reason and explicit confirmation before historical activation", () => {
    expect(source).toContain("activateEntityRegistryRelease");
    expect(source).toContain("rollbackReason.value.trim()");
    expect(source).toContain("激活原因（进入审计）");
    expect(source).toContain('data-testid="confirm-rollback"');
    expect(source).toContain('role="dialog"');
    expect(source).toContain('aria-modal="true"');
  });

  it("limits the editor to governed logical fields and accessible controls", () => {
    expect(editorSource).toContain("实体 ID");
    expect(editorSource).toContain("别名（每行一个）");
    expect(editorSource).toContain("数据源");
    expect(editorSource).toContain("逻辑字段");
    expect(editorSource).toContain("匹配值");
    expect(editorSource).toContain("bindingOptions");
    expect(editorSource).toContain("bindingSources");
    expect(editorSource).toContain("sourceChoicesFor(binding)");
    expect(editorSource).toContain("<AppSelect");
    expect(editorSource).toContain("sourceSelectOptionsFor(binding)");
    expect(editorSource).toContain("fieldSelectOptionsFor(binding)");
    expect(editorSource).toContain("仅检索，待字段审批");
    expect(editorSource).toContain("optionsFor(binding)");
    expect(editorSource).toContain("不会接收数据库地址、表名、物理列或");
    expect(editorSource).toMatch(/SQL[。；]所有绑定仍需通过服务端来源与逻辑字段目录校验/);
    expect(editorSource).toContain('role="dialog"');
    expect(editorSource).toContain('aria-label="关闭编辑器"');
    expect(editorSource).toContain("@keydown.esc");
    expect(editorSource).toContain('class="dialog-error" role="alert"');
  });

  it("supports quick drafts and governed Excel-column batch creation", () => {
    expect(source).toContain("批量粘贴");
    expect(source).toContain("saveBatchDrafts");
    expect(source).toContain("Promise.allSettled");
    expect(editorSource).toContain("快速新增实体");
    expect(editorSource).toContain("系统会自动生成标识与主别名");
    expect(editorSource).toContain("form.enabled = false");
    expect(batchSource).toContain("从 Excel 复制一列名称");
    expect(batchSource).toContain("不会自动发布");
    expect(batchSource).toContain('role="dialog"');
  });

  it("provides reduced-motion and responsive acceptance boundaries", () => {
    expect(refreshButtonSource).toContain("prefers-reduced-motion: reduce");
    expect(source).toContain("@media (max-width: 1120px)");
    expect(source).toContain("@media (max-width: 680px)");
    expect(editorSource).toContain("@media (max-width: 700px)");
  });
});
