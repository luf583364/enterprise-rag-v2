import { requestIdentityJson as request } from "@/api/identity";
import type {
  ProviderDescriptorV1, ModelAccessDraftV1, ModelAccessDraftWriteV1,
  ModelAccessStateV1, ModelAccessReleaseV1, CatalogSnapshotV1,
  ConnectionTestResultV1, DraftValidationResultV1,
  ConnectionOperationInputV1, DestinationSummaryV1, ModelPurposeId,
  EnvironmentModelConfigurationV1,
} from "@shared/modelAccess";

const base = "/api/model-access/v1";
const write = <T>(path: string, data: object, method = "POST") => request<T>(`${base}${path}`, {
  method, body: JSON.stringify({ schema_version: "model-access.v1", ...data }),
});

export type ModelDestination = DestinationSummaryV1;
export type ConnectionProbe = ConnectionOperationInputV1;
export interface ReleaseResult { release: ModelAccessReleaseV1; state: ModelAccessStateV1 }

export const modelAccessApi = {
  environment: () => request<EnvironmentModelConfigurationV1>(`${base}/environment`, { signal: AbortSignal.timeout(5000) }),
  providers: () => request<ProviderDescriptorV1[]>(`${base}/providers`),
  destinations: () => request<ModelDestination[]>(`${base}/destinations`),
  draft: () => request<ModelAccessDraftV1>(`${base}/draft`),
  state: () => request<ModelAccessStateV1>(`${base}/state`),
  save: (value: ModelAccessDraftWriteV1) => write<ModelAccessDraftV1>("/draft", value, "PUT"),
  catalog: (provider: string, connection?: string) => request<CatalogSnapshotV1>(`${base}/catalog?${new URLSearchParams({
    provider_key: provider, ...(connection ? { connection_id: connection } : {}),
  })}`),
  refreshCatalog: (value: ConnectionProbe) => write<CatalogSnapshotV1>("/catalog/refresh", value),
  test: (value: ConnectionProbe & { model_id?: string; purpose_id?: ModelPurposeId }) => write<ConnectionTestResultV1>("/connection-tests", value),
  validate: (revision: number) => write<DraftValidationResultV1>("/draft/validate", { expected_revision: revision }),
  publish: (draft: number, activation: number, reason: string) => write<ReleaseResult>("/releases", {
    expected_draft_revision: draft, expected_activation_revision: activation, change_reason: reason,
  }),
  releases: (cursor?: string) => request<{ items: ModelAccessReleaseV1[]; next_cursor: string | null }>(`${base}/releases${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`),
  release: (id: string) => request<ModelAccessReleaseV1>(`${base}/releases/${encodeURIComponent(id)}`),
  rollback: (target: string, activation: number, reason: string) => write<ReleaseResult>("/rollback", {
    target_release_id: target, expected_activation_revision: activation, change_reason: reason,
  }),
  connectionState: (id: string, action: "disable" | "restore", activation: number, reason: string) => write<ModelAccessStateV1>(`/connections/${encodeURIComponent(id)}/${action}`, {
    expected_activation_revision: activation, reason,
  }),
  uploadLogo: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<{ logo_asset_id: string }>(`${base}/logo-assets`, { method: "POST", body: form });
  },
  logoUrl: (id: string) => `${base}/logo-assets/${encodeURIComponent(id)}`,
  chatLogoUrl: (id: string) => `${base}/chat-logo-assets/${encodeURIComponent(id)}`,
};
