import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchNetworkAvailability, isAttachmentPurposePreauthorized, NetworkPolicyApiError } from "./networkPolicy";
import type { NetworkAvailabilityV1, SessionNetworkBindingV1 } from "@shared/networkPolicy";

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

  it.each([{}, { schema_version: "attachment-model-preauthorization.v1", policy_hash: "a".repeat(64),
    recipients: [{ destination_id: "cloud", destination_revision: 0, purposes: ["ocr"] }] },
  ])("rejects an invalid preauthorization projection instead of preparing an allow hint", async policy => {
    const body = { contract_version: "model-access.v1", availability_revision: "revision", methods: [{}, {}, {}],
      attachment_preauthorization: policy };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(body))));
    await expect(fetchNetworkAvailability()).rejects.toBeInstanceOf(NetworkPolicyApiError);
  });
});

describe("attachment preauthorization preparation", () => {
  function fixture() {
    const binding = { session_id: "owned", revision: 7, answer_method: "cloud" } as SessionNetworkBindingV1;
    const recipient = { destination_id: "cloud", destination_revision: 2,
      display_name: "Cloud", service_host: "cloud.example", purposes: ["attachment_analysis" as const] };
    const availability: NetworkAvailabilityV1 = {
      contract_version: "model-access.v1", availability_revision: "revision", network_binding_revision: 7,
      methods: [{ answer_method: "cloud", available: true, recipients: [recipient], model_summary: [] }],
      attachment_preauthorization: { schema_version: "attachment-model-preauthorization.v1",
        policy_hash: "a".repeat(64), recipients: [{ ...recipient }] },
    };
    return { binding, availability };
  }
  it("matches the exact bound recipient and purpose rather than a global allow flag", () => {
    const { availability, binding } = fixture();
    expect(isAttachmentPurposePreauthorized(availability, binding, "attachment_analysis")).toBe(true);
    expect(isAttachmentPurposePreauthorized(availability, binding, "ocr")).toBe(false);
    expect(isAttachmentPurposePreauthorized(availability, binding, "web_search")).toBe(false);
  });
  it.each(["binding", "destination", "revision", "unavailable", "missing", "intranet"])("keeps %s preparation closed", change => {
    const { availability, binding } = fixture();
    if (change === "binding") binding.revision++;
    if (change === "destination") availability.methods[0].recipients[0].destination_id = "other";
    if (change === "revision") availability.methods[0].recipients[0].destination_revision++;
    if (change === "unavailable") availability.methods[0].available = false;
    if (change === "missing") availability.attachment_preauthorization = null;
    if (change === "intranet") binding.answer_method = "intranet";
    expect(isAttachmentPurposePreauthorized(availability, binding, "attachment_analysis")).toBe(false);
  });
});
