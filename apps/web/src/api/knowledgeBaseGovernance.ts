import type {
  KnowledgeBaseAccessControl,
  KnowledgeBaseAccessGrant,
  KnowledgeBaseGovernance,
  KnowledgeBaseGrantStatus,
  CreateUserKnowledgeBaseGrantInput,
  ResourceAuthorizationDiagnostic,
  ResourceAuthorizationPreviewInput,
  UpsertKnowledgeBaseGrantMetadata,
  UpdateKnowledgeBaseGovernanceInput,
  UpdateKnowledgeBaseGrantInput,
} from "@/types/knowledgeBaseGovernance";

const PREFIX = "/api/admin/knowledge-bases";

async function request<T>(url: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(url, {
    ...init,
    credentials: "include",
    headers: {
      ...(init.body === undefined ? {} : { "Content-Type": "application/json" }),
      ...init.headers,
    },
  });
  if (!response.ok) {
    const fallback = `知识库访问控制操作失败（${response.status}）`;
    let message = fallback;
    try {
      const payload = (await response.json()) as { detail?: string | { message?: string } };
      if (typeof payload.detail === "string") message = payload.detail;
      else if (payload.detail?.message) message = payload.detail.message;
    } catch {
      // Keep the stable fallback when a proxy returns a non-JSON body.
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

function kbPath(kbId: string, suffix: string): string {
  return `${PREFIX}/${encodeURIComponent(kbId)}${suffix}`;
}

export const knowledgeBaseGovernanceApi = {
  getAccessControl: (kbId: string) =>
    request<KnowledgeBaseAccessControl>(kbPath(kbId, "/access-control")),

  updateGovernance: (kbId: string, payload: UpdateKnowledgeBaseGovernanceInput) =>
    request<KnowledgeBaseGovernance>(kbPath(kbId, "/governance"), {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  upsertDepartmentGrant: (
    kbId: string,
    departmentId: string,
    status: KnowledgeBaseGrantStatus,
    metadata: UpsertKnowledgeBaseGrantMetadata = {},
  ) =>
    request<KnowledgeBaseAccessGrant>(
      kbPath(kbId, `/query-grants/departments/${encodeURIComponent(departmentId)}`),
      { method: "PUT", body: JSON.stringify({ status, ...metadata }) },
    ),

  upsertOrganizationGrant: (kbId: string, status: KnowledgeBaseGrantStatus) =>
    request<KnowledgeBaseAccessGrant>(kbPath(kbId, "/query-grants/organization"), {
      method: "PUT",
      body: JSON.stringify({ status }),
    }),

  updateGrantStatus: (kbId: string, grantId: string, payload: UpdateKnowledgeBaseGrantInput) =>
    request<KnowledgeBaseAccessGrant>(
      kbPath(kbId, `/query-grants/${encodeURIComponent(grantId)}`),
      { method: "PATCH", body: JSON.stringify(payload) },
    ),
  upsertUserGrant: (kbId: string, userId: string, payload: CreateUserKnowledgeBaseGrantInput) =>
    request<KnowledgeBaseAccessGrant>(
      kbPath(kbId, `/query-grants/users/${encodeURIComponent(userId)}`),
      { method: "POST", body: JSON.stringify(payload) },
    ),
  getUserAuthorizationComparison: (userId: string) =>
    request<ResourceAuthorizationDiagnostic>(
      `/api/admin/resource-authorization/users/${encodeURIComponent(userId)}/comparison`,
    ),
  previewResourceAuthorization: (payload: ResourceAuthorizationPreviewInput) =>
    request<ResourceAuthorizationDiagnostic>("/api/admin/resource-authorization/preview", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
