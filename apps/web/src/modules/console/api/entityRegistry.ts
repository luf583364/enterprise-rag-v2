import type {
  ActivateEntityRegistryReleaseRequest,
  CreateEntityRequest,
  EntityDraft,
  EntityRegistryBindingOption,
  EntityRegistryBindingSource,
  EntityRegistryOverview,
  EntityRegistryRelease,
  EntityRegistryRuntimeState,
  EntityRegistryValidationResult,
  PublishEntityRegistryRequest,
  PublishEntityRegistryResponse,
  UpdateEntityRequest,
} from "@shared/entity-registry";

import { consoleFetchJson } from "@/modules/console/api/client";
import { ConsoleApiError } from "@/modules/console/api/types";

const ROOT = "/api/admin/entity-registry";

export async function getEntityRegistryOverview(): Promise<EntityRegistryOverview> {
  return request<EntityRegistryOverview>(ROOT);
}

export async function listEntityDrafts(): Promise<EntityDraft[]> {
  return request<EntityDraft[]>(`${ROOT}/entities`);
}

export async function listEntityRegistryBindingOptions(): Promise<EntityRegistryBindingOption[]> {
  return request<EntityRegistryBindingOption[]>(`${ROOT}/binding-options`);
}

export async function listEntityRegistryBindingSources(): Promise<EntityRegistryBindingSource[]> {
  return request<EntityRegistryBindingSource[]>(`${ROOT}/binding-sources`);
}

export async function createEntityDraft(payload: CreateEntityRequest): Promise<EntityDraft> {
  return request<EntityDraft>(`${ROOT}/entities`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateEntityDraft(
  entityId: string,
  payload: UpdateEntityRequest,
): Promise<EntityDraft> {
  return request<EntityDraft>(`${ROOT}/entities/${encodeURIComponent(entityId)}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function validateEntityRegistry(): Promise<EntityRegistryValidationResult> {
  return request<EntityRegistryValidationResult>(`${ROOT}/validate`, { method: "POST" });
}

export async function publishEntityRegistry(
  payload: PublishEntityRegistryRequest,
): Promise<PublishEntityRegistryResponse> {
  return request<PublishEntityRegistryResponse>(`${ROOT}/publish`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function listEntityRegistryReleases(): Promise<EntityRegistryRelease[]> {
  return request<EntityRegistryRelease[]>(`${ROOT}/releases`);
}

export async function activateEntityRegistryRelease(
  releaseId: string,
  payload: ActivateEntityRegistryReleaseRequest,
): Promise<EntityRegistryRuntimeState> {
  return request<EntityRegistryRuntimeState>(
    `${ROOT}/releases/${encodeURIComponent(releaseId)}/activate`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  try {
    return await consoleFetchJson<T>(path, init);
  } catch (error) {
    throw mapEntityRegistryError(error);
  }
}

function mapEntityRegistryError(error: unknown): unknown {
  if (!(error instanceof ConsoleApiError)) return error;
  if (error.kind === "permission-denied") return error;
  if (error.status === 404) {
    return new ConsoleApiError(
      "error",
      "实体草稿或发布版本不存在，请刷新后重试。",
      404,
      "entity_registry_not_found",
    );
  }
  if (error.status === 409) {
    return new ConsoleApiError(
      "error",
      "实体字典状态已变化，请刷新后重新提交。",
      409,
      "entity_registry_conflict",
    );
  }
  if (error.status === 422) {
    return new ConsoleApiError(
      "error",
      "当前草稿未通过校验，请先处理阻断项。",
      422,
      "entity_registry_publish_blocked",
    );
  }
  if (error.status === 503) {
    return new ConsoleApiError(
      "error",
      "实体字典服务未启用或暂时不可用。",
      503,
      "entity_registry_unavailable",
    );
  }
  return error;
}
