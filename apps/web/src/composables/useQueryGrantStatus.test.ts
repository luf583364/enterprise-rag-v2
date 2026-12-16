import { effectScope, nextTick, ref } from "vue";
import { expect, it, vi } from "vitest";
import { useQueryGrantStatus } from "./useQueryGrantStatus";

it("shows only active grants in their time window and updates at each boundary", async () => {
  vi.useFakeTimers();
  const scope = effectScope();
  try {
    const department = { subject_type: "DEPARTMENT", status: "ACTIVE", valid_from: null, valid_until: null } as const;
    const user = { ...department, subject_type: "USER" } as const;
    const grants = ref([
      department, { ...department, status: "INACTIVE" as const }, { ...department, status: "REVOKED" as const },
      user, { ...user, valid_until: "invalid" },
      { ...user, valid_from: new Date(Date.now() + 1000).toISOString(), valid_until: new Date(Date.now() + 3000).toISOString() },
    ]);
    const { activeGrants, statusName } = scope.run(() => useQueryGrantStatus(grants))!;
    expect(grants.value.map(statusName)).toEqual(["已启用", "已停用", "已撤销", "期限异常", "期限异常", "尚未生效"]);
    expect(activeGrants.value).toEqual([department]);
    vi.advanceTimersByTime(1000);
    expect(activeGrants.value).toHaveLength(2);
    vi.advanceTimersByTime(2000);
    expect(activeGrants.value).toEqual([department]);
    grants.value = [];
    await nextTick();
    expect(activeGrants.value).toHaveLength(0);
  } finally {
    scope.stop();
    vi.useRealTimers();
  }
});
