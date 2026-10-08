import { afterEach, describe, expect, it, vi } from "vitest";
import { databaseAccessApi, type DatabaseGrant } from "./databaseAccess";

describe("database access API", () => {
  afterEach(() => { vi.unstubAllGlobals(); });
  it("uses exact escaped source identity and server revision for revocation", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({})));
    vi.stubGlobal("fetch", fetchMock);
    await databaseAccessApi.sources();
    await databaseAccessApi.grants("sales/db");
    const payload = { subject_type: "USER" as const, subject_id: "person-1", grant_reason: "采购查询", valid_until: "2026-10-10T15:59:00Z" };
    await databaseAccessApi.grant("sales/db", payload);
    await databaseAccessApi.revoke("sales/db", { grant_id: "grant/1", revision: 7 } as DatabaseGrant);
    const calls = fetchMock.mock.calls as unknown as Array<[string, RequestInit]>;
    expect(calls.map(([url]) => url)).toEqual([
      "/api/admin/database-sources", "/api/admin/database-sources/sales%2Fdb/grants",
      "/api/admin/database-sources/sales%2Fdb/grants", "/api/admin/database-sources/sales%2Fdb/grants/grant%2F1",
    ]);
    expect(JSON.parse(calls[2][1].body as string)).toEqual(payload);
    expect(JSON.parse(calls[3][1].body as string)).toEqual({ status: "REVOKED", expected_revision: 7 });
    expect(calls.every(([, init]) => init.credentials === "include")).toBe(true);
  });
  it("surfaces authorization conflicts without silently resubmitting", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ detail: "revision_conflict" }), { status: 409 }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(databaseAccessApi.revoke("sales_db", { grant_id: "g", revision: 1 } as DatabaseGrant)).rejects.toMatchObject({ status: 409 });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
