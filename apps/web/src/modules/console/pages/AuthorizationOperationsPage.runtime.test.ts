import { effectScope, nextTick, type Ref } from "vue";
import { afterEach, describe, expect, it, vi } from "vitest";
import Page from "./AuthorizationOperationsPage.vue";
import { explainEffectiveAccess } from "@/modules/console/api";
import type { AuthorizationExplainResponse } from "@/modules/console/api/types";

vi.mock("vue", async (load) => ({ ...await load<typeof import("vue")>(), useSSRContext: () => ({ modules: new Set<string>() }), onMounted: vi.fn() }));
vi.mock("@/modules/console/api", () => ({ explainEffectiveAccess: vi.fn(), getAccessReview: vi.fn(), getAuthorizationCutoverReadiness: vi.fn(), isConsoleApiError: () => false }));
interface State {
  userId: Ref<string>; knowledgeBaseId: Ref<string>; resourceType: Ref<"KNOWLEDGE_BASE" | "DATABASE_SOURCE">;
  explain: Ref<AuthorizationExplainResponse | null>; explainState: Ref<string>; submitExplain: () => Promise<void>;
}
const scopes: ReturnType<typeof effectScope>[] = [];
function setup() {
  const scope = effectScope(); scopes.push(scope);
  return scope.run(() => (Page as unknown as { setup: (props: object, context: object) => State }).setup({}, { expose: vi.fn() }))!;
}
afterEach(() => { scopes.splice(0).forEach(scope => scope.stop()); vi.clearAllMocks(); });
describe("effective-access target binding", () => {
  it("submits a database target without converting it into a knowledge base", async () => {
    const state = setup(); state.userId.value = " person-1 "; state.knowledgeBaseId.value = " sales_db "; state.resourceType.value = "DATABASE_SOURCE";
    await nextTick();
    const result = { resource_type: "DATABASE_SOURCE", resource_id: "sales_db", decision: "ALLOW", resource_sources: [{ source_kind: "SUPER_ADMIN_ROLE" }] } as AuthorizationExplainResponse;
    vi.mocked(explainEffectiveAccess).mockResolvedValue(result);
    await state.submitExplain();
    expect(explainEffectiveAccess).toHaveBeenCalledWith({ user_id: "person-1", resource_type: "DATABASE_SOURCE", resource_id: "sales_db", action: "QUERY" });
    expect(state.explain.value).toEqual(result);
    expect(state.explainState.value).toBe("ready");
  });
  it("discards an in-flight allow decision after the target changes", async () => {
    let finish!: (value: AuthorizationExplainResponse) => void;
    vi.mocked(explainEffectiveAccess).mockReturnValue(new Promise(resolve => { finish = resolve; }));
    const state = setup(); state.userId.value = "person-1"; state.knowledgeBaseId.value = "sales_db";
    await nextTick(); const pending = state.submitExplain();
    state.resourceType.value = "DATABASE_SOURCE"; await nextTick();
    finish({ decision: "ALLOW", resource_type: "KNOWLEDGE_BASE" } as AuthorizationExplainResponse); await pending;
    expect(state.explain.value).toBeNull(); expect(state.explainState.value).toBe("idle");
  });
});
