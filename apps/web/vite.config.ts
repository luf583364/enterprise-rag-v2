import { fileURLToPath, URL } from "node:url";
import { defineConfig } from "vitest/config";
import vue from "@vitejs/plugin-vue";

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
      // canonical contract source — wire web/types to shared-types
      "@shared": fileURLToPath(new URL("../../packages/shared-types/src", import.meta.url)),
    },
  },
  server: {
    host: "127.0.0.1",
    port: 5173,
    open: "/login",
    proxy: {
      "/api": "http://127.0.0.1:5100",
    },
  },
  test: {
    exclude: ["node_modules/**", "dist/**", "e2e/**"],
  },
});
