import { fileURLToPath } from "node:url";
import pluginVue from "eslint-plugin-vue";
import { configureVueProject, defineConfigWithVueTs, vueTsConfigs } from "@vue/eslint-config-typescript";

configureVueProject({ rootDir: fileURLToPath(new URL("./src", import.meta.url)) });

export default defineConfigWithVueTs(
  {
    ignores: ["dist", "showcase/dist", "coverage", "**/*.timestamp-*.mjs", ".pytest_cache", ".audit/**"],
  },
  pluginVue.configs["flat/recommended"],
  vueTsConfigs.recommended,
  {
    rules: {
      "vue/max-attributes-per-line": "off",
      "vue/singleline-html-element-content-newline": "off",
    },
  },
  {
    files: ["**/*.d.ts"],
    rules: {
      "@typescript-eslint/no-empty-object-type": "off",
      "@typescript-eslint/no-explicit-any": "off",
    },
  },
);
