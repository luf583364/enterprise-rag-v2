<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";

import ConsoleIcon from "@/modules/console/components/ConsoleIcon.vue";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";
import { getKnowledgeBaseRuntime, isConsoleApiError } from "@/modules/console/api";
import type {
  KnowledgeBaseDocumentState,
  KnowledgeBaseRuntimeHealth,
  KnowledgeBaseRuntimeItem,
  KnowledgeBaseRuntimeSnapshot,
  PageState,
} from "@/modules/console/api/types";
import { useAuthStore } from "@/stores/auth";
import { formatDateTime24 } from "@/utils/dateTime";

const router = useRouter();
const authStore = useAuthStore();
const pageState = ref<PageState>("loading");
const errorMessage = ref("");
const snapshot = ref<KnowledgeBaseRuntimeSnapshot | null>(null);
const selectedId = ref("");
const search = ref("");
const statusFilter = ref("all");
const documentSearch = ref("");
const documentStateFilter = ref("all");
const knowledgeBasePage = ref(1);
const knowledgeBasePageSize = ref(10);
const documentPage = ref(1);
const documentPageSize = ref(10);
const activeTab = ref("文档列表");
const tabs = ["文档列表", "索引版本"];
const canManageKnowledge = computed(() => authStore.hasCapability("knowledge.kb.manage"));

const knowledgeBases = computed(() => snapshot.value?.knowledgeBases ?? []);
const filteredKnowledgeBases = computed(() =>
  knowledgeBases.value.filter((kb) => {
    const matchesText = !search.value || kb.name.includes(search.value) || kb.kbId.includes(search.value);
    const matchesStatus = statusFilter.value === "all" || runtimeHealthGroup(kb.health) === statusFilter.value;
    return matchesText && matchesStatus;
  }),
);
const selected = computed<KnowledgeBaseRuntimeItem | null>(() =>
  knowledgeBases.value.find((kb) => kb.kbId === selectedId.value) ?? knowledgeBases.value[0] ?? null,
);
const knowledgeBasePageCount = computed(() => pageCount(filteredKnowledgeBases.value.length, knowledgeBasePageSize.value));
const pagedKnowledgeBases = computed(() => paginate(filteredKnowledgeBases.value, knowledgeBasePage.value, knowledgeBasePageSize.value));
const filteredDocuments = computed(() =>
  (selected.value?.documents ?? []).filter((doc) => {
    const matchesText = !documentSearch.value || doc.filename.includes(documentSearch.value) || doc.fileId.includes(documentSearch.value);
    const matchesState = documentStateFilter.value === "all" || doc.dataState === documentStateFilter.value;
    return matchesText && matchesState;
  }),
);
const documentPageCount = computed(() => pageCount(filteredDocuments.value.length, documentPageSize.value));
const pagedDocuments = computed(() => paginate(filteredDocuments.value, documentPage.value, documentPageSize.value));
const kpis = computed(() => {
  const values = snapshot.value?.kpis;
  return [
    { icon: "book", tone: "blue", label: "知识库总数", value: values?.totalKnowledgeBases ?? 0, sub: "后端注册表" },
    { icon: "gauge", tone: "success", label: "具备检索能力", value: values?.healthyKnowledgeBases ?? 0, sub: "至少部分可检索" },
    { icon: "user", tone: "info", label: "索引中", value: values?.indexingKnowledgeBases ?? 0, sub: "任务实时状态" },
    { icon: "file", tone: "danger", label: "需处理文档", value: values?.attentionDocuments ?? 0, sub: "失败、缺失或仅暂存" },
  ];
});
const activeCoverage = computed(() => {
  if (!selected.value?.fileCount) return 0;
  const retrievable = selected.value.documents.filter((doc) => doc.retrievable).length;
  return Math.round((retrievable / selected.value.fileCount) * 1000) / 10;
});
const activeIndex = computed(() => selected.value?.indexes.find((index) => index.status === "active") ?? null);

async function loadRuntime(): Promise<void> {
  pageState.value = "loading";
  errorMessage.value = "";
  try {
    const payload = await getKnowledgeBaseRuntime();
    snapshot.value = payload;
    if (!payload.knowledgeBases.some((kb) => kb.kbId === selectedId.value)) {
      selectedId.value = payload.knowledgeBases[0]?.kbId ?? "";
    }
    pageState.value = payload.knowledgeBases.length ? "ready" : "empty";
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : "知识库运行态加载失败。";
    pageState.value = isConsoleApiError(error) && error.kind === "permission-denied" ? "permission-denied" : "error";
  }
}

function healthLabel(status: KnowledgeBaseRuntimeHealth): string {
  return runtimeHealthGroup(status);
}

function runtimeHealthGroup(
  status: KnowledgeBaseRuntimeHealth,
): "可检索" | "处理中" | "部分可检索" | "待处理" {
  if (["ready", "healthy"].includes(status)) return "可检索";
  if (status === "indexing") return "处理中";
  if (["partial_ready", "stale"].includes(status)) return "部分可检索";
  return "待处理";
}

function healthTone(status: KnowledgeBaseRuntimeHealth): "success" | "info" | "warning" | "danger" | "neutral" {
  if (["ready", "healthy"].includes(status)) return "success";
  if (status === "indexing") return "info";
  if (["partial_ready", "stale", "staging_only", "needs_attention", "degraded", "empty"].includes(status)) return "warning";
  if (["no_vectors", "index_unavailable"].includes(status)) return "danger";
  return "neutral";
}

function stateLabel(state: KnowledgeBaseDocumentState): string {
  return {
    active: "活动可检索",
    staged_only: "仅暂存",
    multi_collection: "多集合存储",
    missing: "切片缺失",
    processing: "处理中",
    failed: "处理失败",
    index_unavailable: "索引不可用",
  }[state];
}

function stateTone(state: KnowledgeBaseDocumentState): "success" | "info" | "warning" | "danger" | "neutral" {
  if (state === "active") return "success";
  if (state === "processing") return "info";
  if (["failed", "index_unavailable"].includes(state)) return "danger";
  if (["staged_only", "missing"].includes(state)) return "warning";
  return "neutral";
}

function documentType(contentType: string, filename: string): string {
  const suffix = filename.split(".").pop()?.toUpperCase();
  if (suffix) return suffix;
  return contentType || "未知";
}

function formatTime(value: string | null): string {
  return formatDateTime24(value, "Asia/Shanghai", "暂无数据");
}

function goToKnowledgeManagement(): void {
  void router.push("/knowledge");
}

function pageCount(total: number, size: number): number {
  return Math.max(1, Math.ceil(total / size));
}

function paginate<T>(items: T[], page: number, size: number): T[] {
  const start = (page - 1) * size;
  return items.slice(start, start + size);
}

function pageNumbers(total: number, current: number): Array<number | "ellipsis"> {
  if (total <= 5) return Array.from({ length: total }, (_, index) => index + 1);
  const values = new Set([1, total, current - 1, current, current + 1]);
  const sorted = [...values].filter((page) => page >= 1 && page <= total).sort((a, b) => a - b);
  const result: Array<number | "ellipsis"> = [];
  sorted.forEach((page, index) => {
    if (index > 0 && page - sorted[index - 1] > 1) result.push("ellipsis");
    result.push(page);
  });
  return result;
}

function selectKnowledgeBase(kbId: string): void {
  selectedId.value = kbId;
  documentPage.value = 1;
}

watch([search, statusFilter, knowledgeBasePageSize], () => {
  knowledgeBasePage.value = 1;
});
watch(filteredKnowledgeBases, (items) => {
  if (items.length && !items.some((kb) => kb.kbId === selectedId.value)) {
    selectKnowledgeBase(items[0].kbId);
  }
});
watch([documentSearch, documentStateFilter, documentPageSize], () => {
  documentPage.value = 1;
});
watch(knowledgeBasePageCount, (total) => {
  knowledgeBasePage.value = Math.min(knowledgeBasePage.value, total);
});
watch(documentPageCount, (total) => {
  documentPage.value = Math.min(documentPage.value, total);
});

onMounted(loadRuntime);
</script>

<template>
  <div class="knowledge-health-page">
    <ConsolePageHeader crumb="系统治理 / 数据与知识" title="知识库运行健康">
      <template #actions>
        <button v-if="canManageKnowledge" type="button" class="primary" @click="goToKnowledgeManagement"><ConsoleIcon name="book" :size="15" /> 新建知识库</button>
        <button v-if="canManageKnowledge" type="button" class="ghost" @click="goToKnowledgeManagement"><ConsoleIcon name="upload" :size="15" /> 导入文档</button>
        <ConsoleRefreshButton v-if="pageState !== 'permission-denied'" :loading="pageState === 'loading'" @refresh="loadRuntime" />
      </template>
    </ConsolePageHeader>

    <section v-if="pageState === 'loading'" class="state-panel" role="status" aria-live="polite">正在读取知识库运行健康...</section>
    <section v-else-if="pageState === 'permission-denied'" class="state-panel permission-state" role="alert">
      <strong>无权查看知识库运行健康</strong>
      <span>此页面包含系统运行与索引信息，需要“查看运行控制台”权限。</span>
      <button type="button" class="ghost" @click="goToKnowledgeManagement">返回知识库</button>
    </section>
    <section v-else-if="pageState === 'error'" class="state-panel error-state" role="alert">
      <strong>知识库运行健康加载失败</strong>
      <span>{{ errorMessage }}</span>
      <ConsoleRefreshButton label="重试" @refresh="loadRuntime" />
    </section>
    <section v-else-if="pageState === 'empty'" class="state-panel">
      <strong>暂无知识库运行记录</strong>
      <span>创建知识库并导入文档后，这里会展示真实的检索可用情况。</span>
      <button v-if="canManageKnowledge" type="button" class="primary" @click="goToKnowledgeManagement">新建知识库</button>
    </section>

    <template v-else-if="snapshot && selected">
      <section class="kpis">
        <article v-for="item in kpis" :key="item.label" class="kpi" :class="`tone-${item.tone}`">
          <span class="kpi-ic"><ConsoleIcon :name="item.icon" :size="20" /></span>
          <div>
            <div class="kpi-label">{{ item.label }}</div>
            <div class="kpi-value">{{ item.value }}</div>
            <div class="kpi-sub neutral">{{ item.sub }}</div>
          </div>
        </article>
      </section>

      <div class="main-grid">
        <section class="panel list-panel">
          <div class="panel-title"><h3>知识库列表</h3></div>
          <div class="list-filters">
            <div class="search"><ConsoleIcon name="search" :size="15" /><input v-model="search" aria-label="搜索知识库" placeholder="搜索名称或 ID..."></div>
            <AppSelect
              v-model="statusFilter"
              :options="[
                { value: 'all', label: '全部状态' },
                { value: '可检索', label: '可检索' },
                { value: '处理中', label: '处理中' },
                { value: '部分可检索', label: '部分可检索' },
                { value: '待处理', label: '待处理' },
              ]"
              size="small"
              aria-label="知识库状态"
            />
          </div>
          <div class="kb-list">
            <button v-for="kb in pagedKnowledgeBases" :key="kb.kbId" type="button" class="kb-card" :class="{ active: kb.kbId === selectedId }" :aria-pressed="kb.kbId === selectedId" @click="selectKnowledgeBase(kb.kbId)">
              <div class="kb-card-head">
                <ConsoleIcon name="book" :size="16" /><strong>{{ kb.name }}</strong>
                <span class="kb-status" :class="healthTone(kb.health)">● {{ healthLabel(kb.health) }}</span>
              </div>
              <div class="kb-card-stats">
                <div><span>可用文档</span><b>{{ kb.documents.filter((doc) => doc.retrievable).length }} / {{ kb.fileCount }}</b></div>
                <div><span>处理中</span><b>{{ kb.processingFileCount }}</b></div>
                <div><span>需处理</span><b>{{ kb.attentionFileCount }}</b></div>
              </div>
            </button>
          </div>
          <div v-if="!filteredKnowledgeBases.length" class="inline-empty">没有符合筛选条件的真实知识库。</div>
          <footer class="list-foot panel-pagination">
            <span>共 {{ filteredKnowledgeBases.length }} 项</span>
            <div class="pager" aria-label="知识库分页">
              <button type="button" class="pg" :disabled="knowledgeBasePage === 1" aria-label="上一页" @click="knowledgeBasePage--">‹</button>
              <template v-for="(page, index) in pageNumbers(knowledgeBasePageCount, knowledgeBasePage)" :key="`${page}-${index}`">
                <span v-if="page === 'ellipsis'" class="ellipsis">…</span>
                <button v-else type="button" class="pg" :class="{ active: page === knowledgeBasePage }" :aria-current="page === knowledgeBasePage ? 'page' : undefined" @click="knowledgeBasePage = page">{{ page }}</button>
              </template>
              <button type="button" class="pg" :disabled="knowledgeBasePage === knowledgeBasePageCount" aria-label="下一页" @click="knowledgeBasePage++">›</button>
              <AppSelect
                v-model="knowledgeBasePageSize"
                :options="[{ value: 5, label: '5 条/页' }, { value: 10, label: '10 条/页' }]"
                size="small"
                aria-label="知识库每页条数"
              />
            </div>
          </footer>
        </section>

        <section v-if="filteredKnowledgeBases.length" class="panel detail-panel">
          <div class="detail-head">
            <div class="detail-title"><h2>{{ selected.name }}</h2><StatusBadge :tone="healthTone(selected.health)">{{ healthLabel(selected.health) }}</StatusBadge></div>
            <span class="kb-id">知识库 ID: {{ selected.kbId }}</span>
          </div>

            <aside class="health-card">
              <div class="health-stat"><span>可用文档覆盖率</span><div class="health-value">{{ activeCoverage }}%</div></div>
              <div class="health-facts">
                <div><span>可用文档</span><b>{{ selected.documents.filter((doc) => doc.retrievable).length }}</b></div>
                <div><span>文档总数</span><b>{{ selected.fileCount }}</b></div>
                <div><span>处理中</span><b>{{ selected.processingFileCount }}</b></div>
                <div><span>需处理</span><b>{{ selected.attentionFileCount }}</b></div>
              </div>
            </aside>

          <div class="detail-cols">
            <div class="detail-main">
              <div class="field"><span class="fl">运行说明</span><p>{{ selected.healthNote }}</p></div>
              <div class="meta-grid">
                <div>
                  <span>负责人</span>
                  <b :title="selected.ownerActorId || undefined">
                    {{ selected.ownerDisplayName || "历史数据（未记录创建人）" }}
                  </b>
                </div>
                <div><span>创建时间</span><b>{{ formatTime(selected.createdAt) }}</b></div>
                <div><span>更新时间</span><b>{{ formatTime(selected.updatedAt) }}</b></div>
              </div>
              <details class="technical-details">
                <summary>技术详情</summary>
                <div class="config-grid">
                  <div><span>活动 Chunk</span><b>{{ selected.activeChunkCount.toLocaleString() }}</b></div>
                  <div><span>物理存储 Chunk</span><b>{{ selected.storedChunkCount.toLocaleString() }}</b></div>
                  <div><span>唯一 Chunk</span><b>{{ selected.uniqueChunkCount.toLocaleString() }}</b></div>
                  <div><span>嵌入模型</span><b>{{ snapshot.embeddingModel || "未配置" }}</b></div>
                  <div><span>活动检索集合</span><b>{{ selected.activeCollection }}</b></div>
                  <div><span>索引版本</span><b>{{ activeIndex ? `v${activeIndex.version} · ${activeIndex.indexId}` : "Legacy（无活动版本记录）" }}</b></div>
                  <div><span>注册集合 / 暂存集合</span><b>{{ selected.registryCollection }} / {{ selected.stagingCollection }}</b></div>
                  <div><span>运行态数据源</span><b>{{ snapshot.persistenceBackend }}</b></div>
                  <div><span>快照时间</span><b>{{ formatTime(snapshot.generatedAt) }}</b></div>
                </div>
              </details>
            </div>


          </div>

          <div class="tabs" role="tablist" aria-label="知识库运行详情"><button v-for="tab in tabs" :key="tab" type="button" role="tab" :aria-selected="tab === activeTab" :class="{ active: tab === activeTab }" @click="activeTab = tab">{{ tab }}</button></div>

          <template v-if="activeTab === '文档列表'">
            <div class="doc-filters">
              <div class="search flex1"><ConsoleIcon name="search" :size="15" /><input v-model="documentSearch" aria-label="搜索文档" placeholder="搜索文档名称或文件 ID..."></div>
              <AppSelect
                v-model="documentStateFilter"
                :options="[
                  { value: 'all', label: '状态: 全部' },
                  { value: 'active', label: '活动可检索' },
                  { value: 'staged_only', label: '仅暂存' },
                  { value: 'multi_collection', label: '多集合' },
                  { value: 'missing', label: '切片缺失' },
                  { value: 'processing', label: '处理中' },
                  { value: 'failed', label: '失败' },
                  { value: 'index_unavailable', label: '索引不可用' },
                ]"
                size="small"
                aria-label="文档状态"
              />
            </div>
            <div class="table-scroll">
              <table>
                <thead><tr><th class="left">文档名</th><th class="left">任务状态</th><th class="left">数据状态</th><th>活动 / 存储 Chunk</th><th class="left">最后更新</th></tr></thead>
                <tbody>
                  <tr v-for="doc in pagedDocuments" :key="doc.fileId">
                    <td class="left"><span class="doc-name"><ConsoleIcon name="file" :size="14" /> {{ doc.filename }}</span><small class="row-id" :title="doc.fileId">{{ documentType(doc.contentType, doc.filename) }} · {{ doc.fileId }}</small></td>
                    <td class="left">{{ doc.status }} · {{ doc.progress }}%<small v-if="doc.error" class="error-text">{{ doc.error }}</small></td>
                    <td class="left"><StatusBadge :tone="stateTone(doc.dataState)">{{ stateLabel(doc.dataState) }}</StatusBadge></td>
                    <td class="num">{{ doc.activeChunkCount.toLocaleString() }} / {{ doc.storedChunkCount.toLocaleString() }}</td>
                    <td class="left muted nowrap">{{ formatTime(doc.updatedAt) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div v-if="!filteredDocuments.length" class="inline-empty">当前筛选下没有真实文档记录。</div>
            <footer class="list-foot">
              <span>共 {{ filteredDocuments.length }} 项</span>
              <div class="pager" aria-label="文档分页">
                <button type="button" class="pg" :disabled="documentPage === 1" aria-label="上一页" @click="documentPage--">‹</button>
                <template v-for="(page, index) in pageNumbers(documentPageCount, documentPage)" :key="`${page}-${index}`">
                  <span v-if="page === 'ellipsis'" class="ellipsis">…</span>
                  <button v-else type="button" class="pg" :class="{ active: page === documentPage }" :aria-current="page === documentPage ? 'page' : undefined" @click="documentPage = page">{{ page }}</button>
                </template>
                <button type="button" class="pg" :disabled="documentPage === documentPageCount" aria-label="下一页" @click="documentPage++">›</button>
                <AppSelect
                  v-model="documentPageSize"
                  :options="[
                    { value: 5, label: '5 条/页' },
                    { value: 10, label: '10 条/页' },
                    { value: 20, label: '20 条/页' },
                  ]"
                  size="small"
                  aria-label="文档每页条数"
                />
              </div>
            </footer>
          </template>

          <template v-else-if="activeTab === '索引版本'">
            <div v-if="selected.indexes.length" class="table-scroll">
              <table><thead><tr><th class="left">索引 ID</th><th>版本</th><th class="left">集合</th><th class="left">状态</th><th>登记 Chunk</th><th class="left">激活时间</th></tr></thead><tbody><tr v-for="index in selected.indexes" :key="index.indexId"><td class="left">{{ index.indexId }}</td><td>{{ index.version }}</td><td class="left">{{ index.collection }}</td><td class="left">{{ index.status }}</td><td>{{ index.chunkCount }}</td><td class="left">{{ formatTime(index.activatedAt) }}</td></tr></tbody></table>
            </div>
            <div v-else class="inline-empty">数据库中没有该知识库的索引版本记录，当前使用 Legacy 活动集合。</div>
          </template>
        </section>
      </div>
    </template>
  </div>
</template>

<style scoped>
.knowledge-health-page { min-width: 0; container-type: inline-size; }
button:focus-visible, summary:focus-visible { outline: 2px solid var(--console-primary); outline-offset: 2px; }
.doc-filters { display: grid; grid-template-columns: minmax(0, 1fr) 200px; }
.doc-filters .search { width: 100%; }
.panel { min-width: 0; background: var(--console-card-bg); border: 1px solid var(--console-border); border-radius: var(--console-card-radius); box-shadow: var(--console-card-shadow-soft); padding: 16px 18px; }
.state-panel { display: grid; gap: 10px; justify-items: start; padding: 28px; background: var(--console-card-bg); border: 1px solid var(--console-border); border-radius: var(--console-card-radius); color: var(--console-text-secondary); }
.permission-state { border-color: rgba(179, 116, 0, 0.28); }
.error-state { border-color: rgba(184, 66, 54, 0.28); }
.kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--console-section-gap); margin-bottom: var(--console-section-gap); }
.kpi { display: flex; gap: 12px; padding: 16px 18px; background: var(--console-card-bg); border: 1px solid var(--console-border); border-radius: var(--console-card-radius); box-shadow: var(--console-card-shadow-soft); }
.kpi-ic { display: grid; flex: none; place-items: center; width: 40px; height: 40px; border-radius: 12px; }
.tone-blue .kpi-ic { color: var(--console-primary-ink); background: var(--console-primary-soft); }.tone-success .kpi-ic { color: var(--console-success); background: var(--console-success-soft); }.tone-info .kpi-ic { color: var(--console-info); background: var(--console-info-soft); }.tone-danger .kpi-ic { color: var(--console-danger); background: var(--console-danger-soft); }
.kpi-label { color: var(--console-text-secondary); font-size: var(--text-label); }.kpi-value { margin: 6px 0 4px; color: var(--console-text-primary); font-size: 26px; font-weight: var(--weight-semibold); }.kpi-sub { font-size: var(--text-caption); }.kpi-sub.neutral { color: var(--console-text-muted); }
.main-grid { display: grid; grid-template-columns: 280px minmax(0, 1fr); gap: var(--console-section-gap); align-items: stretch; }.list-panel { display: flex; flex-direction: column; min-height: 0; }.detail-panel { display: flex; flex-direction: column; min-width: 0; min-height: 0; }.panel-title { margin-bottom: 14px; }.panel-title h3 { margin: 0; font-size: 17px; font-weight: var(--weight-semibold); }
.list-filters { flex-wrap: wrap; }
.list-filters { display: flex; }
.list-filters,.doc-filters { gap: 10px; margin-bottom: 14px; }.search { min-width: 0; display: flex; align-items: center; gap: 8px; flex: 1; height: 36px; padding: 0 10px; border: 1px solid var(--console-border-strong); border-radius: 8px; background: var(--c-surface); color: var(--console-text-muted); }.search:focus-within { border-color: var(--console-primary); box-shadow: 0 0 0 3px var(--console-primary-soft); }.search input { min-width: 0; width: 100%; flex: 1; border: 0; outline: none; background: transparent; color: var(--console-text-primary); font-size: var(--text-label); }.flex1 { flex: 1; }
.kb-list { display: grid; gap: 8px; }.kb-card { width: 100%; padding: 12px; text-align: left; background: var(--c-surface); border: 1px solid var(--console-border); border-radius: 11px; cursor: pointer; transition: transform .18s ease,border-color .18s ease,box-shadow .18s ease; }.kb-card:hover { border-color: rgba(var(--c-brand-rgb), .38); box-shadow: 0 12px 26px rgba(31,31,26,.09); }.kb-card.active { border-color: rgba(var(--c-brand-rgb), .55); background: var(--console-primary-soft); }.kb-card-head { display: flex; align-items: center; gap: 8px; color: var(--console-primary-ink); }.kb-card-head strong { min-width: 0; overflow-wrap: anywhere; color: var(--console-text-primary); font-size: var(--text-body); }.kb-status { flex: none; margin-left: auto; font-size: var(--text-caption); }.kb-status.success { color: var(--console-success); }.kb-status.info { color: var(--console-info); }.kb-status.warning { color: #b37400; }.kb-status.danger { color: var(--console-danger); }.kb-status.neutral { color: var(--console-text-muted); }
.kb-card-stats { display: grid; grid-template-columns: repeat(3,1fr); gap: 8px 12px; margin-top: 12px; }.kb-card-stats>div { display: grid; gap: 2px; }.kb-card-stats span { color: var(--console-text-muted); font-size: var(--text-caption); }.kb-card-stats b { color: var(--console-text-secondary); font-size: var(--text-label); font-weight: var(--weight-semibold); }.kb-tags { grid-column: 1/-1; }
.detail-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; padding-bottom: 14px; border-bottom: 1px solid var(--console-border); }.detail-title { display: flex; align-items: center; gap: 10px; }.detail-title h2 { margin: 0; font-size: 20px; font-weight: var(--weight-semibold); }.kb-id { color: var(--console-text-muted); font-size: var(--text-caption); }
.detail-cols { display: grid; grid-template-columns: minmax(0,1fr); gap: 20px; padding: 16px 0; border-bottom: 1px solid var(--console-border); }.field { margin-bottom: 14px; }.fl { display: block; margin-bottom: 6px; color: var(--console-text-muted); font-size: var(--text-caption); }.field p { margin: 0; color: var(--console-text-secondary); font-size: var(--text-label); line-height: 1.6; }.meta-grid { display: grid; grid-template-columns: repeat(3,1fr); gap: 14px; margin-bottom: 14px; }.meta-grid>div,.config-grid>div { display: grid; gap: 4px; min-width: 0; }.meta-grid span,.config-grid span { color: var(--console-text-muted); font-size: var(--text-caption); }.meta-grid b,.config-grid b { color: var(--console-text-primary); font-size: var(--text-label); font-weight: var(--weight-semibold); overflow-wrap: anywhere; }.config-grid { display: grid; grid-template-columns: repeat(2,1fr); gap: 14px; }.technical-details { padding-top: 12px; border-top: 1px solid var(--console-border); }.technical-details summary { color: var(--console-primary-ink); font-size: var(--text-label); font-weight: var(--weight-semibold); cursor: pointer; }.technical-details .config-grid { margin-top: 14px; }
.health-card { display: grid; grid-template-columns: 140px minmax(0, 1fr); align-items: center; gap: 16px; margin-top: 16px; padding: 14px; background: var(--c-surface-2); border: 1px solid var(--console-border); border-radius: 12px; }.health-head { display: flex; align-items: center; justify-content: space-between; color: var(--console-text-secondary); font-size: var(--text-label); font-weight: var(--weight-semibold); }.health-stat { margin: 0; }.health-stat>span { color: var(--console-text-muted); font-size: var(--text-caption); }.health-value { margin-top: 4px; color: var(--console-text-primary); font-size: var(--text-title); font-weight: var(--weight-semibold); }.health-facts { display: grid; grid-template-columns: repeat(4,minmax(0,1fr)); gap: 10px; }.health-facts div { display: grid; gap: 3px; padding: 8px; background: var(--c-surface); border-radius: 8px; }.health-facts span { color: var(--console-text-muted); font-size: var(--text-caption); }.health-facts b { font-size: var(--text-body); }
.tabs { display: flex; gap: 22px; margin: 16px 0 14px; border-bottom: 1px solid var(--console-border); }.tabs button { position: relative; padding: 0 0 12px; border: 0; background: transparent; color: var(--console-text-secondary); font-size: var(--text-body); font-weight: var(--weight-semibold); cursor: pointer; }.tabs button.active { color: var(--console-primary-ink); }.tabs button.active::after { content:""; position:absolute; left:0; right:0; bottom:-1px; height:2px; background:var(--console-primary); }
.table-scroll { overflow-x: auto; }table { min-width: 680px; width:100%; border-collapse:collapse; font-size: var(--text-label); }thead th { padding:11px 10px; color:var(--console-text-secondary); font-weight: var(--weight-semibold); text-align:right; white-space:nowrap; border-bottom:1px solid var(--console-border); }thead th.left { text-align:left; }tbody td { padding:12px 10px; text-align:right; border-bottom:1px solid var(--console-border); color:var(--console-text-primary); vertical-align:top; }tbody td.left { text-align:left; }tbody tr:hover td { background:var(--c-surface-2); }.num { font-variant-numeric:tabular-nums; }.muted { color:var(--console-text-secondary); }.nowrap { white-space:nowrap; }.doc-name { overflow-wrap: anywhere; display:inline-flex; align-items:center; gap:6px; color: var(--console-primary-ink); font-weight: var(--weight-semibold); }.row-id { white-space:nowrap; display:block; margin-top:4px; color:var(--console-text-muted); max-width:180px; overflow:hidden; text-overflow:ellipsis; }.error-text { display: block; margin-top: 6px; max-width:220px; color:var(--console-danger); word-break:break-word; }
.inline-empty { padding:24px; text-align:center; color:var(--console-text-muted); background:var(--c-surface-2); border-radius:10px; }.list-foot { display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; margin-top:14px; color:var(--console-text-secondary); font-size: var(--text-label); }.panel-pagination { margin-top:auto; padding-top:14px; }.pager { display:flex; align-items:center; gap:6px; }.pg { min-width:30px; height:30px; padding:0 8px; border:1px solid var(--console-border); border-radius:7px; background:var(--c-surface); color:var(--console-text-secondary); cursor:pointer; }.pg:hover:not(:disabled) { border-color:var(--console-primary); color: var(--console-primary-ink); }.pg.active { border-color:var(--console-primary); background:var(--console-primary-soft); color: var(--console-primary-ink); font-weight: var(--weight-semibold); }.pg:disabled { opacity:.42; cursor:not-allowed; }.ellipsis { display:inline-grid; place-items:center; min-width:22px; color:var(--console-text-muted); }
select { height:36px; padding:0 10px; border:1px solid var(--console-border-strong); border-radius:8px; background:var(--c-surface); color:var(--console-text-primary); font-size: var(--text-label); }.primary,.ghost { display:inline-flex; align-items:center; gap:6px; height:34px; padding:0 14px; border-radius:8px; font-size: var(--text-label); font-weight: var(--weight-semibold); cursor:pointer; }.primary { color: var(--c-on-brand); background:var(--console-primary); border:0; }.ghost { color:var(--console-text-secondary); background:var(--c-surface); border:1px solid var(--console-border-strong); }.ghost:disabled { opacity:.55; cursor:not-allowed; }
@container (max-width: 1000px) {
  .main-grid { grid-template-columns: 250px minmax(0, 1fr); }
  .health-card { grid-template-columns: 1fr; }
  .meta-grid { grid-template-columns: 1fr; }
  .kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@container (max-width: 740px) {
  .main-grid { grid-template-columns: 1fr; }
  .kb-list { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .list-filters > .search { flex-basis: 180px; }
  .panel-pagination { margin-top: 14px; }
  .doc-filters { grid-template-columns: 1fr; }
  .health-facts, .config-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@container (max-width: 450px) {
  .kb-list { grid-template-columns: 1fr; max-height: 320px; overflow-y: auto; }
  .kpi { padding: 12px; gap: 8px; }
  .kpi-ic { width: 28px; height: 28px; }
  .pager { flex-wrap: wrap; }
}
@media (prefers-reduced-motion:reduce){.kb-card{transition:none}.kb-card:hover{transform:none}}
</style>
