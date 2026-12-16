<script setup lang="ts">
import ConsoleDialog from "../components/ConsoleDialog.vue";
/* eslint-disable vue/html-closing-bracket-newline, vue/html-indent -- Prettier owns Vue template formatting. */
import { computed, onMounted, ref } from "vue";
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardPaste,
  History,
  Pencil,
  Plus,
  RotateCcw,
  ShieldCheck,
  UploadCloud,
  X,
} from "@lucide/vue";

import type {
  CreateEntityRequest,
  EntityDraft,
  EntityRegistryBindingOption,
  EntityRegistryBindingSource,
  EntityRegistryOverview,
  EntityRegistryRelease,
  EntityRegistryValidationResult,
  UpdateEntityRequest,
} from "@shared/entity-registry";

import {
  activateEntityRegistryRelease,
  createEntityDraft,
  getEntityRegistryOverview,
  listEntityRegistryBindingOptions,
  listEntityRegistryBindingSources,
  listEntityDrafts,
  listEntityRegistryReleases,
  publishEntityRegistry,
  updateEntityDraft,
  validateEntityRegistry,
} from "@/modules/console/api/entityRegistry";
import { ConsoleApiError, type PageState } from "@/modules/console/api/types";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import EntityBatchImportDialog from "@/modules/console/components/entity-registry/EntityBatchImportDialog.vue";
import EntityDraftEditor from "@/modules/console/components/entity-registry/EntityDraftEditor.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

const overview = ref<EntityRegistryOverview | null>(null);
const drafts = ref<EntityDraft[]>([]);
const releases = ref<EntityRegistryRelease[]>([]);
const bindingOptions = ref<EntityRegistryBindingOption[]>([]);
const bindingSources = ref<EntityRegistryBindingSource[]>([]);
const pageState = ref<PageState>("loading");
const busyAction = ref<"" | "save" | "bulk-save" | "validate" | "publish" | "rollback">("");
const errorMessage = ref("");
const noticeMessage = ref("");
const editorOpen = ref(false);
const batchOpen = ref(false);
const editorDraft = ref<EntityDraft | null>(null);
const historyOpen = ref(false);
const publishConfirmOpen = ref(false);
const rollbackTarget = ref<EntityRegistryRelease | null>(null);
const rollbackReason = ref("");

const runtime = computed(() => overview.value?.runtime_state ?? null);
const validation = computed(() => overview.value?.preview.validation ?? null);
const blockers = computed(() => validation.value?.blocking_issues ?? []);
const enabledDraftCount = computed(() => drafts.value.filter((draft) => draft.enabled).length);
const entityTypes = computed(() =>
  Array.from(new Set(drafts.value.map((draft) => draft.entity_type))).sort((left, right) =>
    left.localeCompare(right, "zh-CN"),
  ),
);
const canPublish = computed(() =>
  Boolean(drafts.value.length && validation.value?.valid && !busyAction.value
    && !overview.value?.preview.changed_association_ids?.length),
);

onMounted(() => {
  void loadPage();
});

async function loadPage(): Promise<void> {
  pageState.value = "loading";
  errorMessage.value = "";
  try {
    const [nextOverview, nextDrafts, nextReleases, nextBindingOptions, nextBindingSources] = await Promise.all([
      getEntityRegistryOverview(),
      listEntityDrafts(),
      listEntityRegistryReleases(),
      listEntityRegistryBindingOptions(),
      listEntityRegistryBindingSources(),
    ]);
    overview.value = nextOverview;
    drafts.value = nextDrafts;
    releases.value = nextReleases;
    bindingOptions.value = nextBindingOptions;
    bindingSources.value = nextBindingSources;
    pageState.value = "ready";
  } catch (caught) {
    pageState.value =
      caught instanceof ConsoleApiError && caught.kind === "permission-denied"
        ? "permission-denied"
        : "error";
    errorMessage.value = messageFor(caught, "加载实体字典失败。");
  }
}

function openCreate(): void {
  editorDraft.value = null;
  editorOpen.value = true;
  clearMessages();
}

function openBatchCreate(): void {
  batchOpen.value = true;
  clearMessages();
}

function openEdit(draft: EntityDraft): void {
  editorDraft.value = draft;
  editorOpen.value = true;
  clearMessages();
}

async function saveDraft(payload: CreateEntityRequest | UpdateEntityRequest): Promise<void> {
  busyAction.value = "save";
  errorMessage.value = "";
  try {
    if ("entity_id" in payload) {
      await createEntityDraft(payload);
      noticeMessage.value = "实体草稿已创建；发布前仍需通过确定性校验。";
    } else if (editorDraft.value) {
      await updateEntityDraft(editorDraft.value.entity_id, payload);
      noticeMessage.value = "实体草稿已更新；运行时版本尚未改变。";
    }
    editorOpen.value = false;
    await refreshData();
  } catch (caught) {
    errorMessage.value = messageFor(caught, "保存实体草稿失败。");
  } finally {
    busyAction.value = "";
  }
}

async function saveBatchDrafts(payloads: CreateEntityRequest[]): Promise<void> {
  busyAction.value = "bulk-save";
  clearMessages();
  const failures: string[] = [];
  let created = 0;

  try {
    for (let index = 0; index < payloads.length; index += 8) {
      const batch = payloads.slice(index, index + 8);
      const results = await Promise.allSettled(batch.map((payload) => createEntityDraft(payload)));
      results.forEach((result, resultIndex) => {
        if (result.status === "fulfilled") {
          created += 1;
        } else {
          failures.push(batch[resultIndex]?.canonical_name ?? "未知实体");
        }
      });
    }

    batchOpen.value = false;
    await refreshData();
    if (created) {
      noticeMessage.value = `已创建 ${created} 个停用草稿；补充绑定并校验后再发布。`;
    }
    if (failures.length) {
      const preview = failures.slice(0, 4).join("、");
      errorMessage.value = `${failures.length} 个草稿创建失败：${preview}${failures.length > 4 ? " 等" : ""}。成功项已保留，请勿整批重复提交。`;
    }
  } catch (caught) {
    errorMessage.value = messageFor(caught, "批量创建实体草稿失败。");
  } finally {
    busyAction.value = "";
  }
}

async function runValidation(): Promise<void> {
  busyAction.value = "validate";
  errorMessage.value = "";
  try {
    const result = await validateEntityRegistry();
    setValidation(result);
    noticeMessage.value = result.valid
      ? "确定性校验通过，可以进入发布确认。"
      : `校验完成：发现 ${result.blocking_issues.length} 个发布阻断项。`;
  } catch (caught) {
    errorMessage.value = messageFor(caught, "校验实体字典失败。");
  } finally {
    busyAction.value = "";
  }
}

function openPublishConfirmation(): void {
  if (!canPublish.value) return;
  publishConfirmOpen.value = true;
  clearMessages();
}

async function confirmPublish(): Promise<void> {
  if (!overview.value || !canPublish.value) return;
  busyAction.value = "publish";
  errorMessage.value = "";
  try {
    const result = await publishEntityRegistry({
      idempotency_key: newIdempotencyKey(),
      expected_draft_revisions: Object.fromEntries(
        drafts.value.map((draft) => [draft.entity_id, draft.revision]),
      ),
      expected_active_release_id: overview.value.runtime_state?.active_release_id ?? null,
      expected_association_revisions: overview.value.preview.association_revisions ?? {},
    });
    publishConfirmOpen.value = false;
    noticeMessage.value = `实体字典版本 v${result.release.release_version} 已发布并激活。`;
    await refreshData();
  } catch (caught) {
    errorMessage.value = messageFor(caught, "发布实体字典失败。");
  } finally {
    busyAction.value = "";
  }
}

function openRollback(release: EntityRegistryRelease): void {
  rollbackTarget.value = release;
  rollbackReason.value = "";
  clearMessages();
}

async function confirmRollback(): Promise<void> {
  if (!rollbackTarget.value || !runtime.value || !rollbackReason.value.trim()) return;
  busyAction.value = "rollback";
  errorMessage.value = "";
  try {
    const targetVersion = rollbackTarget.value.release_version;
    await activateEntityRegistryRelease(rollbackTarget.value.release_id, {
      expected_active_release_id: runtime.value.active_release_id,
      reason: rollbackReason.value.trim(),
    });
    historyOpen.value = false;
    rollbackTarget.value = null;
    rollbackReason.value = "";
    noticeMessage.value = `已激活历史版本 v${targetVersion}，发布快照与审计记录均保留。`;
    await refreshData();
  } catch (caught) {
    errorMessage.value = messageFor(caught, "激活历史版本失败。");
  } finally {
    busyAction.value = "";
  }
}

async function refreshData(): Promise<void> {
  const [nextOverview, nextDrafts, nextReleases, nextBindingOptions] = await Promise.all([
    getEntityRegistryOverview(),
    listEntityDrafts(),
    listEntityRegistryReleases(),
    listEntityRegistryBindingOptions(),
  ]);
  overview.value = nextOverview;
  drafts.value = nextDrafts;
  releases.value = nextReleases;
  bindingOptions.value = nextBindingOptions;
  pageState.value = "ready";
}

function setValidation(result: EntityRegistryValidationResult): void {
  if (!overview.value) return;
  overview.value = {
    ...overview.value,
    preview: { ...overview.value.preview, validation: result },
  };
}

function clearMessages(): void {
  errorMessage.value = "";
  noticeMessage.value = "";
}

function messageFor(caught: unknown, fallback: string): string {
  return caught instanceof Error ? caught.message : fallback;
}

function newIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return `entity-registry-ui:${crypto.randomUUID()}`;
  }
  return `entity-registry-ui:${Date.now()}`;
}

function formatDate(value: string | null | undefined): string {
  if (!value) return "-";
  return new Intl.DateTimeFormat("zh-CN", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}
</script>

<template>
  <div class="dict-page">
    <ConsolePageHeader title="数据字典 · 实体治理">
      <template #actions>
        <button class="ghost" type="button" :disabled="pageState !== 'ready' || Boolean(busyAction)" @click="historyOpen = true">
          <History :size="16" />发布历史
        </button>
        <ConsoleRefreshButton :loading="pageState === 'loading'" @refresh="loadPage" />
        <button
          type="button"
          class="ghost"
          :disabled="pageState !== 'ready'"
          @click="openBatchCreate"
        >
          <ClipboardPaste :size="15" />批量粘贴
        </button>
        <button type="button" class="primary" :disabled="pageState !== 'ready'" @click="openCreate">
          <Plus :size="15" />快速新增
        </button>
      </template>
    </ConsolePageHeader>

    <section v-if="pageState === 'loading'" class="state-panel" role="status" aria-live="polite">
      正在加载实体字典、校验状态与发布历史…
    </section>
    <section v-else-if="pageState === 'permission-denied'" class="state-panel error" role="alert">
      <ShieldCheck :size="24" />
      <strong>需要管理员权限</strong>
      <span>{{ errorMessage || "当前账号不能维护实体字典。" }}</span>
    </section>
    <section v-else-if="pageState === 'error'" class="state-panel error" role="alert">
      <AlertTriangle :size="24" />
      <strong>实体字典接口不可用</strong>
      <span>{{ errorMessage }}</span>
      <ConsoleRefreshButton label="重试" @refresh="loadPage" />
    </section>

    <template v-else-if="overview">
      <p v-if="overview?.preview.changed_association_ids?.length" class="notice" role="status">
        还有 {{ overview.preview.changed_association_ids.length }} 项关联变更，
        请到 <a href="/admin/data-services">数据服务的关联管理</a> 核对后统一发布。
      </p>
      <p v-if="noticeMessage" class="notice" role="status" aria-live="polite">
        <CheckCircle2 :size="16" />{{ noticeMessage }}
        <button type="button" aria-label="关闭成功提示" @click="noticeMessage = ''">
          <X :size="14" />
        </button>
      </p>
      <p v-if="errorMessage" class="error-banner" role="alert">
        <AlertTriangle :size="16" />{{ errorMessage }}
        <button type="button" aria-label="关闭错误提示" @click="errorMessage = ''">
          <X :size="14" />
        </button>
      </p>

      <p v-if="!bindingOptions.length" class="boundary-note" role="status">
        暂无可用的逻辑字段，新增草稿暂不能启用。
      </p>

      <section class="metrics" aria-label="实体字典状态概览">
        <article>
          <span>活动版本</span
          ><strong>{{ runtime ? `v${runtime.active_release_version}` : "未发布" }}</strong
          ><small>{{ runtime ? formatDate(runtime.updated_at) : "沿用既有配置" }}</small>
        </article>
        <article>
          <span>草稿实体</span><strong>{{ drafts.length }}</strong
          ><small>{{ enabledDraftCount }} 个计划启用</small>
        </article>
        <article :class="{ warning: blockers.length }">
          <span>发布阻断</span><strong>{{ blockers.length }}</strong
          ><small>{{ validation?.valid ? "校验通过" : "待处理" }}</small>
        </article>
        <article>
          <span>历史版本</span><strong>{{ releases.length }}</strong
          >
        </article>
      </section>

      <div class="workspace-grid">
        <section class="panel drafts-panel" aria-labelledby="entity-drafts-title">
          <header class="panel-head">
            <div>
              <h2 id="entity-drafts-title">实体草稿</h2>
            </div>
            <span>{{ drafts.length }} 项</span>
          </header>
          <div v-if="!drafts.length" class="empty-state">
            <strong>还没有实体草稿</strong>
            <span>草稿发布后生效。</span>
            <div class="empty-actions">
              <button type="button" class="ghost" @click="openBatchCreate">
                <ClipboardPaste :size="15" />从 Excel 批量粘贴
              </button>
              <button type="button" class="primary" @click="openCreate">
                <Plus :size="15" />快速新增
              </button>
            </div>
          </div>
          <div v-else class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>实体</th>
                  <th>类型 / 别名</th>
                  <th>逻辑绑定</th>
                  <th>状态</th>
                  <th class="actions">操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="draft in drafts" :key="draft.entity_id">
                  <td>
                    <strong>{{ draft.canonical_name }}</strong
                    ><small class="mono">{{ draft.entity_id }} · r{{ draft.revision }}</small>
                  </td>
                  <td>
                    <span>{{ draft.entity_type }}</span
                    ><small>{{
                      draft.aliases.map((alias) => alias.value).join("、") || "无别名"
                    }}</small>
                  </td>
                  <td>
                    <span>{{ draft.source_bindings.length }} 条</span
                    ><small>{{
                      draft.source_bindings.map((binding) => binding.source_id).join("、") ||
                      "未绑定"
                    }}</small>
                  </td>
                  <td>
                    <StatusBadge :tone="draft.enabled ? 'success' : 'neutral'">
                      {{ draft.enabled ? "计划启用" : "已停用" }}
                    </StatusBadge>
                  </td>
                  <td class="actions">
                    <button
                      type="button"
                      class="icon-button"
                      :aria-label="`编辑 ${draft.canonical_name}`"
                      @click="openEdit(draft)"
                    >
                      <Pencil :size="15" />
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <section class="panel validation-panel" aria-labelledby="validation-title">
          <header class="panel-head">
            <div>
              <h2 id="validation-title">发布校验</h2>
            </div>
            <StatusBadge :tone="validation?.valid ? 'success' : 'danger'">
              {{ validation?.valid ? "可发布" : "已阻断" }}
            </StatusBadge>
          </header>
          <div class="change-summary">
            <span
              >新增 <strong>{{ overview.preview.added_entity_ids.length }}</strong></span
            >
            <span
              >变更 <strong>{{ overview.preview.changed_entity_ids.length }}</strong></span
            >
            <span
              >移除 <strong>{{ overview.preview.removed_entity_ids.length }}</strong></span
            >
          </div>
          <ul v-if="!validation?.valid" class="issue-list" aria-label="发布阻断项">
            <li v-for="issue in blockers" :key="`${issue.path}:${issue.code}`">
              <AlertTriangle :size="15" />
              <div>
                <strong>{{ issue.message }}</strong
                ><code>{{ issue.code }} · {{ issue.path }}</code>
              </div>
            </li>
          </ul>
          <footer>
            <button
              type="button"
              class="ghost"
              :disabled="Boolean(busyAction)"
              @click="runValidation"
            >
              <ShieldCheck :size="15" />{{ busyAction === "validate" ? "校验中…" : "重新校验" }}
            </button>
            <button
              type="button"
              class="primary"
              data-testid="open-publish"
              :disabled="!canPublish"
              :title="canPublish ? '进入发布确认' : '请先处理发布阻断项'"
              @click="openPublishConfirmation"
            >
              <UploadCloud :size="15" />发布版本
            </button>
          </footer>
        </section>
      </div>

      <ConsoleDialog v-if="historyOpen && !rollbackTarget" title="发布历史" size="drawer" @close="historyOpen = false">
        <div v-if="!releases.length" class="empty-state compact">
          <span>尚无发布版本。</span>
        </div>
        <div v-else class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>版本</th>
                <th>内容版本</th>
                <th>实体</th>
                <th>发布时间 / 发布人</th>
                <th>说明</th>
                <th class="actions">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="release in [...releases].reverse()" :key="release.release_id">
                <td>
                  <strong>v{{ release.release_version }}</strong
                  ><StatusBadge
                    v-if="runtime?.active_release_id === release.release_id"
                    tone="success"
                  >
                    当前
                  </StatusBadge>
                </td>
                <td class="mono clipped" :title="release.entity_content_version">
                  {{ release.entity_content_version }}
                </td>
                <td>{{ release.entities.length }}</td>
                <td>
                  <span>{{ formatDate(release.published_at) }}</span
                  ><small>{{ release.published_by }}</small>
                </td>
                <td>{{ release.change_summary }}</td>
                <td class="actions">
                  <button
                    type="button"
                    class="rollback"
                    :disabled="
                      !runtime || runtime.active_release_id === release.release_id || Boolean(busyAction)
                    "
                    :aria-label="`激活历史版本 v${release.release_version}`"
                    @click="openRollback(release)"
                  >
                    <RotateCcw :size="14" />激活
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </ConsoleDialog>
    </template>

    <EntityDraftEditor
      v-if="editorOpen"
      :draft="editorDraft"
      :saving="busyAction === 'save'"
      :error="errorMessage"
      :entity-types="entityTypes"
      :binding-options="bindingOptions"
      :binding-sources="bindingSources"
      @close="editorOpen = false"
      @save="saveDraft"
    />

    <EntityBatchImportDialog
      v-if="batchOpen"
      :saving="busyAction === 'bulk-save'"
      :error="errorMessage"
      :entity-types="entityTypes"
      @close="batchOpen = false"
      @save="saveBatchDrafts"
    />

    <ConsoleDialog
v-if="publishConfirmOpen" title="确认发布实体字典？" close-label="关闭发布确认"
      :busy="Boolean(busyAction)" @close="publishConfirmOpen = false">
      <section class="confirm-dialog">
        <p>将发布 {{ drafts.length }} 个实体草稿，新请求将使用新版本。</p>
        <p v-if="errorMessage" class="dialog-error" role="alert">{{ errorMessage }}</p>
        <dl>
          <div>
            <dt>当前活动版本</dt>
            <dd>{{ runtime ? `v${runtime.active_release_version}` : "无" }}</dd>
          </div>
          <div>
            <dt>变更摘要</dt>
            <dd>
              新增 {{ overview?.preview.added_entity_ids.length }} / 变更
              {{ overview?.preview.changed_entity_ids.length }} / 移除
              {{ overview?.preview.removed_entity_ids.length }}
            </dd>
          </div>
        </dl>
      </section>
      <template #footer>
          <button type="button" class="ghost" :disabled="Boolean(busyAction)" @click="publishConfirmOpen = false">取消</button
          ><button
            type="button"
            class="primary"
            data-testid="confirm-publish"
            :disabled="busyAction === 'publish'"
            @click="confirmPublish"
          >
            {{ busyAction === "publish" ? "正在发布…" : "确认发布" }}
          </button>
      </template>
    </ConsoleDialog>

    <ConsoleDialog
v-if="rollbackTarget" :title="`激活历史版本 v${rollbackTarget.release_version}`"
      :busy="Boolean(busyAction)" @close="rollbackTarget = null">
      <form id="activate-release" class="confirm-dialog" @submit.prevent="confirmRollback">
        <p>新请求将切换到此版本，当前和历史快照均会保留。</p>
        <p v-if="errorMessage" class="dialog-error" role="alert">{{ errorMessage }}</p>
        <label
          ><span>激活原因（进入审计）</span
          ><textarea
            v-model="rollbackReason"
            maxlength="256"
            rows="3"
            placeholder="说明为什么需要激活该历史版本"
          />
        </label>
      </form>
      <template #footer>
          <button type="button" class="ghost" :disabled="Boolean(busyAction)" @click="rollbackTarget = null">取消</button
          ><button
            type="submit"
            class="primary"
            form="activate-release"
            data-testid="confirm-rollback"
            :disabled="!rollbackReason.trim() || busyAction === 'rollback'"
          >
            {{ busyAction === "rollback" ? "正在切换…" : "确认激活" }}
          </button>
      </template>
    </ConsoleDialog>
  </div>
</template>

<style scoped>
.dict-page {
  display: grid;
  gap: var(--console-section-gap);
}
.primary,
.ghost,
.rollback {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  min-height: 36px;
  padding: 0 14px;
  border-radius: 8px;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}
.primary {
  border: 0;
  background: var(--console-primary);
  color: var(--c-on-brand);
}
.ghost,
.rollback {
  border: var(--border-width) solid var(--console-border);
  background: var(--c-surface);
  color: var(--console-text-secondary);
}
.primary:disabled,
.ghost:disabled,
.rollback:disabled {
  opacity: 0.42;
}
.state-panel {
  display: grid;
  gap: 10px;
  place-items: center;
  min-height: 420px;
  padding: 30px;
  text-align: center;
  color: var(--console-text-secondary);
  border: var(--border-width) solid var(--console-border);
  border-radius: var(--console-card-radius);
  background: var(--console-card-bg);
}
.state-panel.error {
  color: var(--console-danger);
}
.notice,
.error-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0;
  padding: 10px 12px;
  border-radius: 8px;
  font-size: var(--text-caption);
}
.notice {
  color: var(--console-success);
  background: var(--console-success-soft);
}
.error-banner {
  color: var(--console-danger);
  background: var(--console-danger-soft);
}
.notice button,
.error-banner button {
  display: grid;
  place-items: center;
  margin-left: auto;
  border: 0;
  background: transparent;
  color: currentColor;
}
.boundary-note {
  margin: 0;
  padding: 13px 15px;
  border: 1px solid rgba(var(--c-brand-rgb), 0.15);
  border-radius: 10px;
  color: var(--console-primary-ink);
  background: var(--console-primary-soft);
}
.metrics {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}
.metrics article {
  display: grid;
  gap: 4px;
  min-height: 96px;
  padding: 16px 17px;
  border: var(--border-width) solid var(--console-border);
  border-radius: 10px;
  background: var(--console-card-bg);
  box-shadow: var(--console-card-shadow-soft);
}
.metrics span,
.metrics small {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}
.metrics strong {
  color: var(--console-text-primary);
  font-size: 23px;
}
.metrics .warning strong {
  color: var(--console-danger);
}
.workspace-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.65fr) minmax(310px, 0.72fr);
  gap: 14px;
  align-items: start;
}
.panel {
  overflow: hidden;
  border: var(--border-width) solid var(--console-border);
  border-radius: var(--console-card-radius);
  background: var(--console-card-bg);
  box-shadow: var(--console-card-shadow-soft);
}
.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  min-height: 65px;
  padding: 14px 16px;
  border-bottom: var(--border-width) solid var(--console-border);
}
.panel-head h2 {
  margin: 3px 0 0;
  color: var(--console-text-primary);
  font-size: 17px;
}
.panel-head > span {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}
.table-wrap {
  overflow: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
}
th {
  padding: 10px 13px;
  color: var(--console-text-muted);
  background: var(--c-surface-2);
  font-size: var(--text-caption);
  text-align: left;
  letter-spacing: 0.04em;
  white-space: nowrap;
}
td {
  padding: 12px 13px;
  color: var(--console-text-secondary);
  border-top: var(--border-width) solid var(--console-border);
  font-size: var(--text-caption);
  vertical-align: top;
}
td strong {
  display: block;
  color: var(--console-text-primary);
}
td small {
  display: block;
  margin-top: 3px;
  color: var(--console-text-muted);
}
tbody tr:hover td {
  background: var(--c-surface-soft);
}
.actions {
  text-align: right;
  white-space: nowrap;
}
.mono {
  font-family: var(--font-mono);
  word-break: break-all;
}
.clipped {
  max-width: 210px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.icon-button {
  display: inline-grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: var(--console-text-secondary);
}
.icon-button:hover {
  border-color: var(--console-border);
  color: var(--console-primary-ink);
}
.empty-state {
  display: grid;
  gap: 8px;
  place-items: center;
  min-height: 250px;
  padding: 28px;
  text-align: center;
  color: var(--console-text-secondary);
}
.empty-state strong {
  color: var(--console-text-primary);
}
.empty-state.compact {
  min-height: 120px;
}
.empty-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
}
.validation-panel {
  padding-bottom: 14px;
}
.change-summary {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  border-bottom: var(--border-width) solid var(--console-border);
}
.change-summary span {
  padding: 13px 10px;
  text-align: center;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}
.change-summary span + span {
  border-left: var(--border-width) solid var(--console-border);
}
.change-summary strong {
  display: block;
  margin-top: 3px;
  color: var(--console-text-primary);
  font-size: var(--text-section);
}
.issue-list {
  display: grid;
  gap: 8px;
  max-height: 300px;
  overflow: auto;
  margin: 0;
  padding: 13px;
  list-style: none;
}
.issue-list li {
  display: flex;
  gap: 8px;
  padding: 10px;
  color: var(--console-danger);
  background: var(--console-danger-soft);
  border-radius: 8px;
}
.issue-list svg {
  flex: none;
  margin-top: 2px;
}
.issue-list div {
  display: grid;
  gap: 3px;
}
.issue-list strong {
  font-size: var(--text-caption);
  line-height: 1.5;
}
.issue-list code {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
  word-break: break-all;
}
.validation-panel > footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding: 13px 14px 0;
}
.releases-panel .panel-head > svg {
  color: var(--console-text-muted);
}
.releases-panel td:first-child {
  display: flex;
  align-items: center;
  gap: 8px;
}
.rollback {
  min-height: 30px;
  padding: 0 10px;
}
.confirm-dialog { display:grid; gap:16px; }
.confirm-dialog > p {
  margin: 0;
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
  line-height: 1.7;
}
.confirm-dialog > .dialog-error {
  padding: 10px 12px;
  border-radius: 8px;
  color: var(--console-danger);
  background: var(--console-danger-soft);
}
.confirm-dialog dl {
  display: grid;
  grid-template-columns: 1fr 1fr;
  margin: 0;
  border: var(--border-width) solid var(--console-border);
  border-radius: 9px;
}
.confirm-dialog dl div {
  padding: 11px;
}
.confirm-dialog dl div + div {
  border-left: var(--border-width) solid var(--console-border);
}
.confirm-dialog dt {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}
.confirm-dialog dd {
  margin: 4px 0 0;
  color: var(--console-text-primary);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}
.confirm-dialog label {
  display: grid;
  gap: 7px;
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}
.confirm-dialog textarea {
  width: 100%;
  resize: vertical;
}
@media (max-width: 1120px) {
  .metrics {
    grid-template-columns: repeat(2, 1fr);
  }
  .workspace-grid {
    grid-template-columns: 1fr;
  }
}
</style>
