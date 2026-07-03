import type { RouteComponent, RouteRecordRaw } from "vue-router";

import ConsoleLayout from "@/modules/console/layout/ConsoleLayout.vue";
import PlaceholderPage from "@/modules/console/components/PlaceholderPage.vue";
import { allNavItems } from "@/modules/console/nav";

// Pages with a real implementation this iteration. Everything else in the nav
// renders the unified PlaceholderPage until its phase (backend contract pending).
const REAL_PAGES: Record<string, () => Promise<RouteComponent>> = {
  "/admin/overview": () => import("@/modules/console/pages/OverviewPage.vue"),
  "/admin/traces": () => import("@/modules/console/pages/TracesPage.vue"),
  "/admin/bad-cases": () => import("@/modules/console/pages/BadCasesPage.vue"),
  "/admin/model-experiments": () => import("@/modules/console/pages/ModelExperimentsPage.vue"),
  "/admin/retrieval-analysis": () => import("@/modules/console/pages/RetrievalAnalysisPage.vue"),
  "/admin/query-catalog": () => import("@/modules/console/pages/QueryCatalogPage.vue"),
  "/admin/datasources": () => import("@/modules/console/pages/DatasourcesPage.vue"),
};

const children: RouteRecordRaw[] = allNavItems.map((item) => ({
  path: item.to.replace(/^\/admin\//, ""),
  name: `admin:${item.to}`,
  component: REAL_PAGES[item.to] ?? PlaceholderPage,
  meta: { title: item.label },
}));

export const consoleRoutes: RouteRecordRaw[] = [
  {
    path: "/admin",
    component: ConsoleLayout,
    children: [{ path: "", redirect: "/admin/overview" }, ...children],
  },
];
