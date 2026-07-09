import { badCasesMock, queryLogsMock } from "@/modules/console/api/mock/observability";
import type { OverviewKbHealth, OverviewPayload, OverviewRouteShare, OverviewTrendPoint } from "@/modules/console/api/types";

const trend: OverviewTrendPoint[] = [
  { date: "06-26", requests: 962, p95: 2140, avg: 1180 },
  { date: "06-27", requests: 1024, p95: 2080, avg: 1150 },
  { date: "06-28", requests: 889, p95: 2250, avg: 1240 },
  { date: "06-29", requests: 1150, p95: 1990, avg: 1090 },
  { date: "06-30", requests: 1198, p95: 1940, avg: 1060 },
  { date: "07-01", requests: 1246, p95: 1910, avg: 1030 },
  { date: "07-02", requests: 1284, p95: 1900, avg: 1010 },
];

const routeShare: OverviewRouteShare[] = [
  { route: "doc", label: "文档检索", value: 48 },
  { route: "db", label: "数据库查询", value: 27 },
  { route: "hybrid", label: "混合路由", value: 16 },
  { route: "clarify", label: "澄清追问", value: 9 },
];

const kbHealth: OverviewKbHealth[] = [
  { kbId: "enterprise-default", name: "企业知识库·默认", status: "healthy", fileCount: 128, indexNote: "2 小时前更新" },
  { kbId: "carbon-materials", name: "碳材料技术资料", status: "healthy", fileCount: 64, indexNote: "6 小时前更新" },
  { kbId: "logistics-sop", name: "物流 SOP", status: "degraded", fileCount: 22, indexNote: "3 天前更新，建议重建索引" },
];

export const overviewMock: OverviewPayload = {
  metrics: [
    { id: "requests", icon: "route", label: "今日请求", value: "1,284", delta: "较昨日 8.2%", deltaUp: true, tone: "blue" },
    { id: "success", icon: "gauge", label: "成功率", value: "98.2%", delta: "较昨日 0.6%", deltaUp: true, tone: "success" },
    { id: "p95", icon: "flask", label: "p95 延迟", value: "1.9s", delta: "较昨日 3.2%", deltaUp: false, tone: "purple" },
    { id: "badcase", icon: "bug", label: "待处理 Bad Case", value: "132", delta: "较昨日 12", deltaUp: false, tone: "warning" },
    { id: "denied", icon: "shield", label: "权限拒绝", value: "3", delta: "较昨日 1", deltaUp: false, tone: "danger" },
  ],
  trend,
  routeShare,
  anomalies: queryLogsMock.filter((item) => item.refused || item.latency_ms > 2000),
  pendingBadCases: badCasesMock.filter((item) => item.status === "pending"),
  kbHealth,
};
