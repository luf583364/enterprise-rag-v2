import { renderToString } from "@vue/server-renderer";
import { createSSRApp } from "vue";
import { createPinia } from "pinia";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { HubCatalog, ServiceView } from "@shared/dataServiceHub";
import DataServicesPage from "./DataServicesPage.vue";
import DataServiceMappings from "../components/DataServiceMappings.vue";
import { fetchDataServiceCatalog } from "../api/dataServiceHub";
import { filterServices, presentCatalog } from "../data/dataServiceCatalog";
import { useAuthStore } from "@/stores/auth";
import { demoResources, demoServices } from "../data/dataServicePreview";
import DataServiceCatalog from "../components/DataServiceCatalog.vue";
import DataServiceReadIssues from "../components/DataServiceReadIssues.vue";

function fixture(): HubCatalog {
  const verification = { status: "not_verified" as const, checked_at: null, basis_ref: null };
  const ref = { kind: "query_rule" as const, id: "sales.published", version: "v2", definition_hash: "a".repeat(64) };
  const service: ServiceView = { resource_key: "sales", display_name: "销售已发布规则", kind: "controlled_query", authority_ref: ref,
    source_id: "sales-source", source_version: "source-v1", data_as_of: null, enabled: false, ready: false, source_ready: true,
    revision: 3, metric_id: "existing_metric", input_summary: ["原合同参数"], output_summary: ["已批准指标"], verification, limitations: ["未进行业务验收"] };
  return { schema_version: "data-service-hub.catalog.v0.1", request_id: "test-only", generated_at: "2026-10-21T00:00:00Z", consistency: "per_authority",
    resources: { status: "ready", observed_at: null, reason_code: null, items: [{ resource_key: "sales", display_name: "销售数据库", mode: "read_only_database",
      source_ids: ["sales-source"], configuration: "ready", publication: "published", authority_refs: [ref], data_as_of: null, verification, limitations: [] }] },
    services: { status: "ready", observed_at: null, reason_code: null, items: [service] },
    mappings: { status: "empty", observed_at: null, reason_code: null, items: [] } };
}
afterEach(() => { vi.unstubAllGlobals(); });
describe("管理员只读 Catalog", () => {
  it("分别显示来源未接线与无权读取，拒绝畸形问题合同", async () => {
    const data = fixture();
    data.issues = [
      { authority: "queries", status: "unavailable", reason_code: "CATALOG_NOT_WIRED" },
      { authority: "knowledge", status: "forbidden", reason_code: "CATALOG_READ_FORBIDDEN" },
    ];
    const html = await renderToString(createSSRApp(DataServiceReadIssues, { issues: data.issues }));
    expect(html).toContain("后端服务尚未接线"); expect(html).toContain("当前账号无权读取");
    useAuthStore(createPinia());
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ ...data, issues: [{ ...data.issues[0], reason_code: "RAW_INTERNAL_EXCEPTION" }] }))));
    await expect(fetchDataServiceCatalog(new AbortController().signal)).rejects.toThrow("catalog_contract_mismatch");
  });
  it("演示数据复用现有展示合同，全部未验证且无真实运行凭据", async () => {
    expect(demoResources).toHaveLength(4); expect(demoServices).toHaveLength(7);
    expect(demoServices.every(item => item.id.startsWith("demo.") && item.verification === "not_verified")).toBe(true);
    expect(demoResources.every(item => item.verification === "not_verified")).toBe(true);
    const html = await renderToString(createSSRApp(DataServiceCatalog, { preview: true, preset: null, resources: demoResources, items: demoServices }));
    expect(html).toContain("演示数据"); expect(html).toContain("待连接真实服务");
    expect(html).toContain("未验证"); expect(html).toContain("发布失败 · 演示");
    expect(filterServices(demoServices, "", "foreign_trade", "")).toHaveLength(2);
  });
  it("未登录不取数据、不回退演示目录", async () => {
    const fetch = vi.fn(); vi.stubGlobal("fetch", fetch);
    const html = await renderToString(createSSRApp(DataServicesPage).use(createPinia()));
    expect(html).toContain("具有平台管理权限"); expect(html).not.toContain("演示数据");
    expect(html.match(/role="tab"/g)).toHaveLength(3);
    expect(html).not.toContain("resource-card"); expect(html).not.toContain("demo.sales"); expect(fetch).not.toHaveBeenCalled();
  });
  it("发布、配置、启用和验证状态各自保留", () => {
    const view = presentCatalog(fixture());
    expect(view.resources[0].configuration).toBe("ready");
    expect(view.resources[0].verification).toBe("not_verified");
    expect(view.services[0]).toMatchObject({ publication: "published", enabled: "否", ready: "否", sourceReady: "是", verification: "not_verified", dataAsOf: "未知" });
    expect(view.services[0].parameters).toEqual([]);
  });
  it("组合搜索和来源、类型、状态筛选，空结果不保留选中条目", () => {
    const services = presentCatalog(fixture()).services;
    expect(filterServices(services, "  SALES.PUBLISHED  ", "sales", "受控查询", "published")).toHaveLength(1);
    expect(filterServices(services, "", "logistics", "")).toEqual([]);
    expect(filterServices(services, "不存在", "", "")).toEqual([]);
  });
  it("旧验证凭据不能升级当前版本或整个资源的状态", () => {
    const data = fixture();
    data.services.items[0].verification = { status: "verified", checked_at: "2020-01-01T00:00:00Z", basis_ref: "old",
      subject_ref: { ...data.services.items[0].authority_ref, version: "old-version" }, coverage_ref: "query", valid_until: "2021-01-01T00:00:00Z" };
    expect(presentCatalog(data).services[0].verification).toBe("not_verified");
  });
  it.each(["wrong_kind", "missing_definition_hash"])("验证凭据必须绑定精确服务定义：%s", defect => {
    const data = fixture();
    const service = data.services.items[0];
    service.verification = { status: "verified", checked_at: new Date(Date.now() - 1000).toISOString(),
      valid_until: new Date(Date.now() + 60000).toISOString(), basis_ref: "synthetic-receipt",
      subject_ref: { ...service.authority_ref }, coverage_ref: "synthetic-coverage" };
    expect(presentCatalog(data).services[0].verification).toBe("verified");
    if (defect === "wrong_kind") service.verification.subject_ref!.kind = "kb_release";
    else {
      service.authority_ref.definition_hash = null;
      service.verification.subject_ref!.definition_hash = null;
    }
    expect(presentCatalog(data).services[0].verification).toBe("not_verified");
  });
  it("映射仅显示已发布绑定摘要，不生成实体或关联边", async () => {
    const html = await renderToString(createSSRApp(DataServiceMappings, { items: [{ resource_key: "sales", source_id: "sales-source", reviewed_binding_count: 2,
      registry_release_ref: { kind: "entity_registry_release", id: "active-release", version: "v1", definition_hash: null }, metric_ids: [] }], status: "ready" }));
    expect(html).not.toContain("绑定已发布不代表销售与物流已经打通"); expect(html).toContain("active-release");
    expect(html).not.toContain("relationship-lines"); expect(html).not.toContain("match_value");
  });
  it("API 使用 session-only 和 no-store，不发送部署密钥", async () => {
    const pinia = createPinia(); const auth = useAuthStore(pinia); auth.apiKey = "private-deployment-key";
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify(fixture()), { status: 200 })); vi.stubGlobal("fetch", fetch);
    expect((await fetchDataServiceCatalog(new AbortController().signal)).schema_version).toBe("data-service-hub.catalog.v0.1");
    const [path, options] = fetch.mock.calls[0];
    expect(path).toBe("/api/admin/data-services/catalog"); expect(options.cache).toBe("no-store"); expect(options.credentials).toBe("include");
    expect(JSON.stringify(options.headers)).not.toContain("private-deployment-key");
  });
  it.each([401, 403, 404, 503])("HTTP %s 不回退 Mock", async status => {
    useAuthStore(createPinia()); vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("unavailable", { status })));
    await expect(fetchDataServiceCatalog(new AbortController().signal)).rejects.toThrow();
  });
  it("未知版本、禁止分区夹带数据和畸形条目均拒绝", async () => {
    useAuthStore(createPinia());
    const data = fixture();
    const service = data.services.items[0];
    for (const response of [
      { ...data, schema_version: "v9" },
      { ...data, resources: { ...data.resources, status: "forbidden" } },
      { ...data, services: { ...data.services, items: [{ ...service, input_summary: 123 }] } },
      { ...data, services: { ...data.services, items: [{ ...service, authority_ref: { ...service.authority_ref, definition_hash: ["a".repeat(64)] } }] } },
    ]) {
      vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(response), { status: 200 })));
      await expect(fetchDataServiceCatalog(new AbortController().signal)).rejects.toThrow("catalog_contract_mismatch");
    }
  });
});
