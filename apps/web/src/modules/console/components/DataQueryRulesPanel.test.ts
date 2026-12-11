import { effectScope, nextTick, reactive, type Ref } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DataQueryRule, DataQueryRuleGrant } from "@shared/dataPlatform";

const deps = vi.hoisted(() => ({ auth: null as unknown, unmount: () => {} }));
vi.mock("vue", async original => ({ ...await original<typeof import("vue")>(),
  useSSRContext: () => ({ modules: new Set<string>() }), onBeforeUnmount: (callback: () => void) => { deps.unmount = callback; },
}));
vi.mock("@/stores/auth", () => ({ useAuthStore: () => deps.auth }));
vi.mock("@/api/dataPlatform", () => ({ dataPlatformApi: {
  adminRules: vi.fn(), grants: vi.fn(), setEnabled: vi.fn(), grant: vi.fn(), revoke: vi.fn(),
} }));
vi.mock("@/api/identity", async original => ({ ...await original<typeof import("@/api/identity")>(),
  identityApi: { listDepartments: vi.fn(async () => []), listUsers: vi.fn(async () => ({ items: [], total: 0 })) },
}));
import DataQueryRulesPanel from "./DataQueryRulesPanel.vue";
import { dataPlatformApi } from "@/api/dataPlatform";
import { identityApi, IdentityApiError } from "@/api/identity";
import { explainEffectiveAccess } from "@/modules/console/api/authorizationOperations";
import type { AuthorizationExplainResponse } from "@/modules/console/api/types";
vi.mock("@/modules/console/api/authorizationOperations", () => ({ explainEffectiveAccess: vi.fn() }));

const rule: DataQueryRule = { rule_id: "sales_amount_total", source_id: "lf", display_name: "销售总额",
  source_version: "lf-frozen-v1", data_as_of: "2025-12-31",
  metric_id: "sales_amount_total", rule_version: "1", definition_hash: "a".repeat(64), enabled: true, ready: true, source_ready: true,
  revision: 4, can_execute: true, reason_code: "allowed" };
const grant = (ruleId = rule.rule_id, revision = 8): DataQueryRuleGrant => ({ grant_id: "grant-1", resource_type: "DATA_QUERY_RULE",
  resource_id: ruleId, subject_type: "USER", subject_id: "person-1", capability: "QUERY", status: "ACTIVE",
  valid_from: null, valid_until: "2099-01-01T00:00:00Z", grant_reason: "销售分析", revision });
interface State {
  rules: Ref<DataQueryRule[]>; selectedId: Ref<string>; grants: Ref<DataQueryRuleGrant[]>;
  subjectType: Ref<"USER" | "DEPARTMENT">; subjectId: Ref<string>; reason: Ref<string>; until: Ref<string>;
  error: Ref<string>; notice: Ref<string>; canSave: Ref<boolean>; validity: Ref<string>; customReason: Ref<string>;
  ruleStatus: Ref<string>;
  explanation: Ref<AuthorizationExplainResponse | null>; explainUser: () => Promise<void>;
  loadRules: () => Promise<void>; saveGrant: () => Promise<void>; changeState: () => Promise<void>;
  revoke: (grant: DataQueryRuleGrant) => Promise<void>; findUsers: () => Promise<void>;
}
const scopes: ReturnType<typeof effectScope>[] = [];
async function flush() { for (let index = 0; index < 5; index++) await nextTick(); }
async function panel(): Promise<State> {
  const scope = effectScope(); scopes.push(scope);
  const state = scope.run(() => (DataQueryRulesPanel as unknown as { setup(props: object, context: object): State }).setup({}, { expose() {} }))!;
  await flush(); return state;
}
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(done => { resolve = done; }); return { promise, resolve }; }
beforeEach(() => {
  vi.clearAllMocks();
  deps.auth = reactive({ isAuthenticated: true, identityRevision: 1, accessContext: { authorization_revision: 1 },
    capabilities: ["authorization.grant.read", "authorization.grant.manage", "identity.user.read"],
    hasCapability(key: string) { return this.capabilities.includes(key); } });
  vi.mocked(dataPlatformApi.adminRules).mockResolvedValue([rule, { ...rule, rule_id: "sales_order_count", display_name: "销售订单数" }]);
  vi.mocked(dataPlatformApi.grants).mockResolvedValue([]);
  vi.mocked(dataPlatformApi.setEnabled).mockResolvedValue({ ...rule, enabled: false, revision: 5 });
  vi.mocked(dataPlatformApi.grant).mockResolvedValue(grant());
  vi.mocked(dataPlatformApi.revoke).mockResolvedValue({ ...grant(), status: "REVOKED" });
});
afterEach(() => { deps.unmount(); scopes.splice(0).forEach(scope => scope.stop()); });

describe("query rule administration", () => {
  it("requires explicit read and manage capabilities instead of a username or role label", async () => {
    (deps.auth as { capabilities: string[] }).capabilities = [];
    const state = await panel();
    expect(dataPlatformApi.adminRules).not.toHaveBeenCalled();
    await state.changeState(); await state.saveGrant(); await state.revoke(grant());
    expect(dataPlatformApi.setEnabled).not.toHaveBeenCalled(); expect(dataPlatformApi.grant).not.toHaveBeenCalled();
    expect(dataPlatformApi.revoke).not.toHaveBeenCalled();
  });
  it("changes a published rule using its exact revision and definition hash", async () => {
    const state = await panel(); state.reason.value = "other"; state.customReason.value = "  ";
    await state.changeState(); expect(dataPlatformApi.setEnabled).not.toHaveBeenCalled();
    state.customReason.value = " 暂停销售规则验证 ";
    await state.changeState();
    expect(dataPlatformApi.setEnabled).toHaveBeenCalledWith(rule, false, "暂停销售规则验证", expect.any(AbortSignal));
    expect(state.rules.value[0].revision).toBe(5); expect(state.notice.value).toContain("已停用");
  });
  it("refuses enabling an unready rule and protects read-only administrators", async () => {
    vi.mocked(dataPlatformApi.adminRules).mockResolvedValue([{ ...rule, ready: false, source_ready: false, enabled: false }]);
    const state = await panel(); state.reason.value = "启用销售规则";
    await state.changeState(); expect(dataPlatformApi.setEnabled).not.toHaveBeenCalled();
    (deps.auth as { capabilities: string[] }).capabilities = ["authorization.grant.read"];
    await flush(); state.reason.value = "请求授予规则"; state.subjectId.value = "dept-1";
    await state.saveGrant(); await state.revoke(grant());
    expect(dataPlatformApi.grant).not.toHaveBeenCalled(); expect(dataPlatformApi.revoke).not.toHaveBeenCalled();
  });
  it("requires a future personal expiry and sends new grant revision -1", async () => {
    const state = await panel(); state.subjectType.value = "USER"; await flush();
    state.subjectId.value = "person-1"; state.reason.value = " 个人销售分析 ";
    await state.saveGrant(); expect(dataPlatformApi.grant).not.toHaveBeenCalled();
    state.validity.value = "custom";
    state.until.value = "2000-01-01T12:00"; await state.saveGrant(); expect(state.error.value).toContain("晚于当前时间");
    state.until.value = "2099-01-01T12:00"; await state.saveGrant();
    expect(dataPlatformApi.grant).toHaveBeenCalledWith(rule.rule_id, {
      subject_type: "USER", subject_id: "person-1", grant_reason: "个人销售分析",
      valid_until: new Date("2099-01-01T12:00").toISOString(), expected_revision: -1,
    }, expect.any(AbortSignal));
    expect(state.notice.value).toContain("还需具备来源授权");
  });
  it("sends existing revision when updating a department grant and refreshes after conflicts", async () => {
    vi.mocked(dataPlatformApi.grants).mockResolvedValue([{ ...grant(), subject_type: "DEPARTMENT", subject_id: "dept-1" }]);
    const state = await panel(); state.subjectId.value = "dept-1"; state.reason.value = "部门销售分析";
    vi.mocked(dataPlatformApi.grant).mockRejectedValueOnce(new IdentityApiError("conflict", 409));
    await state.saveGrant();
    expect(dataPlatformApi.grant).toHaveBeenCalledWith(rule.rule_id, expect.objectContaining({ subject_type: "DEPARTMENT", valid_until: null, expected_revision: 8 }), expect.any(AbortSignal));
    expect(state.error.value).toContain("其他管理员修改"); expect(dataPlatformApi.grant).toHaveBeenCalledTimes(1);
  });
  it("rejects another rule's row and revokes only the selected grant revision", async () => {
    const state = await panel(); await state.revoke(grant("sales_order_count"));
    expect(dataPlatformApi.revoke).not.toHaveBeenCalled();
    await state.revoke(grant());
    expect(dataPlatformApi.revoke).toHaveBeenCalledWith(rule.rule_id, expect.objectContaining({ revision: 8 }), expect.any(AbortSignal));
    expect(state.notice.value).toContain("其他个人、部门或组织授权");
  });
  it("aborts stale grant loads and mutations after choosing another rule", async () => {
    const late = deferred<DataQueryRuleGrant[]>(); vi.mocked(dataPlatformApi.grants).mockReturnValueOnce(late.promise);
    const state = await panel(); const signal = vi.mocked(dataPlatformApi.grants).mock.calls[0]![1]!;
    state.selectedId.value = "sales_order_count"; late.resolve([grant()]); await flush();
    expect(signal.aborted).toBe(true); expect(state.grants.value).toEqual([]);
    const saved = deferred<DataQueryRule>(); vi.mocked(dataPlatformApi.setEnabled).mockReturnValueOnce(saved.promise);
    state.reason.value = "暂停订单规则"; const mutation = state.changeState();
    state.selectedId.value = rule.rule_id; saved.resolve({ ...rule, rule_id: "sales_order_count", enabled: false, revision: 99 });
    await mutation; expect(state.rules.value.find(item => item.rule_id === "sales_order_count")?.revision).toBe(4);
  });
  it("clears rules/grants and ignores late directory results when identity permission is lost", async () => {
    const late = deferred<Awaited<ReturnType<typeof identityApi.listUsers>>>();
    vi.mocked(identityApi.listUsers).mockReturnValueOnce(late.promise);
    const state = await panel(); const search = state.findUsers();
    (deps.auth as { capabilities: string[] }).capabilities = [];
    expect(state.rules.value).toEqual([]); expect(state.grants.value).toEqual([]);
    late.resolve({ items: [], total: 0, page: 1, page_size: 100, status_counts: { active: 0, disabled: 0, archived: 0 }, active_admin_count: 0, locked_count: 0 }); await search;
    expect(state.canSave.value).toBeFalsy();
  });

  it("does not put an old account's conflict error into the new identity", async () => {
    const state = await panel(); state.reason.value = "暂停规则验证";
    const refresh = deferred<DataQueryRule[]>();
    vi.mocked(dataPlatformApi.setEnabled).mockRejectedValueOnce(new IdentityApiError("conflict", 409));
    vi.mocked(dataPlatformApi.adminRules).mockReturnValueOnce(refresh.promise);
    const mutation = state.changeState(); await flush();
    vi.mocked(dataPlatformApi.adminRules).mockResolvedValue([]);
    (deps.auth as { identityRevision: number }).identityRevision++;
    refresh.resolve([rule]); await mutation; await flush();
    expect(state.rules.value).toEqual([]); expect(state.error.value).toBe("");
  });

  it("does not describe grant management permission as permission to query business data", async () => {
    const state = await panel();
    expect(state.ruleStatus.value).toBe("缺少业务查询功能权限");
    (deps.auth as { capabilities: string[] }).capabilities.push("business.analytics.execute");
    await flush(); expect(state.ruleStatus.value).toBe("来源与规则授权均已通过");
  });

  it("explains an unavailable management service without exposing its runtime flag", async () => {
    vi.mocked(dataPlatformApi.adminRules).mockRejectedValueOnce(new IdentityApiError("feature disabled: FF_V2_DATA_QUERY_RULE_ACCESS_V1", 503));
    const state = await panel();
    expect(state.error.value).toContain("管理暂不可用"); expect(state.error.value).not.toContain("FF_V2");
  });

  it.each([true, false])("can explicitly confirm a stale definition when enabled=%s and its source remains ready", async enabled => {
    const stale = { ...rule, ready: false, enabled, reason_code: "data_query_rule_definition_conflict" };
    vi.mocked(dataPlatformApi.adminRules).mockResolvedValue([stale]);
    const state = await panel(); state.reason.value = "核对新口径后确认启用";
    await state.changeState();
    expect(dataPlatformApi.setEnabled).toHaveBeenCalledWith(stale, true, "核对新口径后确认启用", expect.any(AbortSignal));
  });

  it("asks the existing authority to explain the selected person's source/rule intersection", async () => {
    const response = { decision: "ALLOW", resource_type: "DATA_QUERY_RULE", resource_id: rule.rule_id,
      resource_sources: [{ source_kind: "DEPARTMENT_GRANT", grant_reason: "销售部规则授权", valid_until: "2099-01-01" }],
      data_query_rule: { source_authorized: true, rule_authorized: true, source_sources: [{ source_kind: "SUPER_ADMIN_ROLE" }] },
    } as AuthorizationExplainResponse;
    vi.mocked(explainEffectiveAccess).mockResolvedValue(response);
    const state = await panel(); state.subjectType.value = "USER"; await flush(); state.subjectId.value = "person-1";
    await state.explainUser();
    expect(explainEffectiveAccess).toHaveBeenCalledWith({ user_id: "person-1", resource_type: "DATA_QUERY_RULE", resource_id: rule.rule_id, action: "QUERY" }, expect.any(AbortSignal));
    expect(state.explanation.value).toEqual(response);
    const late = deferred<AuthorizationExplainResponse>(); vi.mocked(explainEffectiveAccess).mockReturnValueOnce(late.promise);
    const pending = state.explainUser(); const signal = vi.mocked(explainEffectiveAccess).mock.calls.at(-1)![1]!;
    state.subjectId.value = "person-2"; late.resolve(response); await pending;
    expect(signal.aborted).toBe(true); expect(state.explanation.value).toBeNull();
  });
});
