import { afterEach, describe, expect, it, vi } from "vitest";
import { modelAccessApi } from "./modelAccess";

afterEach(() => { vi.unstubAllGlobals(); });
describe("model access API", () => {
  it("uploads local logo bytes with browser-generated multipart boundary and session identity", async () => {
    const fetch = vi.fn(async () => new Response(JSON.stringify({ logo_asset_id: "logo-1" })));
    vi.stubGlobal("fetch", fetch);
    const file = new File([new Uint8Array([1, 2])], "logo.png", { type: "image/png" });
    await modelAccessApi.uploadLogo(file);
    const [path, request] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(path).toBe("/api/model-access/v1/logo-assets"); expect(request.credentials).toBe("include");
    expect(request.headers).toEqual({}); expect((request.body as FormData).get("file")).toBeInstanceOf(File);
  });
  it("sends CAS revisions and reason with explicit model-access version", async () => {
    const fetch = vi.fn(async () => new Response("{}")); vi.stubGlobal("fetch", fetch);
    await modelAccessApi.publish(2, 4, "新版本");
    expect(fetch).toHaveBeenCalledWith("/api/model-access/v1/releases", expect.objectContaining({
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ schema_version: "model-access.v1", expected_draft_revision: 2, expected_activation_revision: 4, change_reason: "新版本" }),
    }));
  });
  it("passes an edited connection with retained credential identity without reading a secret", async () => {
    const fetch = vi.fn(async () => new Response("{}")); vi.stubGlobal("fetch", fetch);
    await modelAccessApi.test({ connection_input: { display_name: "updated", provider_key: "custom", adapter_id: "openai_compatible", service_kind: "model", base_url: "https://example.test/v1", destination_id: "destination", destination_revision: 2 }, credential: { action: "retain" }, credential_connection_id: "connection" });
    const input = JSON.parse((fetch.mock.calls[0] as unknown as [string, RequestInit])[1].body as string);
    expect(input.credential_connection_id).toBe("connection"); expect(input.credential).toEqual({ action: "retain" });
    expect(input.connection_id).toBeUndefined();
  });
});
