import type {
  ChatAttachmentCatalogCapabilityV1,
  ChatAttachmentCatalogPageV1,
} from "@/types/chatAttachments";
import { ChatAttachmentApiError } from "@/api/chatAttachments";

const base = "/api/chat/attachment-assets";
const version = "chat-attachment-catalog.v1";

async function request(path: string, signal: AbortSignal, method = "GET"): Promise<Response> {
  const response = await fetch(`${base}${path}`, { method, signal, credentials: "include" });
  if (!response.ok) {
    const message =
      response.status === 404
        ? "附件已移除或无法访问"
        : response.status === 401
          ? "登录已失效，请重新登录"
          : "附件服务暂时不可用，请重试";
    throw new ChatAttachmentApiError(message, response.status);
  }
  return response;
}

export async function getAttachmentCatalogCapability(signal: AbortSignal): Promise<boolean> {
  const payload = (await (
    await request("/capability", signal)
  ).json()) as ChatAttachmentCatalogCapabilityV1;
  if (payload.schema_version !== version || typeof payload.enabled !== "boolean") {
    throw new Error("附件服务返回了无效响应");
  }
  return payload.enabled;
}

export async function listAttachmentAssets(
  filters: Record<string, string>,
  signal: AbortSignal,
): Promise<ChatAttachmentCatalogPageV1> {
  const query = new URLSearchParams(Object.entries(filters).filter(([, value]) => value !== ""));
  const payload = (await (
    await request(`?${query}`, signal)
  ).json()) as ChatAttachmentCatalogPageV1;
  if (
    payload.schema_version !== version ||
    !Array.isArray(payload.items) ||
    !(payload.next_cursor === null || typeof payload.next_cursor === "string")
  ) {
    throw new Error("附件服务返回了无效响应");
  }
  return payload;
}

export async function fetchAttachmentAsset(
  ref: string,
  signal: AbortSignal,
  preview = false,
): Promise<Blob> {
  return (
    await request(
      `/${encodeURIComponent(ref)}/content?disposition=${preview ? "inline" : "download"}`,
      signal,
    )
  ).blob();
}

export async function deleteAttachmentAsset(ref: string, signal: AbortSignal): Promise<boolean> {
  const response = await request(`/${encodeURIComponent(ref)}`, signal, "DELETE");
  if (response.status === 204) return true;
  const payload = await response.json();
  if (
    response.status !== 202 ||
    payload.schema_version !== version ||
    payload.status !== "delete_pending"
  ) {
    throw new Error("附件服务返回了无效删除状态");
  }
  return false;
}
