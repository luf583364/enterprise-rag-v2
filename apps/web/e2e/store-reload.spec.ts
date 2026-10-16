import { expect, test } from "@playwright/test";
import { mkdir, mkdtemp, realpath, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";
import config from "../vite.config";

test("store code updates rebuild Pinia while component updates keep the current instance", async ({ page }) => {
  // Vite ignores test-results, so live-edit fixtures must live outside that directory.
  const root = await realpath(await mkdtemp(path.join(tmpdir(), "enterprise-rag-store-reload-")));
  const webRoot = fileURLToPath(new URL("../", import.meta.url));
  await mkdir(path.join(root, "src/stores"), { recursive: true });
  await writeFile(path.join(root, "index.html"), '<div id="app"></div><script type="module" src="/src/main.ts"></script>');
  await writeFile(path.join(root, "src/main.ts"), `
    import { createApp } from 'vue';
    import { createPinia } from 'pinia';
    import App from './App.vue';
    sessionStorage.setItem('fixture-boots', String(Number(sessionStorage.getItem('fixture-boots') ?? 0) + 1));
    createApp(App).use(createPinia()).mount('#app');
  `);
  const component = `<script setup>
    import { useFixtureStore } from './stores/fixture';
    const store = useFixtureStore();
  </script><template><output>version {{ store.version }}</output><p>component 1</p></template>`;
  await writeFile(path.join(root, "src/App.vue"), component);
  const store = (version: number) => `import { defineStore } from 'pinia';
    import { ref } from 'vue';
    export const useFixtureStore = defineStore('fixture', () => ({ version: ref(${version}) }));`;
  await writeFile(path.join(root, "src/stores/fixture.ts"), store(1));
  const server = await createServer({ ...config, configFile: false, root,
    cacheDir: path.join(root, ".vite"),
    resolve: { alias: {
      vue: path.join(webRoot, "node_modules/vue/dist/vue.runtime.esm-bundler.js"),
      pinia: path.join(webRoot, "node_modules/pinia/dist/pinia.mjs"),
    } },
    server: { host: "127.0.0.1", port: 0, open: false, fs: { allow: [root, webRoot] } },
  });
  try {
    await server.listen();
    const address = server.httpServer!.address() as { port: number };
    await page.goto(`http://127.0.0.1:${address.port}/`);
    await expect(page.locator("output")).toHaveText("version 1");
    await writeFile(path.join(root, "src/stores/fixture.ts"), store(2));
    await expect(page.locator("output")).toHaveText("version 2");
    expect(await page.evaluate(() => sessionStorage.getItem("fixture-boots"))).toBe("2");
    await writeFile(path.join(root, "src/App.vue"), component.replace("component 1", "component 2"));
    await expect(page.getByText("component 2", { exact: true })).toBeVisible();
    expect(await page.evaluate(() => sessionStorage.getItem("fixture-boots"))).toBe("2");
  } finally {
    await server.close();
    await rm(root, { recursive: true, force: true });
  }
});
