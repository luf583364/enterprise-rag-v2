import { afterEach, describe, expect, it, vi } from "vitest";
import { dataPlatformApi, type DataQueryRule, type DataQueryRuleGrant } from "./dataPlatform";
import { IdentityApiError } from "./identity";

afterEach(() => { vi.unstubAllGlobals(); });
describe("controlled data client", () => {
  it("sends logistics selections to the logistics endpoint with the same session and cancellation", async () => {
    const fetcher = vi.fn(async () => new Response("{}", { status: 200 })); vi.stubGlobal("fetch", fetcher);
    const input = { schema_version: "logistics-data-query.v1" as const, rule_id: "delivery_quantity_total" as const,
      rule_version: "1" as const, definition_hash: "a".repeat(64), period_start: "2025-01-01", period_end_exclusive: "2026-01-01", granularity: "month" as const };
    const signal = new AbortController().signal;
    await dataPlatformApi.query(input, signal);
    expect(fetcher).toHaveBeenCalledWith("/api/data/logistics/query", expect.objectContaining({ credentials: "include", signal, body: JSON.stringify(input), method: "POST" }));
  });
  it("uses existing session cookies, strict structured query fields and caller cancellation", async () => {
    const fetcher = vi.fn(async () => new Response(JSON.stringify({ items: [] }), { status: 200 }));
    vi.stubGlobal("fetch", fetcher);
    const signal = new AbortController().signal;
    const input = { schema_version: "sales-data-query.v1" as const, rule_id: "sales_amount_total" as const,
      rule_version: "1" as const, definition_hash: "a".repeat(64), period_start: "2025-01-01", period_end_exclusive: "2026-01-01", granularity: "month" as const };
    await dataPlatformApi.query(input, signal);
    expect(fetcher).toHaveBeenCalledWith("/api/data/sales/query", expect.objectContaining({ credentials: "include", signal, body: JSON.stringify(input), method: "POST" }));
  });
  it("encodes rule and grant IDs, preserves state and grant revisions", async () => {
    const fetcher = vi.fn(async () => new Response("{}", { status: 200 })); vi.stubGlobal("fetch", fetcher);
    await dataPlatformApi.setEnabled({ rule_id: "sales/a", revision: 9, definition_hash: "frozen" } as DataQueryRule, false, "暂停验证");
    expect(fetcher).toHaveBeenLastCalledWith("/api/admin/data-query-rules/sales%2Fa", expect.objectContaining({ body: JSON.stringify({ enabled: false, expected_revision: 9, definition_hash: "frozen", reason: "暂停验证" }) }));
    await dataPlatformApi.revoke("sales/a", { grant_id: "grant/a", revision: 7 } as DataQueryRuleGrant);
    expect(fetcher).toHaveBeenLastCalledWith("/api/admin/data-query-rules/sales%2Fa/grants/grant%2Fa", expect.objectContaining({ body: JSON.stringify({ status: "REVOKED", expected_revision: 7 }) }));
  });
  it("preserves stable permission and conflict errors", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: { code: "RULE_CONFLICT", message: "请刷新规则" } }), { status: 409 })));
    await expect(dataPlatformApi.rules()).rejects.toMatchObject({ status: 409, code: "RULE_CONFLICT", message: "请刷新规则" } satisfies Partial<IdentityApiError>);
  });
});
