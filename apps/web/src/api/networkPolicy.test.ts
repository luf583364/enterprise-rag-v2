import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchNetworkAvailability, NetworkPolicyApiError } from "./networkPolicy";

afterEach(() => { vi.unstubAllGlobals(); });
describe("network availability compatibility", () => {
  it("preserves disabled method details so configuration management can show the menu", async () => {
    const body = { contract_version: "model-access.v1", availability_revision: "off",
      methods: ["intranet", "cloud", "web_search"].map(answer_method => ({
        answer_method, available: false, reason_code: "network_modes_unavailable",
      })),
    };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(body))));
    expect(await fetchNetworkAvailability()).toEqual(body);
  });
  it("queries availability for the current persisted session", async () => {
    const body = { contract_version: "model-access.v1", availability_revision: "bound-1",
      methods: ["intranet", "cloud", "web_search"].map(answer_method => ({
        answer_method, available: false, reason_code: "network_modes_unavailable",
      })),
    };
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(body)));
    vi.stubGlobal("fetch", fetchMock);

    await fetchNetworkAvailability("会话 / 1");

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/model-access/v1/availability?session_id=%E4%BC%9A%E8%AF%9D%20%2F%201",
      { credentials: "same-origin" },
    );
  });
  it("accepts only explicit feature-off responses as compatibility", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({
      detail: "feature disabled: FF_V2_MODEL_ACCESS_V1",
    }), { status: 503 })));
    expect(await fetchNetworkAvailability()).toBeNull();
  });
  it.each([403, 409, 503])("keeps HTTP %s service/permission failure closed", async (status) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({
      detail: { code: "network_policy_unavailable" },
    }), { status })));
    await expect(fetchNetworkAvailability()).rejects.toBeInstanceOf(NetworkPolicyApiError);
  });
});
