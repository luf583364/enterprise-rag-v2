import { createSSRApp } from "vue";
import { renderToString } from "@vue/server-renderer";
import { expect, it, vi } from "vitest";
import DataServiceRelationshipExample from "./DataServiceRelationshipExample.vue";
import { demoCatalog } from "../data/dataServiceDemo";

it("关系图仅使用独立示例，所有关联待确认且不请求真实服务", async () => {
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  try {
    const html = await renderToString(createSSRApp(DataServiceRelationshipExample));
    expect(html).toContain("演示数据");
    expect(html).toContain("不表示真实数据流转");
    expect(fetch).not.toHaveBeenCalled();
    const entityIds = new Set(demoCatalog.entities.map(item => item.id));
    for (const mapping of demoCatalog.mappings) {
      expect(mapping.status).toBe("review");
      expect(entityIds.has(mapping.entityId)).toBe(true);
      expect(entityIds.has(mapping.targetEntityId)).toBe(true);
    }
  } finally { vi.unstubAllGlobals(); }
});
