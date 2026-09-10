export type DashboardStatusTone = "ready" | "partial" | "attention" | "unavailable";

export interface DashboardStatusItem {
  id: "runtime" | "observability" | "knowledge";
  label: string;
  status: string;
  detail: string;
  tone: DashboardStatusTone;
}

export interface DashboardMetric {
  id: string;
  label: string;
  value: string;
  comparison: string;
  definition: string;
}

export interface DashboardTrendPoint {
  date: string;
  requests: number;
  averageLatencyMs: number;
  p95LatencyMs: number;
}

export interface DashboardAttentionItem {
  id: string;
  title: string;
  meta: string;
  reason: string;
}

export interface DashboardRouteShare {
  id: string;
  label: string;
  value: number;
  description: string;
}

export interface DashboardKnowledgeBase {
  id: string;
  name: string;
  status: string;
  tone: DashboardStatusTone;
  files: number;
  detail: string;
}

export interface OverviewDashboardModel {
  generatedAt: string;
  rangeLabel: string;
  coverageLabel: string;
  statuses: DashboardStatusItem[];
  metrics: DashboardMetric[];
  trend: DashboardTrendPoint[];
  attentionRequests: DashboardAttentionItem[];
  badCases: DashboardAttentionItem[];
  routeShare: DashboardRouteShare[];
  knowledgeBases: DashboardKnowledgeBase[];
}
