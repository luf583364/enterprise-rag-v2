import type { AuthorityRef, HubCatalog, ResourceKey, SectionStatus, Verification } from "@shared/dataServiceHub";

type Tone = "neutral" | "info" | "warning" | "danger";
export const hubStatuses: Record<string, { label: string; tone: Tone }> = {
  ready: { label: "配置就绪", tone: "info" }, incomplete: { label: "配置不完整", tone: "warning" },
  disabled: { label: "已关闭", tone: "neutral" }, published: { label: "已发布", tone: "info" },
  not_published: { label: "未发布", tone: "neutral" }, unknown: { label: "未知", tone: "neutral" },
  not_verified: { label: "未验证", tone: "neutral" }, verified: { label: "已验证", tone: "info" },
  failed: { label: "验证失败", tone: "danger" },
};
export const sectionLabels: Record<SectionStatus, string> = {
  ready: "目录已读取", partial: "部分来源不可用或无权读取，目录不完整", empty: "无当前可见条目",
  disabled: "来源能力已关闭", forbidden: "无来源读取权限", unavailable: "目录暂不可用", unknown: "状态未确认",
};
export const names: Record<ResourceKey, string> = { knowledge: "企业知识库", sales: "销售数据库", logistics: "物流数据库", foreign_trade: "外贸离线快照" };
export interface HubResource {
  id: ResourceKey; name: string; kind: "knowledge" | "sales" | "logistics" | "trade";
  type: string; access: string; description: string; configuration: string; publication: string;
  verification: string; updatedAt: string; scope: string; review: string;
}
export interface HubService {
  id: string; name: string; resourceId: ResourceKey; capability: string; input: string; output: string;
  version: string; publication: string; verification: string; description: string; limitation: string;
  parameters: never[]; outputFields: never[]; identity: string; enabled: string; ready: string; sourceReady: string;
  sourceVersion: string; dataAsOf: string; definitionHash: string; verificationBasis: string;
}
function verification(value: Verification, subject?: AuthorityRef): string {
  if (value.status === "not_verified") return value.status;
  // A receipt without exact subject, version, coverage, expiry or resolver evidence is never current proof.
  if (!subject || !value.subject_ref || value.subject_ref.kind !== subject.kind
    || (subject.kind === "query_rule" && !subject.definition_hash)
    || value.subject_ref.id !== subject.id || !subject.version || value.subject_ref.version !== subject.version
    || value.subject_ref.definition_hash !== subject.definition_hash || !value.basis_ref || !value.coverage_ref || !value.checked_at
    || !value.valid_until || !Number.isFinite(Date.parse(value.valid_until)) || Date.parse(value.valid_until) <= Date.now()
    || !Number.isFinite(Date.parse(value.checked_at)) || Date.parse(value.checked_at) > Date.now()
    || (value.dependency_refs ?? []).some(ref => !ref.version)) return "not_verified";
  return value.status;
}
export function presentCatalog(catalog: HubCatalog): { resources: HubResource[]; services: HubService[] } {
  const resources = catalog.resources.items.map(item => ({
    id: item.resource_key, name: item.display_name, kind: item.resource_key === "foreign_trade" ? "trade" as const : item.resource_key,
    type: item.mode === "knowledge_release" ? "知识库发布" : item.mode === "offline_snapshot" ? "离线快照" : "只读数据库",
    access: item.mode === "knowledge_release" ? "受控文档检索" : item.mode === "offline_snapshot" ? "离线快照读取" : "受控规则查询",
    description: item.limitations.join("；"), configuration: item.configuration, publication: item.publication,
    verification: "not_verified", updatedAt: item.data_as_of ?? "未知 · 未提供业务数据截止时间",
    scope: "仅管理员目录可见性；业务执行仍须原服务单独授权。", review: item.authority_refs.map(ref => `${ref.id} / ${ref.version ?? "未知版本"}`).join("；") || "无活动发布引用",
  }));
  const visible = new Set(resources.map(item => item.id));
  const yes = (value: boolean | null) => value === null ? "未知" : value ? "是" : "否";
  const services = catalog.services.items.filter(item => visible.has(item.resource_key)).map(item => ({
    id: JSON.stringify([item.authority_ref.kind, item.authority_ref.id, item.authority_ref.version, item.authority_ref.definition_hash, item.source_id]),
    identity: item.authority_ref.id, name: item.display_name, resourceId: item.resource_key,
    capability: item.kind === "controlled_query" ? "受控查询" : item.kind === "knowledge_retrieval" ? "文档检索" : "快照读取",
    input: item.input_summary.join("；") || "原合同未提供摘要", output: item.output_summary.join("；") || "原合同未提供摘要",
    version: item.authority_ref.version ?? "未知版本", publication: "published", verification: verification(item.verification, item.authority_ref),
    description: `来源：${item.source_id ?? "未知"}；指标：${item.metric_id ?? "不适用"}`, limitation: item.limitations.join("；"),
    parameters: [], outputFields: [], enabled: yes(item.enabled), ready: yes(item.ready), sourceReady: yes(item.source_ready),
    sourceVersion: item.source_version ?? "未知", dataAsOf: item.data_as_of ?? "未知", definitionHash: item.authority_ref.definition_hash ?? "未提供",
    verificationBasis: item.verification.basis_ref ?? "无可解析验证证据",
  } satisfies HubService));
  return { resources, services };
}
export function resourceName(id: string): string { return names[id as ResourceKey] ?? "未知来源"; }
export function filterServices(items: readonly HubService[], search: string, source: string, capability: string, publication = ""): HubService[] {
  const query = search.trim().toLocaleLowerCase();
  return items.filter(item => (!source || item.resourceId === source) && (!capability || item.capability === capability)
    && (!publication || item.publication === publication)
    && [item.name, item.identity, resourceName(item.resourceId), item.input, item.output, item.capability].join(" ").toLocaleLowerCase().includes(query));
}
