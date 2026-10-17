<script setup lang="ts">
import { computed } from "vue";
import type { OperationReviewV1, QualityCheckStatus } from "@shared";

import StatusBadge from "@/modules/console/components/StatusBadge.vue";

const props = defineProps<{ review: OperationReviewV1 }>();

const verdictLabels = {
  pass: "检查通过",
  review: "需要复核",
  blocked: "存在阻断",
  not_assessable: "暂不可评估",
} as const;

const verdictTone = computed(() => {
  if (props.review.quality.verdict === "pass") return "success" as const;
  if (props.review.quality.verdict === "blocked") return "danger" as const;
  return "warning" as const;
});

function statusLabel(value: QualityCheckStatus): string {
  return { pass: "通过", warning: "需复核", fail: "失败", not_recorded: "不适用/未记录" }[value];
}
</script>

<template>
  <section class="quality-layout" aria-live="polite">
    <div class="quality-main">
      <header class="quality-header">
        <div>
          <span class="eyebrow">GROUNDED ANSWER REVIEW</span>
          <h2>答案质量复核</h2>
          <p>基于回答摘要、Evidence、Citation、审计和五层记录进行确定性检查。</p>
        </div>
        <StatusBadge :tone="verdictTone">{{ verdictLabels[review.quality.verdict] }}</StatusBadge>
      </header>

      <blockquote>{{ review.query.answer_preview || "未记录回答摘要。" }}</blockquote>

      <div class="check-grid">
        <article v-for="check in review.quality.checks" :key="check.check_id" :class="check.status">
          <div><strong>{{ check.label }}</strong><span>{{ statusLabel(check.status) }}</span></div>
          <p>{{ check.detail }}</p>
        </article>
      </div>
    </div>

    <aside class="quality-evidence">
      <div class="evidence-title">
        <div><h3>证据与引用</h3><p>{{ review.quality.evidence_count }} 条证据 · {{ review.quality.citation_count }} 个引用</p></div>
        <StatusBadge v-if="review.quality.linked_bad_case" tone="warning">已关联 Bad Case</StatusBadge>
      </div>

      <article v-for="item in review.quality.evidence" :key="item.citation_id" class="evidence-item">
        <div><strong>{{ item.file_name || item.source_type }}</strong><code>{{ item.citation_id }}</code></div>
        <p>{{ item.preview_text || "无可展示证据摘要。" }}</p>
        <small>第 {{ item.page ?? "-" }} 页 · score {{ item.score?.toFixed(3) ?? "-" }}</small>
      </article>
      <div v-if="!review.quality.evidence.length" class="empty-evidence">该请求没有可展示的 Evidence 记录。</div>

      <div v-if="review.quality.linked_bad_case" class="badcase-link">
        <span>关联问题闭环</span>
        <strong>{{ review.quality.linked_bad_case.label || review.quality.linked_bad_case.case_id }}</strong>
        <code>{{ review.quality.linked_bad_case.status }}</code>
      </div>
    </aside>
  </section>
</template>

<style scoped>
.quality-layout { display: grid; grid-template-columns: minmax(0, 1.65fr) minmax(310px, .75fr); gap: var(--console-section-gap); }
.quality-main, .quality-evidence { padding: 24px; background: var(--console-card-bg); border: 1px solid var(--console-border); border-radius: var(--console-card-radius); box-shadow: var(--console-card-shadow-soft); }
.quality-header, .evidence-title, .evidence-item > div { display: flex; align-items: flex-start; justify-content: space-between; gap: 18px; }
.eyebrow { color: var(--console-primary-ink); font-size: var(--text-caption); font-weight: var(--weight-semibold); letter-spacing: .12em; }
h2 { margin: 7px 0 6px; font-size: var(--text-title); } h3 { margin: 0; font-size: 17px; }
p { margin: 0; color: var(--console-text-secondary); }
blockquote { margin: 22px 0; padding: 17px 18px; color: var(--console-text-primary); background: var(--console-primary-soft); border: 0; border-left: 4px solid var(--console-primary); border-radius: 0 10px 10px 0; font-size: 15px; line-height: 1.65; }
.check-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.check-grid article { padding: 14px; border: 1px solid var(--console-border); border-radius: 10px; }
.check-grid article.pass { border-left: 4px solid var(--console-success); }
.check-grid article.warning, .check-grid article.not_recorded { border-left: 4px solid var(--console-warning); }
.check-grid article.fail { border-left: 4px solid var(--console-danger); }
.check-grid article > div { display: flex; justify-content: space-between; gap: 12px; }
.check-grid span { color: var(--console-text-muted); font-size: var(--text-caption); }
.check-grid p { margin-top: 7px; font-size: var(--text-caption); line-height: 1.5; }
.evidence-title { margin-bottom: 14px; }.evidence-title p { margin-top: 4px; font-size: var(--text-caption); }
.evidence-item { padding: 13px 0; border-top: 1px solid var(--console-border); }
.evidence-item strong { font-size: var(--text-label); }.evidence-item code, .badcase-link code { color: var(--console-primary-ink); font-family: var(--font-mono); font-size: var(--text-caption); }
.evidence-item p { margin-top: 7px; font-size: var(--text-caption); line-height: 1.55; }
.evidence-item small { display: block; margin-top: 8px; color: var(--console-text-muted); }
.empty-evidence { padding: 30px 14px; color: var(--console-text-muted); background: var(--console-surface-subtle); border-radius: 9px; text-align: center; }
.badcase-link { display: grid; gap: 4px; margin-top: 14px; padding: 13px; background: var(--console-warning-soft); border-radius: 9px; }.badcase-link span { color: var(--console-text-muted); font-size: var(--text-caption); }
@media (max-width: 1100px) { .quality-layout { grid-template-columns: 1fr; } }
@media (max-width: 700px) { .check-grid { grid-template-columns: 1fr; } }
</style>
