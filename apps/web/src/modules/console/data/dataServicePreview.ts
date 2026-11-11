import type { ResourceKey } from "@shared/dataServiceHub";
import type { HubResource, HubService } from "./dataServiceCatalog";
import { demoCatalog } from "./dataServiceDemo";

// Adapt existing UI examples only; never feed them into the real catalog response.
const resourceKey = (id: string): ResourceKey => id === "trade" ? "foreign_trade" : id as ResourceKey;
export const demoResources: HubResource[] = demoCatalog.resources.map(item => ({
  ...item, id: resourceKey(item.id), configuration: item.configuration === "pending" ? "incomplete" : item.configuration,
  publication: item.publication === "draft" ? "not_published" : item.publication, verification: "not_verified",
  description: `演示数据：${item.description} 不代表真实连接、配置或发布结果。`,
  review: "演示资源，无真实发布引用。", scope: "静态预览，不授予业务访问或执行权限。",
}));
export const demoServices: HubService[] = demoCatalog.services.map(item => ({
  ...item, resourceId: resourceKey(item.resourceId), identity: item.id, verification: "not_verified",
  description: `演示数据：${item.description}`, limitation: `待连接真实服务。${item.limitation}`,
  parameters: [], outputFields: [], enabled: "不适用 · 演示", ready: "不适用 · 演示", sourceReady: "未知",
  sourceVersion: "演示版本", dataAsOf: "待连接真实服务", definitionHash: "无真实定义",
  verificationBasis: "未验证 · 无运行凭据",
}));
