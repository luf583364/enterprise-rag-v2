<script setup lang="ts">
import { BarChart3, LineChart, Sparkles } from "@lucide/vue";

const emit = defineEmits<{ select: [question: string] }>();

const RECOMMENDED_QUESTIONS = [
  "本月销售额是多少？",
  "本月订单数是多少？",
  "查看最近12个月销售额趋势",
  "本月销售额同比如何？",
  "本月销售额环比如何？",
  "销售额 Top 10 客户有哪些？",
] as const;

const icons = [Sparkles, BarChart3, LineChart, LineChart, LineChart, BarChart3];
</script>

<template>
  <section class="empty-state" aria-labelledby="analytics-empty-title">
    <div class="empty-state__mark"><Sparkles :size="26" /></div>
    <p class="empty-state__eyebrow">DESCRIPTIVE ANALYTICS</p>
    <h2 id="analytics-empty-title">从一个业务问题开始</h2>
    <p class="empty-state__intro">
      查询当前受治理数据源中的已发生事实。金额、趋势、排名和占比均由后端确定性计算。
    </p>
    <div class="empty-state__questions" aria-label="推荐问题">
      <button
        v-for="(question, index) in RECOMMENDED_QUESTIONS"
        :key="question"
        type="button"
        @click="emit('select', question)"
      >
        <component :is="icons[index]" :size="17" />
        <span>{{ question }}</span>
      </button>
    </div>
  </section>
</template>

<style scoped>
.empty-state {
  display: grid;
  justify-items: center;
  width: 100%;
  border: 1px solid var(--c-border);
  border-radius: 18px;
  background:
    radial-gradient(circle at 50% 0%, rgba(var(--c-brand-rgb), 0.12), transparent 42%),
    var(--c-surface-soft);
  padding: clamp(28px, 5vw, 58px) clamp(18px, 4vw, 48px);
  text-align: center;
}

.empty-state__mark {
  display: grid;
  place-items: center;
  width: 52px;
  height: 52px;
  border-radius: 15px;
  background: var(--c-brand);
  color: var(--c-on-brand);
  box-shadow: 0 12px 28px rgba(var(--c-brand-rgb), 0.2);
}

.empty-state__eyebrow {
  margin: 18px 0 0;
  color: var(--c-brand-link);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.11em;
}

h2 {
  margin: 6px 0 0;
  color: var(--c-text);
  font-size: clamp(22px, 3vw, 30px);
}

.empty-state__intro {
  max-width: 590px;
  margin: 9px 0 0;
  color: var(--c-text-sub);
}

.empty-state__questions {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  width: min(100%, 760px);
  margin-top: 28px;
}

.empty-state__questions button {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 48px;
  border: 1px solid var(--c-border);
  border-radius: 12px;
  background: color-mix(in srgb, var(--c-surface) 78%, transparent);
  color: var(--c-text);
  padding: 11px 14px;
  text-align: left;
}

.empty-state__questions button svg {
  flex: none;
  color: var(--c-brand-link);
}

.empty-state__questions button:hover {
  border-color: rgba(var(--c-brand-rgb), 0.38);
  background: var(--c-surface);
  box-shadow: var(--panel-shadow-soft);
  transform: translateY(-1px);
}

@media (max-width: 640px) {
  .empty-state__questions {
    grid-template-columns: 1fr;
  }
}
</style>
