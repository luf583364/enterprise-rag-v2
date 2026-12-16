import { computed, ref, watch, type Ref } from "vue";

interface GrantWindow {
  subject_type: "DEPARTMENT" | "USER" | "ORGANIZATION";
  status: "ACTIVE" | "INACTIVE" | "REVOKED";
  valid_from: string | null;
  valid_until: string | null;
}

// Display only. The server still resolves membership, policy and runtime access.
export function useQueryGrantStatus<T extends GrantWindow>(grants: Readonly<Ref<T[]>>) {
  const now = ref(Date.now());
  watch(grants, (list, _, onCleanup) => {
    const times = list.flatMap(g => [g.valid_from, g.valid_until])
      .map(value => value ? Date.parse(value) : NaN);
    let timer: ReturnType<typeof setTimeout>;
    function tick() {
      now.value = Date.now();
      const next = times.reduce((min, time) => time > now.value ? Math.min(time, min) : min, Infinity);
      if (Number.isFinite(next)) timer = setTimeout(tick, Math.min(next - now.value, 2_147_483_647));
    }
    tick();
    onCleanup(() => clearTimeout(timer));
  }, { immediate: true, deep: true });

  function statusName(grant: GrantWindow) {
    if (grant.status === "REVOKED") return "已撤销";
    if (grant.status !== "ACTIVE") return "已停用";
    if ((grant.subject_type === "USER" && !grant.valid_until)
      || (grant.valid_until && !Number.isFinite(Date.parse(grant.valid_until)))
      || (grant.valid_from && !Number.isFinite(Date.parse(grant.valid_from)))) return "期限异常";
    if (grant.valid_until && Date.parse(grant.valid_until) <= now.value) return "已到期";
    if (grant.valid_from && Date.parse(grant.valid_from) > now.value) return "尚未生效";
    return "已启用";
  }
  const activeGrants = computed(() => grants.value.filter(grant => statusName(grant) === "已启用"));
  return { activeGrants, statusName };
}
