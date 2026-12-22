import { describe, expect, it } from "vitest";
import { connectionDisplayName, modelDisplayName } from "./modelDisplayName";

describe("provider display names", () => {
  it("updates a dated provider name only for the matching live model", () => {
    const model = { model_id: "deepseek-flash", display_name: "DeepSeek V4.1 Flash · 1017" };
    const live = {
      provider_key: "deepseek", model_id: model.model_id, display_name: "DeepSeek-V4.1-Flash",
      model_version: "DeepSeek-V4.1-Flash-1214", version_source: "deepseek_official",
      source: "discovered", account_listed: true, needs_review: false,
    } as const;
    expect(modelDisplayName(model, "deepseek", live)).toBe("DeepSeek V4.1 Flash · 1214");
    expect(modelDisplayName(model, "deepseek", { ...live, model_version: "DeepSeek-V4.1-Flash-0225" })).toBe("DeepSeek V4.1 Flash · 0225");
    expect(modelDisplayName(model, "deepseek", { ...live, version_source: "reference" })).toBe(model.display_name);
    expect(modelDisplayName(model, "deepseek", { ...live, account_listed: false })).toBe(model.display_name);
    expect(modelDisplayName(model, "custom", live)).toBe(model.display_name);
    expect(modelDisplayName({ ...model, display_name: "财务部 · 1017" }, "deepseek", live)).toBe("财务部 · 1017");
    expect(modelDisplayName(live, "deepseek", live)).toBe(live.model_version);
  });
  it("uses explicit provider versions and name changes while preserving custom labels", () => {
    const entry = { model_id: "vendor-chat", display_name: "Vendor Chat", provider_key: "custom",
      source: "discovered", account_listed: true, needs_review: false, version_source: "account", model_version: "v2", previous_version: "v1" } as const;
    expect(modelDisplayName({ model_id: entry.model_id, display_name: "Vendor Chat · v1" }, "custom", entry)).toBe("Vendor Chat · v2");
    expect(modelDisplayName({ model_id: entry.model_id, display_name: "团队助手" }, "custom", entry)).toBe("团队助手");
    expect(modelDisplayName(entry, "custom", { ...entry, model_version: null, previous_display_name: "Vendor Chat", display_name: "New Chat" })).toBe("New Chat");
  });
  it("uses provider labels for damaged legacy names without changing stored metadata or aliases", () => {
    const providers = [{ provider_key: "so", display_name: "360 网页搜索" }];
    const connection = { provider_key: "so", display_name: "360 ??????" };
    expect(connectionDisplayName(connection, providers)).toBe("360 网页搜索");
    expect(connection.display_name).toBe("360 ??????");
    expect(connectionDisplayName({ ...connection, display_name: "市场部搜索" }, providers)).toBe("市场部搜索");
    expect(connectionDisplayName({ ...connection, display_name: "Search?" }, providers)).toBe("Search?");
    expect(connectionDisplayName({ ...connection, display_name: "�" }, providers)).toBe("360 网页搜索");
    expect(connectionDisplayName(connection, [])).toBe("so");
  });
  it.each([["glm-5.1", "GLM-5.1"], ["glm-5-turbo", "GLM-5-Turbo"], ["glm-4.7-flashx", "GLM-4.7-FlashX"], ["embedding-3", "Embedding-3"]])("displays %s using documented spelling without changing its ID", (id, label) => {
    const model = { model_id: id, display_name: id };
    expect(modelDisplayName(model, "glm")).toBe(label);
    expect(model.model_id).toBe(id);
  });
  it("preserves aliases, unknown models and other providers", () => {
    expect(modelDisplayName({ model_id: "glm-5.1", display_name: "团队模型" }, "glm")).toBe("团队模型");
    expect(modelDisplayName({ model_id: "unknown:Exact-ID" }, "glm")).toBe("unknown:Exact-ID");
    expect(modelDisplayName({ model_id: "glm-5.1" }, "custom")).toBe("glm-5.1");
  });
  it("uses returned DeepSeek names without inventing version suffixes or overriding aliases", () => {
    const flash = Object.freeze({ model_id: "deepseek-flash", display_name: "deepseek-flash" });
    expect(modelDisplayName(flash, "deepseek")).toBe("deepseek-flash");
    expect(modelDisplayName({ model_id: "deepseek-v4-pro" }, "deepseek")).toBe("deepseek-v4-pro");
    expect(modelDisplayName({ ...flash, display_name: "DeepSeek-V4.1-Flash-1103" }, "deepseek")).toBe("DeepSeek-V4.1-Flash-1103");
    expect(modelDisplayName(flash, "custom")).toBe("deepseek-flash");
    expect(modelDisplayName({ ...flash, display_name: "团队模型" }, "deepseek")).toBe("团队模型");
    expect(modelDisplayName({ ...flash, display_name: "Future provider version" }, "deepseek")).toBe("Future provider version");
    expect(modelDisplayName({ model_id: "deepseek-future" }, "deepseek")).toBe("deepseek-future");
  });
});
