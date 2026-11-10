// Presentation-only view data; not a runtime resource, service or entity registry.
export interface HubStatus { label: string; tone: "neutral" | "info" | "warning" | "danger" }
export const hubStatuses = {
  ready: { label: "配置就绪 · 演示", tone: "info" }, pending: { label: "待配置 · 演示", tone: "neutral" },
  published: { label: "已发布 · 演示", tone: "info" }, draft: { label: "未发布 · 演示", tone: "neutral" },
  testing: { label: "测试中 · 演示", tone: "info" }, failed: { label: "发布失败 · 演示", tone: "danger" },
  unknown: { label: "状态未知 · 演示", tone: "neutral" }, unverified: { label: "未验证", tone: "neutral" },
  review: { label: "待确认 · 演示", tone: "warning" },
} as const satisfies Record<string, HubStatus>;
export interface HubResource {
  id: string; name: string; kind: "knowledge" | "sales" | "logistics" | "trade";
  type: string; access: string; description: string; configuration: "ready" | "pending";
  publication: "published" | "draft"; verification: "unverified"; updatedAt: string; scope: string; review: string;
}
export type PublicationStatus = "published" | "draft" | "testing" | "failed" | "unknown";
export interface HubService {
  id: string; name: string; resourceId: string; capability: string; input: string; output: string;
  version: string; publication: PublicationStatus; verification: "unverified"; description: string; limitation: string;
  parameters: readonly { name: string; type: string; required: boolean; description: string }[];
  outputFields: readonly { name: string; type: string; description: string }[];
}
export interface HubEntity { id: string; name: string; resourceId: string; key: string; grain: string }
export interface HubMapping {
  id: string; entityId: string; targetEntityId: string; status: "review"; version: string;
  cardinality: string; grain: string; method: string;
  fields: readonly { source: string; target: string; meaning: string }[];
  issue: string; note: string;
}
export interface HubCatalog {
  mode: "demo"; resources: readonly HubResource[]; services: readonly HubService[];
  entities: readonly HubEntity[]; mappings: readonly HubMapping[];
}
export const demoCatalog: HubCatalog = {
  mode: "demo",
  resources: [
    { id: "knowledge", name: "企业知识库", kind: "knowledge", type: "文档知识库", access: "受控文档检索（示例）",
      description: "制度、业务文档与企业知识的资源入口。", configuration: "ready", publication: "published", verification: "unverified",
      updatedAt: "尚未接入 · 无更新时间", scope: "可见文档与发布版本，以正式授权结果为准。", review: "核对知识来源、文档版本及引用溯源。" },
    { id: "sales", name: "销售数据库", kind: "sales", type: "关系型数据库", access: "只读业务查询（示例）",
      description: "销售订单、明细查询与经营汇总的资源入口。", configuration: "ready", publication: "draft", verification: "unverified",
      updatedAt: "尚未接入 · 无更新时间", scope: "实体、行与字段范围，以正式授权结果为准。", review: "核对订单粒度、指标口径及可见范围。" },
    { id: "logistics", name: "物流数据库", kind: "logistics", type: "关系型数据库", access: "只读业务查询（示例）",
      description: "物流运单、运输明细与状态查询的资源入口。", configuration: "ready", publication: "draft", verification: "unverified",
      updatedAt: "尚未接入 · 无更新时间", scope: "来源绑定与时间范围，以正式授权结果为准。", review: "核对运单粒度、时间口径与跨源关联依据。" },
    { id: "trade", name: "外贸数据库", kind: "trade", type: "关系型数据库", access: "待确认接入方式",
      description: "外贸合同与业务查询的规划资源入口。", configuration: "pending", publication: "draft", verification: "unverified",
      updatedAt: "尚未接入 · 无更新时间", scope: "数据范围与负责人尚待业务确认。", review: "先确认服务边界、来源和业务语义。" },
  ],
  services: [
    { id: "demo.sales.summary", name: "销售经营概览", resourceId: "sales", capability: "汇总分析",
      input: "时间范围、授权业务范围", output: "汇总结果与证据说明", version: "demo-v0.2", publication: "testing", verification: "unverified",
      description: "展示销售经营汇总的输入与输出，页面不计算业务指标。", limitation: "指标口径、时间粒度与授权范围均未核验。",
      parameters: [{ name: "start_date", type: "日期", required: true, description: "开始日期" }, { name: "end_date", type: "日期", required: true, description: "结束日期" }, { name: "region", type: "字符串", required: false, description: "区域范围（示例）" }],
      outputFields: [{ name: "metrics", type: "汇总表", description: "经授权的指标结果" }, { name: "evidence", type: "证据列表", description: "结果来源与限制" }] },
    { id: "demo.sales.orders", name: "销售订单查询", resourceId: "sales", capability: "明细查询",
      input: "订单条件、授权业务范围", output: "订单明细与来源说明", version: "demo-v0.1", publication: "draft", verification: "unverified",
      description: "按条件查看销售订单的服务示例，不执行数据库查询。", limitation: "字段与订单粒度需以正式服务合同为准。",
      parameters: [{ name: "order_no", type: "字符串", required: false, description: "示例订单号" }, { name: "date_range", type: "日期区间", required: true, description: "查询时间范围" }],
      outputFields: [{ name: "orders", type: "明细列表", description: "订单记录" }, { name: "source", type: "来源说明", description: "数据来源与版本" }] },
    { id: "demo.logistics.shipments", name: "物流运单查询", resourceId: "logistics", capability: "明细查询",
      input: "运单条件、授权业务范围", output: "运单明细与来源说明", version: "demo-v0.1", publication: "draft", verification: "unverified",
      description: "用于展示物流查询目录，不代表跨源关系已经成立。", limitation: "运单关联键和时间口径尚待确认。",
      parameters: [{ name: "tracking_no", type: "字符串", required: true, description: "示例运单号" }],
      outputFields: [{ name: "shipments", type: "明细列表", description: "运单及业务状态" }, { name: "source", type: "来源说明", description: "查询来源" }] },
    { id: "demo.logistics.summary", name: "物流时效分析", resourceId: "logistics", capability: "汇总分析",
      input: "时间范围、运输方式", output: "时效汇总与限制说明", version: "demo-v0.1", publication: "failed", verification: "unverified",
      description: "用于展示服务发布失败时的目录样式。", limitation: "失败为演示场景，没有真实发布任务或错误日志。",
      parameters: [{ name: "date_range", type: "日期区间", required: true, description: "汇总时间范围" }],
      outputFields: [{ name: "summary", type: "汇总表", description: "时效结果（示例）" }] },
    { id: "demo.knowledge.search", name: "企业知识检索", resourceId: "knowledge", capability: "文档检索",
      input: "问题、允许的知识范围", output: "内容片段、来源与引用", version: "demo-v0.1", publication: "published", verification: "unverified",
      description: "展示文档检索服务的目录信息；发布标签仅演示状态外观。", limitation: "未核验文档可见范围、版本及引用完整性。",
      parameters: [{ name: "query", type: "字符串", required: true, description: "检索问题" }, { name: "knowledge_scope", type: "范围", required: true, description: "允许的知识范围" }],
      outputFields: [{ name: "fragments", type: "片段列表", description: "匹配内容与来源" }, { name: "citations", type: "引用列表", description: "文档及版本引用" }] },
    { id: "demo.trade.orders", name: "外贸订单查询", resourceId: "trade", capability: "明细查询",
      input: "订单号、客户条件", output: "订单明细与来源说明", version: "demo-v0.1", publication: "unknown", verification: "unverified",
      description: "用于展示目录状态尚不可知的服务条目。", limitation: "来源未连接，状态未知；不得据此判断服务已发布或可调用。",
      parameters: [{ name: "trade_no", type: "字符串", required: false, description: "示例外贸订单号" }], outputFields: [] },
    { id: "demo.trade.overview", name: "外贸业务概览", resourceId: "trade", capability: "汇总分析",
      input: "待业务确认", output: "待业务确认", version: "demo-v0.1", publication: "draft", verification: "unverified",
      description: "规划条目，用于预览未来服务目录布局。", limitation: "接入方式与服务边界未确认，不能调用。", parameters: [], outputFields: [] },
  ],
  entities: [
    { id: "customer", name: "客户", resourceId: "sales", key: "customer_id", grain: "客户主体；同一性尚待确认。" },
    { id: "order", name: "销售订单", resourceId: "sales", key: "order_no", grain: "订单头；与订单行的区别尚待确认。" },
    { id: "shipment", name: "发货单", resourceId: "logistics", key: "shipment_id", grain: "发货单；拆单、合单规则尚待确认。" },
    { id: "waybill", name: "物流运单", resourceId: "logistics", key: "tracking_no", grain: "运输运单；与运输明细的区别尚待确认。" },
    { id: "product", name: "产品", resourceId: "sales", key: "product_id", grain: "产品主数据；历史编码同一性尚待确认。" },
    { id: "trade", name: "外贸订单", resourceId: "trade", key: "trade_no", grain: "外贸订单头；与合同的对应关系尚待确认。" },
  ],
  mappings: [
    { id: "demo.order-shipment", entityId: "order", targetEntityId: "shipment", status: "review", version: "demo-v0.1",
      cardinality: "1 : N（假设）", grain: "订单头 → 发货单；不包含订单行。", method: "字段匹配（拟）",
      fields: [{ source: "order_no", target: "sales_order_ref", meaning: "示例订单标识；唯一性与空值规则待核对。" }],
      issue: "订单与发货单关联键待确认", note: "拆单、合单与重复键可能改变关联基数；示例不能作为业务事实。" },
    { id: "demo.shipment-waybill", entityId: "shipment", targetEntityId: "waybill", status: "review", version: "demo-v0.1",
      cardinality: "1 : N（假设）", grain: "发货单 → 运单；运输分段粒度待确认。", method: "字段匹配（拟）",
      fields: [{ source: "shipment_id", target: "shipment_ref", meaning: "发货单示例引用；不能据此跨源查询。" }],
      issue: "发货与运单的数据粒度待确认", note: "一单多运、运输分段和回单关系未核验。" },
    { id: "demo.order-customer", entityId: "order", targetEntityId: "customer", status: "review", version: "demo-v0.1",
      cardinality: "N : 1（假设）", grain: "订单头 → 客户主体。", method: "标识匹配（拟）",
      fields: [{ source: "customer_id", target: "customer_id", meaning: "同名字段不代表同一客户编码体系。" }],
      issue: "客户主体同一性待确认", note: "需区分签约方、付款方与收货方，不得仅按名称合并。" },
    { id: "demo.trade-customer", entityId: "trade", targetEntityId: "customer", status: "review", version: "demo-v0.1",
      cardinality: "未确认", grain: "外贸订单 → 客户主体。", method: "规则转换（拟）",
      fields: [{ source: "customer_code", target: "customer_id", meaning: "示例编码转换；映射依据尚不存在。" }],
      issue: "外贸客户跨源同一性待确认", note: "不同来源的客户编码与别名需由业务负责人确认。" },
    { id: "demo.order-product", entityId: "order", targetEntityId: "product", status: "review", version: "demo-v0.1",
      cardinality: "N : N（假设）", grain: "订单行 → 产品；需先确认订单行粒度。", method: "字典映射（拟）",
      fields: [{ source: "product_code", target: "product_id", meaning: "示例产品编码；历史别名尚待核对。" }],
      issue: "产品历史编码与别名待确认", note: "一个订单可能包含多个产品，订单头不可直接代替订单行关联。" },
    { id: "demo.trade-order", entityId: "trade", targetEntityId: "order", status: "review", version: "demo-v0.1",
      cardinality: "未确认", grain: "外贸订单头 → 销售订单头。", method: "待定义", fields: [],
      issue: "外贸与销售订单关联依据缺失", note: "暂无可核验的关联字段；需确认来源和业务依据，当前不可执行。" },
  ],
};
export function resourceName(id: string): string {
  return demoCatalog.resources.find(resource => resource.id === id)?.name ?? "未知来源";
}
export function filterServices(services: readonly HubService[], search: string, source: string, capability: string, publication = ""): HubService[] {
  const query = search.trim().toLocaleLowerCase();
  return services.filter(service => (!source || service.resourceId === source)
    && (!capability || service.capability === capability)
    && (!publication || service.publication === publication)
    && [service.name, service.id, resourceName(service.resourceId), service.capability, service.input, service.output]
      .join(" ").toLocaleLowerCase().includes(query));
}
export function entityById(id: string): HubEntity {
  const entity = demoCatalog.entities.find(item => item.id === id);
  if (!entity) throw new Error(`Unknown demo entity: ${id}`);
  return entity;
}
