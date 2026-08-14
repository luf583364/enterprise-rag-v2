import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  activateEntityRegistryRelease,
  createEntityDraft,
  getEntityRegistryOverview,
  publishEntityRegistry,
  updateEntityDraft,
} from "@/modules/console/api/entityRegistry";
import { ConsoleApiError } from "@/modules/console/api/types";
import { useAuthStore } from "@/stores/auth";

describe("entity registry console api", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    useAuthStore().setApiKey("console-secret");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("uses governed admin paths and preserves CAS payloads", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ ok: true })));
    vi.stubGlobal("fetch", fetchMock);

    await createEntityDraft({
      entity_id: "entity/a",
      canonical_name: "Product A",
      entity_type: "product",
      aliases: [{ value: "A" }],
      source_bindings: [],
      enabled: false,
    });
    await updateEntityDraft("entity/a", {
      revision: 2,
      canonical_name: "Product A",
      entity_type: "product",
      aliases: [{ value: "A" }],
      source_bindings: [],
      enabled: false,
    });
    await publishEntityRegistry({
      idempotency_key: "publish-key",
      expected_draft_revisions: { "entity/a": 2 },
      expected_active_release_id: "release-1",
    });
    await activateEntityRegistryRelease("release/0", {
      expected_active_release_id: "release-1",
      reason: "reviewed rollback",
    });

    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      "/api/admin/entity-registry/entities",
      expect.objectContaining({
        method: "POST",
        credentials: "include",
        headers: expect.objectContaining({ "X-API-Key": "console-secret" }),
      }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      "/api/admin/entity-registry/entities/entity%2Fa",
      expect.objectContaining({ method: "PATCH" }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      3,
      "/api/admin/entity-registry/publish",
      expect.objectContaining({
        body: JSON.stringify({
          idempotency_key: "publish-key",
          expected_draft_revisions: { "entity/a": 2 },
          expected_active_release_id: "release-1",
        }),
      }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      4,
      "/api/admin/entity-registry/releases/release%2F0/activate",
      expect.objectContaining({ method: "POST" }),
    );
  });

  it.each([
    [409, "entity_registry_conflict", "状态已变化"],
    [422, "entity_registry_publish_blocked", "未通过校验"],
    [503, "entity_registry_unavailable", "未启用或暂时不可用"],
  ] as const)("maps HTTP %i to a stable safe error", async (status, code, message) => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("internal storage detail", { status })),
    );

    const error = await getEntityRegistryOverview().catch((caught) => caught);

    expect(error).toBeInstanceOf(ConsoleApiError);
    expect(error).toMatchObject({ status, code });
    expect(error.message).toContain(message);
    expect(error.message).not.toContain("internal storage detail");
  });
});
