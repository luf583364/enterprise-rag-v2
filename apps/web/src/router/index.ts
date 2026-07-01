import { createRouter, createWebHistory } from "vue-router";
import ChatView from "@/views/ChatView.vue";
import { consoleRoutes } from "@/modules/console/routes";

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", name: "chat", component: ChatView },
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
