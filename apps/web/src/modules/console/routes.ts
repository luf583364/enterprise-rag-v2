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
  "/admin/experiments": () => import("@/modules/console/pages/ExperimentsPage.vue"),
  "/admin/releases": () => import("@/modules/console/pages/ReleasesPage.vue"),
  "/admin/knowledge-bases": () => import("@/modules/console/pages/KnowledgeBasesPage.vue"),
  "/admin/documents": () => import("@/modules/console/pages/DocumentsPage.vue"),
  "/admin/indexes": () => import("@/modules/console/pages/IndexVersionsPage.vue"),
  "/admin/model-experiments": () => import("@/modules/console/pages/ModelExperimentsPage.vue"),
  "/admin/retrieval-analysis": () => import("@/modules/console/pages/RetrievalAnalysisPage.vue"),
  "/admin/retrieval-debug": () => import("@/modules/console/pages/RetrievalTestPage.vue"),
  "/admin/query-catalog": () => import("@/modules/console/pages/QueryCatalogPage.vue"),
  "/admin/datasources": () => import("@/modules/console/pages/DatasourcesPage.vue"),
  "/admin/datasets": () => import("@/modules/console/pages/DatasetsPage.vue"),
  "/admin/policies": () => import("@/modules/console/pages/PoliciesPage.vue"),
  "/admin/audit": () => import("@/modules/console/pages/AuditLogPage.vue"),
  "/admin/exports": () => import("@/modules/console/pages/ExportsPage.vue"),
  "/admin/dictionaries": () => import("@/modules/console/pages/DataDictionaryPage.vue"),
  "/admin/model-config": () => import("@/modules/console/pages/ModelConfigPage.vue"),
  "/admin/profile": () => import("@/modules/console/pages/ProfileCenterPage.vue"),
  "/admin/settings": () => import("@/modules/console/pages/SystemSettingsPage.vue"),
};

// Reachable via AppShell.vue's rail (数据字典 / 模型配置) or the ConsoleTopbar
// avatar (个人中心) but intentionally left out of navGroups (nav.ts) so the
// console's own sidebar doesn't duplicate those first-level entry points.
const HIDDEN_NAV_ITEMS: { to: string; label: string; hideConsoleSidebar?: boolean }[] = [
  { to: "/admin/dictionaries", label: "数字字典", hideConsoleSidebar: true },
  { to: "/admin/model-config", label: "模型配置", hideConsoleSidebar: true },
  { to: "/admin/profile", label: "个人中心" },
];

const children: RouteRecordRaw[] = [...allNavItems, ...HIDDEN_NAV_ITEMS].map((item) => ({
  path: item.to.replace(/^\/admin\//, ""),
  name: `admin:${item.to}`,
  component: REAL_PAGES[item.to] ?? PlaceholderPage,
  meta: {
    title: item.label,
    hideConsoleSidebar: "hideConsoleSidebar" in item && item.hideConsoleSidebar === true,
  },
}));

export const consoleRoutes: RouteRecordRaw[] = [
  {
    path: "/admin",
    component: ConsoleLayout,
    children: [{ path: "", redirect: "/admin/overview" }, ...children],
  },
];
