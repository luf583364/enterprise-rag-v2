import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  explainEffectiveAccess,
  getAccessReview,
  getAuthorizationCutoverReadiness,
} from "@/modules/console/api/authorizationOperations";
import { useAuthStore } from "@/stores/auth";

describe("authorization operations api", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    useAuthStore().setApiKey("console-secret");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("uses only readonly review/readiness endpoints and the dedicated explain endpoint", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ findings: [], summary: {
      BLOCKER: 0, HIGH: 0, WARNING: 0, INFO: 0,
    } })));
    vi.stubGlobal("fetch", fetchMock);

    await explainEffectiveAccess({
      user_id: "user/1",
      resource_type: "KNOWLEDGE_BASE",
      resource_id: "pdf",
      action: "QUERY",
    });
    await getAccessReview({ severity: "BLOCKER", user_id: "user 1" });
    await getAuthorizationCutoverReadiness();

    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      "/api/admin/authorization/explain",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          user_id: "user/1",
          resource_type: "KNOWLEDGE_BASE",
          resource_id: "pdf",
          action: "QUERY",
        }),
        credentials: "include",
      }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      "/api/admin/authorization/reviews?severity=BLOCKER&user_id=user+1",
      expect.objectContaining({ credentials: "include" }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      3,
      "/api/admin/authorization/cutover-readiness",
      expect.objectContaining({ credentials: "include" }),
    );
  });
});
