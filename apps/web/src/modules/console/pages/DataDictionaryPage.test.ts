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
const dialogSource = readFileSync(
  fileURLToPath(new URL("../components/ConsoleDialog.vue", import.meta.url)),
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
    expect(editorSource).toContain("仅检索，待字段审批");
    expect(source).toContain('v-if="!bindingOptions.length"');
    expect(source).toContain("新增草稿暂不能启用");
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
    expect(source).toContain('title="发布历史" size="drawer"');
    expect(source).toContain('historyOpen && !rollbackTarget');
    expect(dialogSource).toContain(".showModal()");
    expect(dialogSource).toContain('aria-modal="true"');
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
    expect(editorSource).toContain("binding.logical_field_ref = String($event)");
    expect(editorSource).toContain("<ConsoleDialog");
    expect(editorSource).toContain('close-label="关闭编辑器"');
    expect(dialogSource).toContain('@cancel.prevent="close"');
    expect(editorSource).toContain('class="dialog-error" role="alert"');
  });

  it("supports quick drafts and governed Excel-column batch creation", () => {
    expect(source).toContain("批量粘贴");
    expect(source).toContain("saveBatchDrafts");
    expect(source).toContain("Promise.allSettled");
    expect(editorSource).toContain("快速新增实体");
    expect(editorSource).toContain("主别名：");
    expect(editorSource).toContain("form.enabled = false");
    expect(batchSource).toContain("仅导入首列");
    expect(batchSource).toContain("保存为停用草稿");
    expect(batchSource).toContain("<ConsoleDialog");
  });

  it("provides reduced-motion and desktop window layout boundaries", () => {
    expect(refreshButtonSource).toContain("prefers-reduced-motion: reduce");
    expect(source).toContain("@media (max-width: 1120px)");
  });
});
