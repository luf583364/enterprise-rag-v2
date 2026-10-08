import type { NetworkAvailabilityV1 } from "@shared/networkPolicy";

export class NetworkPolicyApiError extends Error {
  constructor(readonly status: number, readonly code: string) {
    super(code);
  }
}

export async function fetchNetworkAvailability(sessionId?: string): Promise<NetworkAvailabilityV1 | null> {
  const query = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : "";
  const response = await fetch(`/api/model-access/v1/availability${query}`, { credentials: "same-origin" });
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body?.detail;
    // Only an explicit feature switch can select the existing compatibility path.
    if (response.status === 503 && [
      "feature disabled: FF_V2_MODEL_ACCESS_V1", "feature disabled: FF_V2_NETWORK_MODES_V1",
    ].includes(detail)) return null;
    throw new NetworkPolicyApiError(response.status, detail?.code ?? "network_policy_unavailable");
  }
  if (body?.contract_version !== "model-access.v1" || !body.availability_revision ||
      !Array.isArray(body.methods) || body.methods.length !== 3) {
    throw new NetworkPolicyApiError(503, "network_policy_unavailable");
  }
  return body as NetworkAvailabilityV1;
}

export function networkReason(code?: string | null): string {
  const reasons: Record<string, string> = {
    network_permission_denied: "当前账号未获准使用此方式",
    purpose_model_unavailable: "所需模型尚未配置或暂时不可用",
    web_search_unavailable: "联网搜索尚未开放",
    network_modes_unavailable: "回答方式暂未开放",
    network_availability_changed: "可用方式已更新，请重新选择",
    network_context_changed: "会话绑定已变化，请选择回答方式开启新会话",
    revision_conflict: "配置已更新，请刷新后重新选择",
    source_version_changed: "资料版本已变化，请重新选择资料",
    egress_source_denied: "资料尚未获准发送至该服务，请调整资料或回答方式",
    sensitive_input_detected: "输入中包含凭据，请移除后再发送",
  };
  return reasons[code ?? ""] ?? "服务暂不可用，请刷新后重试";
}
