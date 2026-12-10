<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { Search, X } from "@lucide/vue";
import {
  knowledgeRetrievalPreviewApi,
  RetrievalPreviewError,
  type ComparedPreviewHit,
  type RetrievalPreviewHit,
  type RetrievalPreviewIndex,
  type RetrievalPreviewResult,
} from "@/api/knowledgeRetrievalPreview";
import "@/styles/floatingDrawer.css";

const props = defineProps<{ kbId: string; kbName: string }>();
const trigger = ref<HTMLButtonElement>();
const drawer = ref<HTMLDialogElement>();
const input = ref<HTMLInputElement>();
const visible = ref(false);
const loading = ref(false);
const searching = ref(false);
const index = ref<RetrievalPreviewIndex | null>(null);
const result = ref<RetrievalPreviewResult | null>(null);
const showLexical = ref(false);
const hits = computed(() =>
  result.value?.method === "hybrid" && showLexical.value ? result.value.lexical_hits : (result.value?.hits ?? []),
);
const retrievalMethod = computed(() => {
  if (!result.value) return "—";
  if (result.value.method !== "hybrid" || showLexical.value) return "本地词法检索";
  return result.value.rerank_status === "applied" ? "混合检索 · 本地重排" : "混合检索 · 未重排";
});

function isComparedHit(hit: RetrievalPreviewHit): hit is ComparedPreviewHit {
  return "vector_rank" in hit;
}

function passage(hit: RetrievalPreviewHit): string {
  return hit.focus_text ?? hit.preview_text ?? "";
}
const query = ref("");
const error = ref("");
let pending: AbortController | undefined;

function message(problem: unknown): string {
  if (problem instanceof RetrievalPreviewError) {
    if (problem.code === "KB_RETRIEVAL_PREVIEW_EGRESS_DENIED") return "测试问题未通过向量服务的发送校验。";
    if (problem.status === 401) return "登录状态已失效，请重新登录后再试。";
    if (problem.status === 403) return "当前账号未通过此知识库的查询权限校验。";
    if (problem.status === 404) return "当前后端未加载试检索接口，请核对运行版本。";
  }
  const code = problem instanceof RetrievalPreviewError ? problem.code : "";
  switch (code) {
    case "KB_RETRIEVAL_PREVIEW_CHANGED": return "发布版本已变化。请重新读取索引后再检索。";
    case "KB_RETRIEVAL_PREVIEW_INDEX_UNAVAILABLE": return "当前发布索引不可用。请先在知识库详情核对发布状态。";
    case "KB_RETRIEVAL_PREVIEW_COMPARISON_UNAVAILABLE": return "当前发布索引或账号暂不支持混合对照，可以继续使用本地词法。";
    case "KB_RETRIEVAL_PREVIEW_EMBEDDING_UNAVAILABLE": return "向量服务未能完成请求。请检查索引绑定的模型服务，或使用本地词法。";
    case "KB_RETRIEVAL_PREVIEW_BUSY": return "试检索正在处理其他请求，请稍后再试。";
    case "KB_RETRIEVAL_PREVIEW_TIMEOUT": return "检索超时，请稍后重试。";
    default: return "暂时无法试检索，请稍后重试。";
  }
}

async function loadIndex(): Promise<void> {
  const controller = new AbortController();
  pending?.abort();
  pending = controller;
  loading.value = true;
  index.value = null;
  error.value = "";
  try {
    const response = await knowledgeRetrievalPreviewApi.index(props.kbId, controller.signal);
    if (controller.signal.aborted) return;
    if (response.schema_version !== "knowledge-retrieval-preview-index.v1") throw new Error("invalid index");
    visible.value = true;
    index.value = response;
  } catch (problem) {
    if (controller.signal.aborted) return;
    const disabled = problem instanceof RetrievalPreviewError &&
      problem.code === "feature disabled: FF_V2_KB_RETRIEVAL_PREVIEW_V1";
    visible.value = !disabled;
    error.value = message(problem);
  } finally {
    if (pending === controller) {
      pending = undefined;
      loading.value = false;
    }
  }
}

async function open(): Promise<void> {
  drawer.value?.showModal();
  await nextTick();
  input.value?.focus();
  if (!index.value) await loadIndex();
}

async function search(comparisonRef?: string): Promise<void> {
  const text = query.value.trim();
  if (!index.value || !text || searching.value) return;
  const release = index.value.release_id;
  const controller = new AbortController();
  pending = controller;
  searching.value = true;
  clearResults();
  error.value = "";
  try {
    const response = await knowledgeRetrievalPreviewApi.search(props.kbId, text, release, controller.signal, comparisonRef);
    if (controller.signal.aborted) return;
    if (response.index.release_id !== release ||
        (comparisonRef
          ? response.method !== "hybrid" || response.schema_version !== "knowledge-retrieval-preview-result.v2" ||
            response.index.comparison?.ref !== comparisonRef
          : response.method !== "local_lexical" || response.schema_version !== "knowledge-retrieval-preview-result.v1")) {
      throw new Error("invalid retrieval result");
    }
    index.value = response.index;
    result.value = response;
  } catch (problem) {
    if (controller.signal.aborted) return;
    if (problem instanceof RetrievalPreviewError &&
        (problem.status === 409 || problem.code === "KB_RETRIEVAL_PREVIEW_DENIED")) {
      index.value = null;
    }
    error.value = message(problem);
  } finally {
    if (pending === controller) {
      pending = undefined;
      searching.value = false;
    }
  }
}

function clearResults(): void {
  result.value = null;
  showLexical.value = false;
}

function closed(): void {
  pending?.abort();
  pending = undefined;
  loading.value = false;
  searching.value = false;
  query.value = "";
  clearResults();
  error.value = "";
  trigger.value?.focus();
}

onMounted(() => void loadIndex());
onBeforeUnmount(() => pending?.abort());
</script>

<template>
  <button v-if="visible" ref="trigger" type="button" class="retrieval-preview-trigger" @click="open">
    <Search :size="15" aria-hidden="true" />试检索
  </button>
  <Teleport to="body">
    <dialog
      ref="drawer"
      class="workspace-drawer retrieval-preview"
      aria-labelledby="knowledge-retrieval-preview-title"
      @close="closed"
    >
      <header class="workspace-drawer-header">
        <div>
          <h2 id="knowledge-retrieval-preview-title">试检索</h2>
          <p class="preview-context">{{ kbName }} · 仅检索此知识库</p>
        </div>
        <button type="button" class="workspace-drawer-close" aria-label="关闭试检索" @click="drawer?.close()">
          <X :size="17" aria-hidden="true" />
        </button>
      </header>

      <form class="preview-search" @submit.prevent="search()">
        <label for="knowledge-retrieval-preview-query">测试问题</label>
        <div class="preview-input-row">
          <input
            id="knowledge-retrieval-preview-query"
            ref="input"
            v-model="query"
            type="text"
            maxlength="500"
            placeholder="输入想在此知识库验证的问题"
            :readonly="searching"
            @input="clearResults"
          >
          <button type="submit" class="preview-run" :disabled="!index || !query.trim() || searching">
            <Search :size="15" aria-hidden="true" />{{ searching ? "检索中…" : index?.comparison ? "词法检索" : "检索" }}
          </button>
          <button
            v-if="index?.comparison"
            type="button"
            class="preview-run preview-run-compare"
            :disabled="!query.trim() || searching"
            aria-describedby="preview-comparison-note"
            @click="search(index.comparison.ref)"
          >混合对照</button>
        </div>
        <p v-if="index?.comparison" id="preview-comparison-note" class="preview-context">
          点击混合对照会将测试问题发送至 {{ index.comparison.service_host }}。
        </p>
        <dl class="preview-facts">
          <div><dt>当前索引</dt><dd>{{ index ? `v${index.index_version} · 已发布` : "—" }}</dd></div>
          <div><dt>向量模型</dt><dd>{{ index ? (index.embedding_model || "未记录") : "—" }}</dd></div>
          <div><dt>实际检索方式</dt><dd>{{ retrievalMethod }}</dd></div>
        </dl>
      </form>

      <section class="preview-results" aria-label="命中原文" :aria-busy="searching || loading" aria-live="polite">
        <div class="preview-results-head">
          <h3>命中原文</h3>
          <span v-if="result">{{ hits.length }} 条片段</span>
        </div>
        <div v-if="result?.method === 'hybrid'" class="preview-comparison" role="group" aria-label="结果对照">
          <button type="button" class="preview-text-button" :aria-pressed="!showLexical" @click="showLexical = false">
            混合结果 · {{ result.hits.length }}
          </button>
          <button type="button" class="preview-text-button" :aria-pressed="showLexical" @click="showLexical = true">
            本地词法 · {{ result.lexical_hits.length }}
          </button>
        </div>
        <p v-if="result?.method === 'hybrid' && !showLexical && result.rerank_status === 'failed'" class="preview-context" role="status">
          本地重排未完成。当前显示混合召回结果。
        </p>
        <p v-if="loading" class="preview-status">正在读取当前索引…</p>
        <p v-else-if="searching" class="preview-status">正在检索当前发布索引…</p>
        <div v-else-if="error" class="preview-status" role="alert">
          {{ error }}
          <button v-if="!index" type="button" class="preview-text-button" @click="loadIndex">重新读取索引</button>
        </div>
        <p v-else-if="!result" class="preview-status">输入问题后查看命中的原文片段。</p>
        <p v-else-if="!hits.length" class="preview-status">当前索引未找到匹配片段。可以试试原文中的关键词。</p>
        <ol v-else>
          <li v-for="(hit, ordinal) in hits" :key="hit.citation_id">
            <div class="preview-source">
              <span class="preview-ordinal" aria-hidden="true">{{ ordinal + 1 }}</span>
              <div>
                <strong>{{ hit.file_name || "来源文档" }}</strong>
                <small v-if="hit.page != null">第 {{ hit.page }} 页</small>
                <small v-else-if="hit.source_span?.startsWith('pages:')">
                  第 {{ hit.source_span.slice(6) }} 页
                </small>
              </div>
            </div>
            <blockquote>{{ passage(hit) }}</blockquote>
            <details v-if="hit.preview_text && passage(hit) !== hit.preview_text.trim()" class="preview-hit-details">
              <summary>查看原文片段</summary>
              <blockquote class="preview-full-passage">{{ hit.preview_text }}</blockquote>
            </details>
            <details v-if="isComparedHit(hit)" class="preview-hit-details">
              <summary>{{ hit.lexical_rank && hit.vector_rank ? "词法和向量均命中" : hit.vector_rank ? "向量命中" : "词法命中" }}</summary>
              <p v-if="hit.lexical_rank">词法第 {{ hit.lexical_rank }} 位 · {{ hit.lexical_score?.toFixed(3) }}</p>
              <p v-if="hit.vector_rank">向量第 {{ hit.vector_rank }} 位 · {{ hit.vector_score?.toFixed(3) }}</p>
            </details>
          </li>
        </ol>
      </section>
      <footer class="preview-footer">试检索使用当前库的已发布索引。</footer>
    </dialog>
  </Teleport>
</template>

<style scoped>
.retrieval-preview-trigger,
.preview-run {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  padding: 0 14px;
  min-height: 36px;
  border: var(--border-width) solid var(--c-border-strong);
  border-radius: var(--r-sm);
  background: var(--c-surface);
  color: var(--c-brand-link);
  font: inherit;
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
  white-space: nowrap;
  cursor: pointer;
}
.retrieval-preview-trigger:hover { background: var(--c-brand-soft); }
.retrieval-preview { width: min(604px, calc(100vw - 48px)); height: auto; max-width: none; max-height: none; left: auto; margin: 0 0 0 auto; color: var(--c-text); }
.retrieval-preview:not([open]) { display: none; }
.retrieval-preview::backdrop { background: var(--overlay-mask); }
.retrieval-preview .workspace-drawer-header { padding: 19px 24px 17px; }
.retrieval-preview h2, .retrieval-preview h3, .retrieval-preview p, .retrieval-preview dl, .retrieval-preview dd { margin: 0; }
.retrieval-preview h2 { font-size: 20px; line-height: 1.35; }
.retrieval-preview .preview-context { margin-top: 5px; color: var(--c-text-sub); font-size: 13px; }
.preview-search { padding: 22px 24px 20px; border-bottom: 1px solid var(--c-border); flex: none; }
.preview-search label { display: block; margin-bottom: 8px; font-size: 13px; font-weight: var(--weight-semibold); }
.preview-input-row { display: flex; gap: 8px; }
.preview-input-row input { flex: 1; min-width: 0; height: 40px; font-size: 14px; }
.preview-run { min-height: 40px; border-color: transparent; border-radius: var(--r-md); background: var(--c-brand); color: var(--c-on-brand); }
.preview-run-compare { border-color: var(--c-border-strong); background: var(--c-surface); color: var(--c-brand-link); }
.preview-run:disabled { opacity: .56; cursor: not-allowed; }
.preview-facts { display: grid; grid-template-columns: .95fr 1fr 1.2fr; padding: 13px 0; border: 1px solid var(--c-border); border-radius: var(--r-md); background: var(--c-surface-soft); }
.retrieval-preview .preview-facts { margin-top: 16px; }
.preview-facts div { padding: 0 13px; min-width: 0; }
.preview-facts div + div { border-left: 1px solid var(--c-border); }
.preview-facts dt, .preview-source small { color: var(--c-text-sub); font-size: 12px; }
.retrieval-preview dd { margin-top: 4px; font-size: 14px; font-weight: var(--weight-semibold); overflow-wrap: anywhere; }
.preview-results { padding: 20px 24px 12px; min-height: 0; flex: 1; overflow: auto; }
.preview-results-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; }
.preview-results-head h3 { font-size: 16px; }
.preview-results-head span, .preview-footer { font-size: 12px; color: var(--c-text-sub); }
.preview-status { padding: 14px 0; color: var(--c-text-sub); font-size: 14px; }
.preview-text-button { margin-left: 6px; padding: 2px; border: 0; background: transparent; color: var(--c-brand-link); font: inherit; cursor: pointer; }
.preview-comparison { display: flex; gap: 6px; margin-bottom: 12px; }
.preview-comparison button { margin: 0; padding: 6px 10px; border-radius: var(--r-sm); font-size: 13px; }
.preview-comparison button[aria-pressed="true"] { background: var(--c-brand-soft); font-weight: var(--weight-semibold); }
.preview-hit-details { margin: 8px 0 0 34px; color: var(--c-text-sub); font-size: 12px; }
.preview-hit-details summary { cursor: pointer; }
.preview-hit-details p { margin: 5px 0 0; }
.preview-results ol { list-style: none; margin: 0; padding: 0; }
.preview-results li { padding: 14px 0 17px; border-top: 1px solid var(--c-border); }
.preview-source { display: flex; align-items: flex-start; gap: 10px; font-size: 14px; overflow-wrap: anywhere; }
.preview-source small { display: block; margin-top: 4px; }
.preview-ordinal { display: grid; place-items: center; width: 24px; height: 24px; background: var(--c-brand-soft); color: var(--c-brand-deep); border-radius: var(--r-sm); font-size: 12px; font-weight: var(--weight-semibold); flex: none; }
.preview-results blockquote { margin: 11px 0 0 34px; padding-left: 12px; border-left: 2px solid var(--c-border); font-size: 14px; line-height: 1.75; white-space: pre-wrap; overflow-wrap: anywhere; }
.preview-results .preview-full-passage { margin-left: 0; }
.preview-footer { padding: 12px 24px; border-top: 1px solid var(--c-border); background: var(--c-surface-soft); flex: none; }
</style>
