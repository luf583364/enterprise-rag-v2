import type { RouteComponent, RouteRecordRaw } from "vue-router";

import ConsoleLayout from "@/modules/console/layout/ConsoleLayout.vue";
import { allNavItems } from "@/modules/console/nav";

const REAL_PAGES: Record<string, () => Promise<RouteComponent>> = {
  "/admin/managed-skills": () => import("@/views/ManagedSkillsPage.vue"),
  "/admin/data-services": () => import("@/modules/console/pages/DataServicesPage.vue"),
  "/admin/overview": () => import("@/modules/console/pages/OverviewPage.vue"),
  "/admin/traces": () => import("@/modules/console/pages/TracesPage.vue"),
  "/admin/bad-cases": () => import("@/modules/console/pages/BadCasesPage.vue"),
  "/admin/answer-feedback": () => import("@/modules/console/pages/AnswerFeedbackPage.vue"),
  "/admin/datasources": () => import("@/modules/console/pages/DatasourcesPage.vue"),
  "/admin/knowledge-bases": () => import("@/modules/console/pages/KnowledgeBasesPage.vue"),
  "/admin/query-catalog": () => import("@/modules/console/pages/QueryCatalogPage.vue"),
  "/admin/users": () => import("@/modules/console/pages/UserManagementPage.vue"),
  "/admin/roles": () => import("@/modules/console/pages/RoleManagementPage.vue"),
  "/admin/authorization-operations": () =>
    import("@/modules/console/pages/AuthorizationOperationsPage.vue"),
  "/admin/policies": () => import("@/modules/console/pages/PoliciesPage.vue"),
  "/admin/exports": () => import("@/modules/console/pages/ExportsPage.vue"),
  "/admin/report-schedules": () => import("@/modules/console/pages/ReportSchedulesPage.vue"),
  "/admin/report-notifications": () =>
    import("@/modules/console/pages/ReportNotificationsPage.vue"),
  "/admin/dictionaries": () => import("@/modules/console/pages/DataDictionaryPage.vue"),
  "/admin/model-config": () => import("@/modules/console/pages/ModelConfigPage.vue"),
};

const visibleChildren: RouteRecordRaw[] = allNavItems.map((item) => ({
  path: item.to.replace(/^\/admin\//, ""),
  name: `admin:${item.to}`,
  component: REAL_PAGES[item.to],
  props: item.id === "traces" || item.id === "bad-cases"
    ? route => ({ linkedId: typeof route.query.record === "string" ? route.query.record : undefined })
    : false,
  meta: {
    title: item.label,
    consoleArea: item.area,
    requiredAnyCapabilities: item.requiredAnyCapabilities,
  },
}));

export const consoleRoutes: RouteRecordRaw[] = [
  {
    path: "/admin",
    component: ConsoleLayout,
    children: [
      { path: "", redirect: "/admin/overview" },
      ...visibleChildren,
      {
        path: "profile",
        name: "profile",
        component: () => import("@/modules/console/pages/ProfileCenterPage.vue"),
        meta: {
          title: "个人中心",
          hideConsoleSidebar: true,
        },
      },
    ],
  },
];
