import type {
  ChatAttachmentItem,
  ChatAttachmentUploadResponse,
} from "@/types/chatAttachments";

export interface ChatAttachmentUploadOptions {
  apiKey?: string;
  signal?: AbortSignal;
  onProgress?: (progress: number) => void;
}

export class ChatAttachmentApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ChatAttachmentApiError";
  }
}

/**
 * Upload a conversation-scoped attachment. XMLHttpRequest is intentional:
 * the Fetch API does not expose request-body upload progress in browsers.
 */
export function uploadChatAttachment(
  sessionId: string,
  file: File,
  options: ChatAttachmentUploadOptions = {},
): Promise<ChatAttachmentUploadResponse> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const body = new FormData();
    body.append("session_id", sessionId);
    body.append("file", file, file.name);

    xhr.open("POST", "/api/chat/attachments");
    xhr.setRequestHeader("Accept", "application/json");
    if (options.apiKey) {
      xhr.setRequestHeader("X-API-Key", options.apiKey);
    }

    xhr.upload.addEventListener("progress", (event) => {
      if (!event.lengthComputable) return;
      options.onProgress?.(Math.min(99, Math.round((event.loaded / event.total) * 100)));
    });
    xhr.addEventListener("load", () => {
      if (xhr.status < 200 || xhr.status >= 300) {
        reject(new ChatAttachmentApiError(readErrorMessage(xhr), xhr.status));
        return;
      }
      try {
        const payload = JSON.parse(xhr.responseText) as ChatAttachmentUploadResponse;
        if (!payload.attachment_ref) {
          reject(new ChatAttachmentApiError("附件服务未返回 attachment_ref", xhr.status));
          return;
        }
        options.onProgress?.(100);
        resolve(payload);
      } catch {
        reject(new ChatAttachmentApiError("附件服务返回了无效响应", xhr.status));
      }
    });
    xhr.addEventListener("error", () => {
      reject(new ChatAttachmentApiError("附件上传失败，请检查网络后重试", xhr.status));
    });
    xhr.addEventListener("abort", () => {
      reject(new DOMException("附件上传已取消", "AbortError"));
    });

    if (options.signal) {
      if (options.signal.aborted) {
        xhr.abort();
        return;
      }
      options.signal.addEventListener("abort", () => xhr.abort(), { once: true });
    }
    xhr.send(body);
  });
}

export async function listChatAttachments(
  sessionId: string,
  apiKey?: string,
): Promise<ChatAttachmentItem[]> {
  const response = await fetch(
    `/api/chat/attachments?session_id=${encodeURIComponent(sessionId)}`,
    {
      headers: requestHeaders(apiKey),
      credentials: "include",
    },
  );
  if (!response.ok) {
    throw new ChatAttachmentApiError(await readFetchError(response), response.status);
  }
  return (await response.json()) as ChatAttachmentItem[];
}

export async function fetchChatAttachment(
  sessionId: string,
  attachmentRef: string,
  apiKey?: string,
): Promise<Blob> {
  const response = await fetch(
    `/api/chat/attachments/${encodeURIComponent(attachmentRef)}/content?session_id=${encodeURIComponent(sessionId)}`,
    {
      headers: requestHeaders(apiKey),
      credentials: "include",
    },
  );
  if (!response.ok) {
    throw new ChatAttachmentApiError(await readFetchError(response), response.status);
  }
  return response.blob();
}

export async function deleteChatAttachment(
  sessionId: string,
  attachmentRef: string,
  apiKey?: string,
): Promise<void> {
  const response = await fetch(
    `/api/chat/attachments/${encodeURIComponent(attachmentRef)}?session_id=${encodeURIComponent(sessionId)}`,
    {
      method: "DELETE",
      headers: requestHeaders(apiKey),
      credentials: "include",
    },
  );
  if (!response.ok) {
    throw new ChatAttachmentApiError(await readFetchError(response), response.status);
  }
}

function requestHeaders(apiKey?: string): HeadersInit {
  return {
    Accept: "application/json",
    ...(apiKey ? { "X-API-Key": apiKey } : {}),
  };
}

async function readFetchError(response: Response): Promise<string> {
  const text = await response.text();
  if (!text) return `附件操作失败（${response.status}）`;
  try {
    const payload = JSON.parse(text) as {
      detail?: string | { message?: string };
      message?: string;
    };
    if (typeof payload.detail === "string") return payload.detail;
    if (payload.detail && typeof payload.detail.message === "string") {
      return payload.detail.message;
    }
    if (typeof payload.message === "string") return payload.message;
  } catch {
    return text;
  }
  return `附件操作失败（${response.status}）`;
}

function readErrorMessage(xhr: XMLHttpRequest): string {
  try {
    const payload = JSON.parse(xhr.responseText) as {
      detail?: string | { message?: string };
      message?: string;
    };
    if (typeof payload.detail === "string") return payload.detail;
    if (payload.detail && typeof payload.detail.message === "string") {
      return payload.detail.message;
    }
    if (typeof payload.message === "string") return payload.message;
  } catch {
    // Fall through to the status-based message.
  }
  if (xhr.status === 413) return "文件超过上传大小限制";
  if (xhr.status === 415) return "暂不支持这种文件格式";
  return `附件上传失败（${xhr.status || "网络错误"}）`;
}
