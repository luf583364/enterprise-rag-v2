import { describe, expect, it } from "vitest";
import { createSSRApp } from "vue";
import { renderToString } from "vue/server-renderer";
import ProviderIcon from "./ProviderIcon.vue";

describe("provider identity", () => {
  it.each(["glm", "openai", "ollama", "deepseek", "qwen", "doubao", "moonshot", "minimax", "siliconflow", "gemini", "openrouter", "jina"])("renders a bundled icon for the explicit %s provider", async providerKey => {
    const extension = ["glm", "qwen", "doubao", "jina"].includes(providerKey) ? "png" : "svg";
    expect(await renderToString(createSSRApp(ProviderIcon, { providerKey }))).toContain(`${providerKey}.${extension}`);
  });
  it("prefers uploaded assets and uses separate authorized chat reads", async () => {
    const props = { providerKey: "glm", logoAssetId: "a".repeat(32) };
    expect(await renderToString(createSSRApp(ProviderIcon, props))).toContain(`/chat-logo-assets/${props.logoAssetId}`);
    expect(await renderToString(createSSRApp(ProviderIcon, { ...props, administration: true }))).toContain(`/logo-assets/${props.logoAssetId}`);
  });
  it("uses explicit provider keys and never guesses a brand from model names", async () => {
    const known = await renderToString(createSSRApp(ProviderIcon, { providerKey: "openai" }));
    expect(known).toContain("openai.svg");
    const custom = await renderToString(createSSRApp(ProviderIcon, { providerKey: "custom-gpt-4", logoAssetId: "https://invalid/logo.svg" }));
    expect(custom).not.toContain("<img");
    expect(custom).toContain("<svg");
  });
  it("retains a legible built-in mark when an uploaded asset ID is invalid", async () => {
    const html = await renderToString(createSSRApp(ProviderIcon, { providerKey: "openai", logoAssetId: "invalid" }));
    expect(html).toContain("openai.svg");
    expect(html).toContain("dark");
    expect(html).not.toContain("logo-assets");
  });
});
