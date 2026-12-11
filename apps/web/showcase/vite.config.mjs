import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";
import { fixtureFor } from "../../../scripts/fixtures/theme-suite-api.mjs";

const { themeFixtureFor } = await import(
  new URL("../../../scripts/fixtures/theme-consistency-api.mjs", import.meta.url).href
);
const local = (path) => fileURLToPath(new URL(path, import.meta.url));
const read = (path) => readFileSync(local(path), "utf8");
const capabilities = [
  ...read("../src/types/identity.ts").matchAll(/^\s*\| "([a-z_]+\.[a-z_.]+)"/gm),
].map((m) => m[1]);
const paths = [
  ...read("../../../scripts/fixtures/theme-consistency-api.mjs").matchAll(
    /['"](\/api\/[a-z0-9/-]+)['"]/g,
  ),
].map((m) => m[1]);
for (const suffix of [
  "draft",
  "state",
  "providers",
  "destinations",
  "environment",
  "releases",
  "availability",
])
  paths.push("/api/model-access/v1/" + suffix);
const records = Object.fromEntries(
  paths.map((path) => [path, themeFixtureFor(path, "GET", {}, capabilities)]),
);
const template = themeFixtureFor("/api/data/sales/query", "POST", {
  rule_id: "sales_amount_total",
}).answer_view;
const templateKb = (id) =>
  fixtureFor("/api/admin/knowledge-base-operations/kb/example-product/" + id);
const seed = {
  capabilities,
  records,
  template,
  catalog: templateKb("documents"),
  readiness: templateKb("publish-readiness"),
};
const sha = (file) => createHash("sha256").update(read(file)).digest("hex");
seed.sampleHash = sha("./trade-sample.json");
seed.tradeRuleHash = sha("./businessData.js");
const policy =
  "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'none'; frame-src 'self' blob:; worker-src 'self' blob:; base-uri 'none'; form-action 'none'";
export default defineConfig({
  root: local("../"),
  envDir: false,
  resolve: {
    alias: {
      "@/modules/console/api/mock/observability": "virtual:unused-console-fixtures",
      "@": local("../src"),
      "@shared": local("../../../packages/shared-types/src"),
    },
  },
  define: {
    "import.meta.env.VITE_SHOWCASE_VISITOR": JSON.stringify("visitor"),
    "import.meta.env.VITE_SHOWCASE_PASSPHRASE": JSON.stringify("TradeDemo26"),
    "import.meta.env.VITE_SHOWCASE_BUSINESS_DAY": JSON.stringify("2025-12-22"),
    "import.meta.env.VITE_SHOWCASE_SCENARIOS": JSON.stringify(JSON.stringify(JSON.parse(read("./trade-sample.json")).scenarios)),
  },
  plugins: [
    vue(),
    {
      name: "public-offline-data",
      resolveId(id) {
        if (["virtual:showcase-seed", "virtual:unused-console-fixtures"].includes(id))
          return "\0" + id;
      },
      load(id) {
        if (id === "\0virtual:showcase-seed") return "export default " + JSON.stringify(seed);
        // The original console eagerly initializes test-only arrays even in a release build.
        if (id === "\0virtual:unused-console-fixtures")
          return "export const queryLogsMock=[],auditLogsMock=[],badCasesMock=[],badCandidatesMock=[];";
      },
      transformIndexHtml: {
        order: "pre",
        handler(html) {
          return html
            .replace("/src/main.ts", "/showcase/main.js")
            .replace(
              "<title>enterprise-rag-v2</title>",
              '<meta http-equiv="Content-Security-Policy" content="' +
                policy +
                '"><title>DHE 企业知识中枢 · 只读演示</title>',
            );
        },
      },
    },
  ],
  build: { outDir: local("./dist"), emptyOutDir: true, sourcemap: false },
});
