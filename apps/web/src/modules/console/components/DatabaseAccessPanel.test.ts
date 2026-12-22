import { effectScope, h, nextTick, type Ref } from "vue";
import { renderToString } from "vue/server-renderer";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import DatabaseAccessPanel from "./DatabaseAccessPanel.vue";
import { databaseAccessApi, type DatabaseGrant } from "@/api/databaseAccess";
import { IdentityApiError } from "@/api/identity";

const mocks = vi.hoisted(() => ({ mounted: [] as Array<() => Promise<void>>, capabilities: new Set<string>() }));
vi.mock("vue", async (load) => ({ ...await load<typeof import("vue")>(), useSSRContext: () => ({ modules: new Set<string>() }), onMounted: (callback: () => Promise<void>) => mocks.mounted.push(callback) }));
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ hasCapability: (key: string) => mocks.capabilities.has(key) }) }));
vi.mock("@/api/databaseAccess", () => ({ databaseAccessApi: { sources: vi.fn(), grants: vi.fn(), grant: vi.fn(), revoke: vi.fn() } }));
vi.mock("@/api/identity", async (load) => ({ ...await load<typeof import("@/api/identity")>(), identityApi: { listDepartments: vi.fn(async () => []), listUsers: vi.fn(async () => ({ items: [], total: 0 })) } }));

interface State {
  selected: Ref<string>; subjectType: Ref<"USER" | "DEPARTMENT">; subjectId: Ref<string>;
  reason: Ref<string>; customReason: Ref<string>; validity: Ref<string>; until: Ref<string>; error: Ref<string>; notice: Ref<string>;
  grants: Ref<DatabaseGrant[]>; loading: Ref<boolean>; canSave: Ref<boolean>; saving: Ref<boolean>;
  loadGrants: () => Promise<void>; saveGrant: () => Promise<void>; revoke: (grant: DatabaseGrant) => Promise<void>;
}
const scopes: ReturnType<typeof effectScope>[] = [];
const record = (source = "sales_db", revision = 4): DatabaseGrant => ({
  grant_id: "grant-1", resource_type: "DATABASE_SOURCE", resource_id: source,
  subject_type: "USER", subject_id: "person-1", capability: "QUERY", status: "ACTIVE",
  valid_from: null, valid_until: "2099-01-01T00:00:00Z", grant_reason: "销售查询", revision,
});
const settled = async () => { await nextTick(); await Promise.resolve(); await nextTick(); };
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>((done) => { resolve = done; }); return { promise, resolve }; }
async function panel() {
  const scope = effectScope(); scopes.push(scope);
  const component = DatabaseAccessPanel as unknown as { setup: (props: object, context: object) => State };
  const state = scope.run(() => component.setup({}, { expose: vi.fn() }))!;
  await mocks.mounted.shift()?.(); await settled();
  return state;
}

describe("database authorization controls", () => {
  beforeEach(() => {
    vi.clearAllMocks(); mocks.mounted.length = 0;
    mocks.capabilities = new Set(["authorization.grant.read", "authorization.grant.manage"]);
    vi.mocked(databaseAccessApi.sources).mockResolvedValue([
      { source_id: "sales_db", display_name: "销售", status: "enabled", source_kind: "query_connection", capabilities: ["governed_database_lookup"] },
      { source_id: "express_db", display_name: "物流", status: "enabled", source_kind: "query_connection", capabilities: ["governed_database_lookup"] },
    ]);
    vi.mocked(databaseAccessApi.grants).mockResolvedValue([]);
    vi.mocked(databaseAccessApi.grant).mockResolvedValue(record());
    vi.mocked(databaseAccessApi.revoke).mockResolvedValue({ ...record(), status: "REVOKED" });
  });
  afterEach(() => { scopes.splice(0).forEach(scope => scope.stop()); });

  it("hides the panel and does not read grants without read permission", async () => {
    mocks.capabilities.clear();
    await panel();
    expect(databaseAccessApi.sources).not.toHaveBeenCalled();
    expect(await renderToString(h(DatabaseAccessPanel))).not.toContain("数据库查询授权");
  });

  it("keeps read-only accounts from submitting either mutation", async () => {
    mocks.capabilities.delete("authorization.grant.manage");
    const state = await panel();
    state.subjectId.value = "person-1"; state.reason.value = "日常业务查询";
    await state.saveGrant(); await state.revoke(record());
    expect(databaseAccessApi.grant).not.toHaveBeenCalled();
    expect(databaseAccessApi.revoke).not.toHaveBeenCalled();
    expect(state.canSave.value).toBe(false);
  });

  it("ignores a slower grant response after selecting another database", async () => {
    const slow = deferred<DatabaseGrant[]>();
    vi.mocked(databaseAccessApi.grants).mockImplementation(source => source === "sales_db" ? slow.promise : Promise.resolve([record("express_db")]));
    const state = await panel();
    state.selected.value = "express_db"; await settled();
    slow.resolve([record("sales_db")]); await settled();
    expect(state.grants.value.map(grant => grant.resource_id)).toEqual(["express_db"]);
    expect(state.loading.value).toBe(false);
    state.selected.value = ""; await settled();
    expect(state.grants.value).toEqual([]);
    expect(state.loading.value).toBe(false);
  });

  it("requires a future personal expiry and sends an exact source with ISO time", async () => {
    const state = await panel();
    state.subjectType.value = "USER"; await nextTick();
    state.subjectId.value = "person-1"; state.reason.value = "日常业务查询";
    expect(state.canSave.value).toBe(false);
    await state.saveGrant(); expect(databaseAccessApi.grant).not.toHaveBeenCalled();
    state.validity.value = "custom";
    state.until.value = "2099-02-30 12:00";
    await state.saveGrant(); expect(state.error.value).toContain("有效的本地日期");
    state.until.value = "2001-01-01 12:00";
    await state.saveGrant(); expect(state.error.value).toContain("晚于当前时间");
    expect(databaseAccessApi.grant).not.toHaveBeenCalled();
    state.until.value = "2099-01-01 12:00";
    await state.saveGrant();
    expect(databaseAccessApi.grant).toHaveBeenCalledWith("sales_db", {
      subject_type: "USER", subject_id: "person-1", grant_reason: "日常业务查询",
      valid_until: new Date("2099-01-01T12:00").toISOString(),
    });
    expect(state.notice.value).toContain("查询授权已保存");
  });

  it("keeps open-ended grants department-only and starts a preset at save time", async () => {
    const state = await panel();
    state.subjectId.value = "department-1"; state.reason.value = "经营报表分析";
    await state.saveGrant();
    expect(databaseAccessApi.grant).toHaveBeenCalledWith("sales_db", expect.objectContaining({ valid_until: null }));
    state.subjectType.value = "USER"; await nextTick();
    state.subjectId.value = "person-1"; state.validity.value = "unlimited";
    expect(state.canSave.value).toBe(false);
    state.validity.value = "7";
    const now = vi.spyOn(Date, "now").mockReturnValue(Date.parse("2026-12-29T02:15:00Z"));
    try {
      await state.saveGrant();
      expect(databaseAccessApi.grant).toHaveBeenLastCalledWith("sales_db", expect.objectContaining({
        subject_type: "USER", valid_until: "2027-01-05T02:15:00.000Z",
      }));
    } finally { now.mockRestore(); }
  });

  it("rejects a stale row from another source and preserves revision on revoke", async () => {
    const state = await panel();
    await state.revoke(record("express_db"));
    expect(databaseAccessApi.revoke).not.toHaveBeenCalled();
    await state.revoke(record("sales_db", 9));
    expect(databaseAccessApi.revoke).toHaveBeenCalledWith("sales_db", expect.objectContaining({ revision: 9 }));
    expect(state.notice.value).toContain("已撤销");
  });

  it("requires a reason and submits only the currently selected purpose", async () => {
    const state = await panel();
    state.subjectId.value = "department-1";
    await state.saveGrant();
    state.reason.value = "other"; state.customReason.value = " 核对 ";
    await state.saveGrant();
    expect(databaseAccessApi.grant).not.toHaveBeenCalled();
    state.customReason.value = " 核对季度运费 ";
    await state.saveGrant();
    expect(databaseAccessApi.grant).toHaveBeenLastCalledWith("sales_db", expect.objectContaining({ grant_reason: "核对季度运费" }));
    state.reason.value = "审计检查";
    await state.saveGrant();
    expect(databaseAccessApi.grant).toHaveBeenLastCalledWith("sales_db", expect.objectContaining({ grant_reason: "审计检查" }));
  });

  it("refreshes after a CAS conflict without retrying the revoked old version", async () => {
    vi.mocked(databaseAccessApi.revoke).mockRejectedValue(new IdentityApiError("conflict", 409));
    const state = await panel();
    vi.mocked(databaseAccessApi.grants).mockResolvedValue([record("sales_db", 10)]);
    await state.revoke(record("sales_db", 9));
    expect(databaseAccessApi.revoke).toHaveBeenCalledTimes(1);
    expect(state.grants.value[0].revision).toBe(10);
    expect(state.error.value).toContain("其他管理员修改");
  });

  it("keeps disabled sources readable and revocable but refuses new grants", async () => {
    vi.mocked(databaseAccessApi.sources).mockResolvedValue([{ source_id: "sales_db", display_name: "销售", status: "disabled", source_kind: "query_connection", capabilities: ["governed_database_lookup"] }]);
    const state = await panel();
    state.subjectId.value = "department-1"; state.reason.value = "日常业务查询";
    await state.saveGrant();
    expect(databaseAccessApi.grants).toHaveBeenCalledWith("sales_db");
    expect(databaseAccessApi.grant).not.toHaveBeenCalled();
    expect(state.canSave.value).toBe(false);
    await state.revoke(record());
    expect(databaseAccessApi.revoke).toHaveBeenCalledTimes(1);
  });
});
