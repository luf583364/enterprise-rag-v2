import { describe, expect, it } from "vitest";
import { connectionDisplayName, modelDisplayName } from "./modelDisplayName";

describe("provider display names", () => {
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
});
