import { createRouter, createWebHistory } from "vue-router";
import ChatView from "@/views/ChatView.vue";

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", name: "chat", component: ChatView },
    // P2+: { path: "/kb", ... }, { path: "/kb/:id/doc/:docId", ... }, { path: "/observability", ... }
  ],
});
