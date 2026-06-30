import { createRouter, createWebHistory } from "vue-router";
import ChatView from "@/views/ChatView.vue";

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", name: "chat", component: ChatView },
    // P4-C: KB management (three-column admin). Lazy so the chat bundle stays lean.
    { path: "/admin", name: "admin", component: () => import("@/views/AdminView.vue") },
  ],
});
