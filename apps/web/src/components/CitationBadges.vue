<script setup lang="ts">
import { computed, ref } from "vue";
import SourceCapsule, { type SourceCapsuleKind } from "@/components/SourceCapsule.vue";
import { citationSourceTitle, citationWebUrl, groupCitationSources, type SourceCitation } from "@/utils/citationSources";

const props = defineProps<{
  citations: SourceCitation[];
  dataAsOf?: string | null;
  periodLabel?: string | null;
  metricLabels?: string[];
  limit?: number;
}>();
const emit = defineEmits<{
  openSource: [citation: SourceCitation];
  previewSource: [citation: SourceCitation | null];
}>();
const expanded = ref(false);
function kindFor(citation: SourceCitation): SourceCapsuleKind {
  if (["analytics", "analytics_snapshot", "db_row"].includes(citation.source_type)) return "data";
  if (citation.source_type === "public_web") return "web";
  const extension = "file_name" in citation ? citation.file_name?.split(".").pop()?.toLowerCase() : "";
  if (extension === "pdf") return "pdf";
  if (["doc", "docx"].includes(extension ?? "")) return "word";
  if (["xls", "xlsx", "csv"].includes(extension ?? "")) return "sheet";
  if (["png", "jpg", "jpeg", "gif", "webp", "bmp"].includes(extension ?? "")) return "image";
  return "document";
}
const capsules = computed(() => {
  const businessDescription = [props.periodLabel, props.dataAsOf ? `数据截止：${props.dataAsOf}` : ""].filter(Boolean).join(" · ");
  const sources = groupCitationSources(props.citations).map(group => {
    const citation = group.items[0];
    const kind = kindFor(citation);
    const url = citationWebUrl(citation);
    const pages = [...new Set(group.items.flatMap(item => "page" in item && item.page ? [item.page] : []))];
    const label = kind === "data"
      ? ("source_label_key" in citation ? citationSourceTitle(citation) : citation.source_type === "analytics_snapshot" ? "已验证分析数据" : "业务数据")
      : group.title;
    const description = kind === "web" ? (url ? new URL(url).hostname : "网页链接不可用")
      : kind === "data" ? businessDescription
      : [pages.length ? `第 ${pages.join('、')} 页` : "", `${group.items.length} 条引用`].filter(Boolean).join(" · ");
    return { key: group.key, label, kind, description, url, citation, disabled: kind === "web" && !url };
  });
  if (!sources.some(source => source.kind === "data")) return sources;
  return [...sources, ...[...new Set(props.metricLabels ?? [])].map(label => ({
    key: `metric:${label}`, label, kind: "metric" as const, description: businessDescription,
    url: null, citation: null, disabled: false,
  }))];
});
const visibleLimit = computed(() => props.limit ?? 2);
const visible = computed(() => expanded.value ? capsules.value : capsules.value.slice(0, visibleLimit.value));
</script>

<template>
  <div v-if="capsules.length" class="citation-badges" aria-label="引用来源">
    <SourceCapsule
      v-for="item in visible" :key="item.key" :label="item.label" :kind="item.kind"
      :description="item.description" :href="item.url" :disabled="item.disabled"
      @activate="item.citation && emit('openSource', item.citation)"
      @preview="emit('previewSource', $event ? item.citation : null)"
    />
    <SourceCapsule
      v-if="capsules.length > visibleLimit" :label="expanded ? '收起' : `+${capsules.length - visibleLimit}`"
      class="capsule-toggle" :class="{ 'is-expanded': expanded }"
      :description="expanded ? '收起其余来源与依据' : '展开其余来源与依据'" :aria-expanded="expanded"
      @activate="expanded = !expanded"
    />
  </div>
</template>

<style scoped>
.citation-badges { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; min-width: 0; margin-top: 9px; }
</style>
