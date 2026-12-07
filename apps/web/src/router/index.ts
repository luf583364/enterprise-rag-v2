import { createRouter, createWebHistory } from "vue-router";

import { consoleRoutes } from "@/modules/console/routes";
import { useAuthStore } from "@/stores/auth";
import { useSessionsStore } from "@/stores/sessions";
import { loginRedirectTarget } from "./loginRedirect";
import type { CapabilityKey } from "@/types/identity";

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: "/login",
      name: "login",
      component: () => import("@/views/LoginView.vue"),
      meta: { layout: "auth" },
    },
    {
      path: "/change-password",
      name: "change-password",
      component: () => import("@/views/ChangePasswordView.vue"),
      meta: { layout: "auth" },
    },
    { path: "/", name: "home", component: () => import("@/views/HomeView.vue") },
    {
      path: "/dialogue",
      name: "dialogue",
      component: () => import("@/views/DialogueView.vue"),
    },
    { path: "/business", name: "business", component: () => import("@/views/BusinessView.vue") },
    {
      path: "/sales-bi",
      name: "sales-bi",
      component: () => import("@/views/SalesBiView.vue"),
      meta: { requiredAnyCapabilities: ["business.analytics.execute"] },
    },
    {
      path: "/logistics-bi",
      name: "logistics-bi",
      component: () => import("@/views/SalesBiView.vue"),
      props: { domain: "logistics" },
      meta: { requiredAnyCapabilities: ["business.analytics.execute"] },
    },
    {
      path: "/foreign-trade",
      name: "foreign-trade",
      component: () => import("@/views/ForeignTradeView.vue"),
      meta: { requiredAnyCapabilities: ["system.platform.manage"] },
    },
    { path: "/knowledge", name: "knowledge", component: () => import("@/views/KnowledgeView.vue") },
    { path: "/attachments", name: "attachments", component: () => import("@/views/MyAttachmentsView.vue") },
    { path: "/notifications", name: "notifications", component: () => import("@/views/NotificationsView.vue") },
    ...consoleRoutes,
  ],
});

router.beforeEach(async (to) => {
  const auth = useAuthStore();
  await auth.initialize();

  if (to.name === "login") {
    if (!auth.isAuthenticated) return true;
    return auth.user?.must_change_password ? "/change-password" : loginRedirectTarget(to.query.redirect);
  }
  if (!auth.isAuthenticated) {
    return { path: "/login", query: { redirect: to.fullPath } };
  }
  if (auth.user?.must_change_password && to.name !== "change-password") {
    return "/change-password";
  }
  if (to.name === "dialogue" && to.query.new === "1") {
    // Prepare the welcome session before mounting; consume the intent so refresh restores history normally.
    const identityRevision = auth.identityRevision;
    await useSessionsStore().ensureHydrated(true);
    if (!auth.isAuthenticated || identityRevision !== auth.identityRevision) return "/login";
    const query = { ...to.query };
    delete query.new;
    return { path: to.path, query, hash: to.hash, replace: true };
  }
  const requiredAnyCapabilities = to.meta.requiredAnyCapabilities as
    | CapabilityKey[]
    | undefined;
  if (
    requiredAnyCapabilities?.length &&
    !requiredAnyCapabilities.some((key) => auth.hasCapability(key))
  ) {
    return "/";
  }
  return true;
});
