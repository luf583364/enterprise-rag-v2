import { createRouter, createWebHistory } from "vue-router";
import ChatView from "@/views/ChatView.vue";

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", name: "chat", component: ChatView },
    {
      path: "/knowledge",
      name: "knowledge",
      component: () => import("@/views/KnowledgeView.vue"),
    },
    {
      path: "/console",
      name: "console",
      component: () => import("@/views/ConsoleView.vue"),
    },
    { path: "/admin", redirect: "/knowledge" },
    { path: "/observability", redirect: "/console" },
  ],
});
