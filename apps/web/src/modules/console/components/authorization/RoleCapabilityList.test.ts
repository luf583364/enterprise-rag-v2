import { createSSRApp, effectScope, type ComputedRef, type Ref } from "vue";
import { renderToString } from "vue/server-renderer";
import { afterEach, describe, expect, it, vi } from "vitest";
import List from "./RoleCapabilityList.vue";
import type { CapabilityDefinition } from "@/types/authorization";
import type { CapabilityKey } from "@/types/identity";

vi.mock("vue", async load => ({ ...await load<typeof import("vue")>(), useSSRContext: () => ({ modules: new Set<string>() }) }));
interface State {
  search: Ref<string>; moduleFilter: Ref<string>; expanded: Ref<boolean>;
  filtered: ComputedRef<CapabilityDefinition[]>; displayed: ComputedRef<CapabilityDefinition[]>;
}
const scopes: ReturnType<typeof effectScope>[] = [];
const capabilities = Array.from({ length: 9 }, (_, index) => ({
  key: `capability.${index}` as CapabilityKey, name: `权限${index + 1}`, module: index < 7 ? "identity" : "system",
  description: index === 8 ? "最后一项的专有说明" : `真实能力说明${index + 1}`, risk_level: "LOW", builtin: true,
})) satisfies CapabilityDefinition[];
function setup(items = capabilities) {
  const scope = effectScope(); scopes.push(scope);
  const props = { capabilities: items };
  const state = scope.run(() => (List as unknown as { setup: (props: object, context: object) => State }).setup(props, { expose: vi.fn() }))!;
  return { state, render: () => renderToString(createSSRApp({ ...List, setup: () => state }, props)) };
}
afterEach(() => scopes.splice(0).forEach(scope => scope.stop()));

describe("assigned role capabilities", () => {
  it("previews six real permissions and expands without changing the source", async () => {
    const before = JSON.stringify(capabilities);
    const { state, render } = setup();
    expect(state.displayed.value).toEqual(capabilities.slice(0, 6));
    expect(await render()).toContain("查看全部 9 项");
    state.expanded.value = true;
    expect(state.displayed.value).toEqual(capabilities);
    expect(await render()).toContain("收起");
    state.expanded.value = false;
    expect(state.displayed.value).toHaveLength(6);
    expect(JSON.stringify(capabilities)).toBe(before);
  });
  it("searches all permissions, combines the module filter and retains conditions on collapse", () => {
    const { state } = setup();
    state.search.value = "专有说明";
    expect(state.displayed.value).toEqual([capabilities[8]]);
    state.moduleFilter.value = "identity";
    expect(state.filtered.value).toEqual([]);
    state.moduleFilter.value = "system";
    state.expanded.value = true;
    expect(state.displayed.value).toEqual([capabilities[8]]);
    state.expanded.value = false;
    expect(state.search.value).toBe("专有说明");
    expect(state.moduleFilter.value).toBe("system");
    state.search.value = ""; state.moduleFilter.value = "";
    expect(state.filtered.value).toHaveLength(9);
    expect(state.displayed.value).toHaveLength(6);
  });
  it("distinguishes no permissions from no matches and avoids redundant expand controls", async () => {
    expect(await setup([]).render()).toContain("该角色尚未配置权限能力");
    const short = setup(capabilities.slice(0, 6));
    expect(await short.render()).not.toContain("查看全部");
    short.state.search.value = "不存在";
    const html = await short.render();
    expect(html).toContain("没有匹配的权限能力");
    expect(html).toContain("匹配 0 项 / 共 6 项");
    expect(html).not.toContain("该角色尚未配置");
  });
  it("keeps missing fields explicit without deriving business labels from a key", async () => {
    const html = await setup([{ ...capabilities[0], name: "", module: "", description: "" }]).render();
    expect(html).toContain("capability.0");
    expect(html).toContain("未提供模块");
    expect(html).toContain("未提供能力说明");
  });
});
