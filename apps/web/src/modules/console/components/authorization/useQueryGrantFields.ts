import { computed, ref, watch, type Ref } from "vue";
import { parseDateValue } from "@/components/ui/calendar";

const dayOptions = [7, 30, 90].map(days => ({ value: String(days), label: `自保存起 ${days} 天` }));
const commonReasons = ["日常业务查询", "经营报表分析", "业务数据核对", "异常问题排查", "审计检查"];

export function useQueryGrantFields(subjectType: Ref<"DEPARTMENT" | "USER">, extraReasons: string[] = []) {
  const reason = ref("");
  const customReason = ref("");
  const reasonOptions = [
    ...[...commonReasons, ...extraReasons].map(label => ({ value: label, label })),
    { value: "other", label: "其他原因" },
  ];
  const grantReason = computed(() => reason.value === "other" ? customReason.value.trim() : reason.value.trim());
  const until = ref("");
  const validity = ref("");
  const validityOptions = computed(() => [
    ...(subjectType.value === "DEPARTMENT" ? [{ value: "unlimited", label: "长期有效" }] : []),
    ...dayOptions, { value: "custom", label: "指定截止时间" },
  ]);
  const hasValidity = computed(() => validityOptions.value.some(option => option.value === validity.value)
    && (validity.value !== "custom" || Boolean(until.value.trim())));

  function resetValidity() {
    validity.value = subjectType.value === "DEPARTMENT" ? "unlimited" : "";
    until.value = "";
  }
  watch(subjectType, resetValidity, { immediate: true });

  function resolveExpiry(): { validUntil: string | null } | { error: string } {
    if (!hasValidity.value) return { error: "请选择授权有效期。" };
    if (validity.value === "unlimited") return { validUntil: null };
    const now = Date.now();
    if (validity.value !== "custom") {
      return { validUntil: new Date(now + Number(validity.value) * 86_400_000).toISOString() };
    }
    const value = until.value.trim().replace(" ", "T");
    const date = new Date(value);
    if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value) || !parseDateValue(value)
      || date.getHours() !== Number(value.slice(11, 13))) {
      return { error: "请选择有效的本地日期和时间。" };
    }
    if (date.getTime() <= now) return { error: "截止时间必须晚于当前时间。" };
    return { validUntil: date.toISOString() };
  }
  return { reason, customReason, reasonOptions, grantReason, until, validity, validityOptions, hasValidity, resetValidity, resolveExpiry };
}
