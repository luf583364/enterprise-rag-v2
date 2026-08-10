import type { RouteComponent, RouteRecordRaw } from "vue-router";

import ConsoleLayout from "@/modules/console/layout/ConsoleLayout.vue";
import { allNavItems } from "@/modules/console/nav";

const REAL_PAGES: Record<string, () => Promise<RouteComponent>> = {
  "/admin/overview": () => import("@/modules/console/pages/OverviewPage.vue"),
  "/admin/traces": () => import("@/modules/console/pages/TracesPage.vue"),
  "/admin/bad-cases": () => import("@/modules/console/pages/BadCasesPage.vue"),
  "/admin/evaluations": () => import("@/modules/console/pages/EvaluationCenterPage.vue"),
  "/admin/datasources": () => import("@/modules/console/pages/DatasourcesPage.vue"),
  "/admin/knowledge-bases": () => import("@/modules/console/pages/KnowledgeBasesPage.vue"),
  "/admin/query-catalog": () => import("@/modules/console/pages/QueryCatalogPage.vue"),
  "/admin/users": () => import("@/modules/console/pages/UserManagementPage.vue"),
  "/admin/policies": () => import("@/modules/console/pages/PoliciesPage.vue"),
  "/admin/exports": () => import("@/modules/console/pages/ExportsPage.vue"),
  "/admin/dictionaries": () => import("@/modules/console/pages/DataDictionaryPage.vue"),
  "/admin/model-config": () => import("@/modules/console/pages/ModelConfigPage.vue"),
};

const LEGACY_REDIRECTS: Array<{
  from: string;
  to: string | { path: string; query?: Record<string, string> };
}> = [
  { from: "/admin/datasets", to: "/admin/bad-cases" },
  { from: "/admin/experiments", to: "/admin/evaluations" },
  {
    from: "/admin/retrieval-analysis",
    to: { path: "/admin/evaluations", query: { view: "retrieval" } },
  },
  {
    from: "/admin/retrieval-debug",
    to: { path: "/admin/evaluations", query: { view: "retrieval" } },
  },
  {
    from: "/admin/model-experiments",
    to: { path: "/admin/evaluations", query: { view: "model" } },
  },
  { from: "/admin/documents", to: "/knowledge" },
  { from: "/admin/indexes", to: "/knowledge" },
  { from: "/admin/releases", to: "/admin/overview" },
  { from: "/admin/delivery-preview", to: "/admin/overview" },
  { from: "/admin/audit", to: "/admin/overview" },
  { from: "/admin/settings", to: "/admin/datasources" },
];

const visibleChildren: RouteRecordRaw[] = allNavItems.map((item) => ({
  path: item.to.replace(/^\/admin\//, ""),
  name: `admin:${item.to}`,
  component: REAL_PAGES[item.to],
  meta: { title: item.label, consoleArea: item.area },
}));

const redirectChildren: RouteRecordRaw[] = LEGACY_REDIRECTS.map((item) => ({
  path: item.from.replace(/^\/admin\//, ""),
  redirect: item.to,
}));

export const consoleRoutes: RouteRecordRaw[] = [
  {
    path: "/admin",
    component: ConsoleLayout,
    meta: { requiresAdmin: true },
    children: [
      { path: "", redirect: "/admin/overview" },
      ...visibleChildren,
      {
        path: "profile",
        name: "profile",
        component: () => import("@/modules/console/pages/ProfileCenterPage.vue"),
        meta: {
          title: "个人中心",
          requiresAdmin: false,
          hideConsoleSidebar: true,
        },
      },
      ...redirectChildren,
    ],
  },
];
