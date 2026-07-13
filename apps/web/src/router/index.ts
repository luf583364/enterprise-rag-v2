import { createRouter, createWebHistory } from "vue-router";
import ChatView from "@/views/ChatView.vue";
import DialogueView from "@/views/DialogueView.vue";
import HomeView from "@/views/HomeView.vue";
import LoginView from "@/views/LoginView.vue";
import { consoleRoutes } from "@/modules/console/routes";
import { useAuthStore } from "@/stores/auth";

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/login", name: "login", component: LoginView, meta: { layout: "auth" } },
    { path: "/", name: "home", component: HomeView },
    { path: "/dialogue", name: "dialogue", component: DialogueView },
    { path: "/qa", name: "qa", component: ChatView },
    {
      path: "/business",
      name: "business",
      component: () => import("@/views/BusinessView.vue"),
    },
    {
      path: "/knowledge",
      name: "knowledge",
      component: () => import("@/views/KnowledgeView.vue"),
    },
    // AI data-platform console (deep-blue admin shell). See modules/console.
    // The old /console + /observability now fold into the unified /admin console.
    ...consoleRoutes,
    { path: "/console", redirect: "/admin/overview" },
    { path: "/observability", redirect: "/admin/overview" },
  ],
});

router.beforeEach((to) => {
  const auth = useAuthStore();
  const isLogin = to.name === "login";

  if (isLogin) return true;
  if (auth.hasUsableApiKey) return true;

  return {
    path: "/login",
    query: { redirect: to.fullPath },
  };
});
