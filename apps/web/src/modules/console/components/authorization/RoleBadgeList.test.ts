import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import RoleBadgeList from "./RoleBadgeList.vue";

describe("RoleBadgeList", () => {
  it("separates effective multi-role badges from inactive assignment states", async () => {
    const html = await renderToString(h(RoleBadgeList, {
      roles: [
        { key: "analyst", name: "分析人员", type: "BUILTIN" },
        { key: "sales_ops", name: "销售运营", type: "CUSTOM" },
      ],
      assignments: [{
        assignment_id: "assignment-3",
        user_id: "user-1",
        role: {
          id: "role-3",
          key: "future",
          name: "未来角色",
          type: "CUSTOM",
          status: "ACTIVE",
          protected: false,
        },
        valid_from: "2027-01-01T00:00:00Z",
        valid_until: null,
        assigned_by: "admin-1",
        reason: "下期生效",
        created_at: "2026-08-25T00:00:00Z",
        updated_at: "2026-08-25T00:00:00Z",
        effective: false,
      }],
    }));

    expect(html).toContain("分析人员");
    expect(html).toContain("销售运营");
    expect(html).toContain("未来角色 · 未生效");
  });

  it("fails closed visibly when no effective role exists", async () => {
    const html = await renderToString(h(RoleBadgeList, { roles: [] }));
    expect(html).toContain("无有效角色 · 默认拒绝");
  });
});
