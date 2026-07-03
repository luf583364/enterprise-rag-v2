import type { DatasourceInfo, QueryCatalogEntry } from "@/modules/console/api/types";

export const queryCatalogMock: QueryCatalogEntry[] = [
  {
    queryId: "sales_order_detail",
    queryType: "sales_order",
    description: "按订单号查询销售订单详情。",
    requiredSlots: ["order_no"],
    allowedRoles: ["system"],
    datasource: "sales_db",
  },
  {
    queryId: "express_order_detail",
    queryType: "express_order",
    description: "按运单号查询物流详情。",
    requiredSlots: ["express_no"],
    allowedRoles: ["system"],
    datasource: "express_db",
  },
  {
    queryId: "express_by_sales_order",
    queryType: "express_by_order",
    description: "按订单号反查关联运单。",
    requiredSlots: ["order_no"],
    allowedRoles: ["system"],
    datasource: "express_db",
  },
];

export const datasourcesMock: DatasourceInfo[] = [
  { name: "sales_db", dialect: "oracle", hostMasked: "17********07", status: "configured" },
  { name: "express_db", dialect: "oracle", hostMasked: "17********05", status: "configured" },
];
