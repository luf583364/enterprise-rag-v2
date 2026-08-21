import { afterEach, describe, expect, it, vi } from "vitest";

import { routeWorkspaceTurn } from "./workspaceRouting";

describe("workspace routing api", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("sends the user preference to the backend-owned router", async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => {
      void _input;
      void _init;
      return new Response(
        JSON.stringify({
          trace_id: "route-1",
          decision: {
            route: "knowledge",
            decision_source: "manual",
            confidence: 1,
            reason_codes: ["USER_KNOWLEDGE_OVERRIDE"],
            fallback_used: false,
            rule_version: "workspace-intent-rules-v1",
            hybrid_plan: null,
          },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    });
    vi.stubGlobal("fetch", fetchMock);

    const result = await routeWorkspaceTurn({
      message: "2020年销售额",
      routing_preference: "knowledge",
    });

    expect(result.decision.route).toBe("knowledge");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(JSON.parse(String((fetchMock.mock.calls[0][1] as RequestInit).body))).toMatchObject({
      routing_preference: "knowledge",
    });
  });
});
