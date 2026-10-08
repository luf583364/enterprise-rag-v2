import { requestIdentityJson as request } from "@/api/identity";

export interface DatabaseSource {
  source_id: string;
  display_name: string;
  status: "draft" | "enabled" | "disabled";
  source_kind: "query_connection" | "analytics_source";
  capabilities: string[];
}

export interface DatabaseGrant {
  grant_id: string;
  resource_type: "DATABASE_SOURCE";
  resource_id: string;
  subject_type: "ORGANIZATION" | "DEPARTMENT" | "USER";
  subject_id: string;
  capability: "QUERY";
  status: "ACTIVE" | "INACTIVE" | "REVOKED";
  valid_from: string | null;
  valid_until: string | null;
  grant_reason: string | null;
  revision: number;
}

export interface DatabaseGrantInput {
  subject_type: "DEPARTMENT" | "USER";
  subject_id: string;
  grant_reason: string;
  valid_until: string | null;
}

const base = "/api/admin/database-sources";
const grantsPath = (source: string) => `${base}/${encodeURIComponent(source)}/grants`;
export const databaseAccessApi = {
  sources: () => request<DatabaseSource[]>(base),
  grants: (source: string) => request<DatabaseGrant[]>(grantsPath(source)),
  grant: (source: string, input: DatabaseGrantInput) => request<DatabaseGrant>(grantsPath(source), {
    method: "POST", body: JSON.stringify(input),
  }),
  revoke: (source: string, grant: DatabaseGrant) => request<DatabaseGrant>(
    `${grantsPath(source)}/${encodeURIComponent(grant.grant_id)}`,
    { method: "PATCH", body: JSON.stringify({ status: "REVOKED", expected_revision: grant.revision }) },
  ),
};
