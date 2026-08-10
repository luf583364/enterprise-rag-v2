import { createRouter, createWebHistory } from "vue-router";

import { consoleRoutes } from "@/modules/console/routes";
import { useAuthStore } from "@/stores/auth";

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
    { path: "/qa", redirect: "/dialogue" },
    { path: "/business", name: "business", component: () => import("@/views/BusinessView.vue") },
    { path: "/knowledge", name: "knowledge", component: () => import("@/views/KnowledgeView.vue") },
    ...consoleRoutes,
    { path: "/console", redirect: "/admin/overview" },
    { path: "/observability", redirect: "/admin/overview" },
  ],
});

router.beforeEach(async (to) => {
  const auth = useAuthStore();
  await auth.initialize();

  if (to.name === "login") {
    if (!auth.isAuthenticated) return true;
    return auth.user?.must_change_password ? "/change-password" : "/";
  }
  if (!auth.isAuthenticated) {
    return { path: "/login", query: { redirect: to.fullPath } };
  }
  if (auth.user?.must_change_password && to.name !== "change-password") {
    return "/change-password";
  }
  if (to.meta.requiresAdmin === true && !auth.isAdmin) {
    return "/";
  }
  return true;
});
