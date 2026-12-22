import type { EgressPurpose, NetworkAvailabilityV1, SessionNetworkBindingV1 } from "@shared/networkPolicy";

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
  return parseNetworkAvailability(body);
}

export function parseNetworkAvailability(body: NetworkAvailabilityV1): NetworkAvailabilityV1 {
  if (body?.contract_version !== "model-access.v1" || typeof body.availability_revision !== "string" ||
      !body.availability_revision || !Array.isArray(body.methods) || body.methods.length !== 3 ||
      !["intranet", "cloud", "web_search"].every(name => body.methods.some(item =>
        item?.answer_method === name && typeof item.available === "boolean" &&
        (!item.available || (Array.isArray(item.recipients) && Array.isArray(item.model_summary)))
      ))) {
    throw new NetworkPolicyApiError(503, "network_policy_unavailable");
  }
  const policy = body.attachment_preauthorization;
  if (policy != null && (policy.schema_version !== "attachment-model-preauthorization.v1" ||
      typeof policy.policy_hash !== "string" || !/^[a-f0-9]{64}$/.test(policy.policy_hash) ||
      !Array.isArray(policy.recipients) || policy.recipients.length > 100 ||
      policy.recipients.some(recipient => !recipient ||
        typeof recipient.destination_id !== "string" || !recipient.destination_id ||
        !Number.isSafeInteger(recipient.destination_revision) || Number(recipient.destination_revision) < 1 ||
        !Array.isArray(recipient.purposes) || !recipient.purposes.length ||
        recipient.purposes.some(purpose => typeof purpose !== "string" || !purpose)))) {
    throw new NetworkPolicyApiError(503, "network_policy_unavailable");
  }
  return body;
}

export function isAttachmentPurposePreauthorized(
  availability: NetworkAvailabilityV1 | null,
  binding: SessionNetworkBindingV1 | null,
  purpose: EgressPurpose,
): boolean {
  const policy = availability?.attachment_preauthorization;
  if (!policy || !binding || binding.answer_method !== "cloud" ||
      availability?.network_binding_revision !== binding.revision) return false;
  const method = availability.methods.find(item => item.answer_method === binding.answer_method);
  if (!method?.available) return false;
  const recipients = method.recipients.filter(item => item.purposes.includes(purpose));
  if (recipients.length !== 1) return false;
  return policy.recipients.some(item => item.destination_id === recipients[0].destination_id &&
    item.destination_revision === recipients[0].destination_revision &&
    item.purposes.some(allowed => allowed === purpose));
}

export function networkReason(code?: string | null): string {
  const reasons: Record<string, string> = {
    network_permission_denied: "当前账号未获准使用此方式",
    purpose_model_unavailable: "所需模型尚未配置或暂时不可用",
    model_reasoning_unsupported: "当前模型不支持所选推理等级，请重新选择",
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
