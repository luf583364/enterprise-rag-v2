import { fileURLToPath, URL } from "node:url";
import { defineConfig } from "vitest/config";
import vue from "@vitejs/plugin-vue";

const apiProxyTarget = process.env.VITE_DEV_API_PROXY_TARGET ?? "http://127.0.0.1:5100";

export default defineConfig({
  plugins: [vue(), {
    name: "development-sales-preview",
    apply: "serve",
    configureServer(server) {
      const root = fileURLToPath(new URL("./.audit/development-sales/", import.meta.url)).replaceAll("\\", "/");
      server.middlewares.use((request, response, next) => {
        const pathname = request.url?.split("?")[0] ?? "";
        if (!pathname.startsWith("/development-sales/")) return next();
        const filename = pathname.slice("/development-sales/".length) || "index.html";
        if (!/^(index|report-\d+)\.html$/.test(filename)) {
          response.statusCode = 404;
          return response.end();
        }
        // Keep explicitly exported development data out of production public assets.
        request.url = `/@fs/${root}${filename}`;
        next();
      });
    },
  }, {
    name: "reload-pinia-stores",
    handleHotUpdate({ file, server }) {
      // Component HMR retains Pinia instances and their request closures.
      // State-module changes need a fresh page; component edits still use HMR.
      if (file.replaceAll("\\", "/").includes("/src/stores/") &&
          file.endsWith(".ts") && !file.endsWith(".test.ts")) {
        server.ws.send({ type: "full-reload" });
        return [];
      }
    },
  }, {
    name: "isolate-visual-fixture-cache",
    config(config) {
      // Port-zero visual checks run in separate processes alongside the dev server.
      // Sharing .vite overwrites its prebundled chunks and splits ECharts registries.
      if (config.server?.port === 0 && !config.cacheDir) {
        return {
          cacheDir: fileURLToPath(new URL(`./node_modules/.vite-fixtures/${process.pid}`, import.meta.url)),
        };
      }
    },
  }],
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
    open: process.env.VITE_DEV_NO_OPEN === "1" ? false : "/login",
    proxy: {
      "/api": apiProxyTarget,
    },
  },
  test: {
    exclude: ["node_modules/**", "dist/**", "e2e/**", "**/.pytest_cache/**"],
  },
});
