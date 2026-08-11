import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    include: ["e2e/showcase/**/*.test.ts"],
    exclude: ["node_modules/**", "dist/**"],
  },
});
