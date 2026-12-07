import type {
  ChatAttachmentCapabilityV1,
  ChatAttachmentItem,
  ChatAttachmentJobV1,
  ChatAttachmentOriginalV1,
  ChatAttachmentProcessV1,
  ChatAttachmentUploadResponse,
} from "@/types/chatAttachments";
import { networkReason } from "./networkPolicy";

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

export async function getChatAttachmentCapability(
  sessionId: string,
  options: ChatAttachmentUploadOptions = {},
): Promise<ChatAttachmentCapabilityV1> {
  const response = await fetch(
    `/api/chat/attachments/capability?session_id=${encodeURIComponent(sessionId)}`,
    {
      headers: requestHeaders(options.apiKey),
      credentials: "include",
      signal: options.signal,
    },
  );
  if (!response.ok) {
    throw new ChatAttachmentApiError(await readFetchError(response), response.status);
  }
  return (await response.json()) as ChatAttachmentCapabilityV1;
}

export function createChatAttachmentJob(
  sessionId: string,
  file: File,
  clientCorrelationId: string,
  options: ChatAttachmentUploadOptions = {},
): Promise<ChatAttachmentJobV1> {
  return uploadMultipart<ChatAttachmentJobV1>("/api/chat/attachments/jobs", sessionId, file, options,
    (payload) => payload.schema_version === "chat-attachment-job.v1" && Boolean(payload.job_id) && payload.session_id === sessionId,
    clientCorrelationId);
}

export function uploadChatAttachmentOriginal(
  sessionId: string,
  file: File,
  options: ChatAttachmentUploadOptions = {},
): Promise<ChatAttachmentOriginalV1> {
  return uploadMultipart<ChatAttachmentOriginalV1>("/api/chat/attachments/originals", sessionId, file, options,
    (payload) => payload.schema_version === "chat-attachment-original.v1"
      && payload.status === "uploaded" && payload.session_id === sessionId && Boolean(payload.attachment_ref));
}

export async function processChatAttachmentOriginal(
  originalRef: string,
  request: ChatAttachmentProcessV1,
  options: ChatAttachmentUploadOptions = {},
): Promise<ChatAttachmentJobV1> {
  const response = await fetch(`/api/chat/attachments/originals/${encodeURIComponent(originalRef)}/jobs`, {
    method: "POST",
    headers: { ...requestHeaders(options.apiKey), "Content-Type": "application/json" },
    credentials: "include",
    signal: options.signal,
    body: JSON.stringify(request),
  });
  if (!response.ok) throw new ChatAttachmentApiError(await readFetchError(response), response.status);
  const payload = await response.json() as ChatAttachmentJobV1;
  if (payload.schema_version !== "chat-attachment-job.v1" || !payload.job_id || payload.session_id !== request.session_id) {
    throw new ChatAttachmentApiError("附件服务返回了无效响应", response.status);
  }
  return payload;
}

function uploadMultipart<T>(
  url: string,
  sessionId: string,
  file: File,
  options: ChatAttachmentUploadOptions,
  valid: (payload: T) => boolean,
  clientCorrelationId?: string,
): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const body = new FormData();
    body.append("session_id", sessionId);
    if (clientCorrelationId) body.append("client_correlation_id", clientCorrelationId);
    body.append("file", file, file.name);
    xhr.open("POST", url);
    xhr.withCredentials = true;
    xhr.setRequestHeader("Accept", "application/json");
    if (options.apiKey) xhr.setRequestHeader("X-API-Key", options.apiKey);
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
        const payload = JSON.parse(xhr.responseText) as T;
        if (!valid(payload)) {
          throw new Error("invalid attachment job response");
        }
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
        reject(new DOMException("附件上传已取消", "AbortError"));
        return;
      }
      options.signal.addEventListener("abort", () => xhr.abort(), { once: true });
    }
    xhr.send(body);
  });
}

export async function getChatAttachmentJob(
  sessionId: string,
  jobId: string,
  options: ChatAttachmentUploadOptions = {},
): Promise<ChatAttachmentJobV1> {
  const response = await fetch(
    `/api/chat/attachments/jobs/${encodeURIComponent(jobId)}?session_id=${encodeURIComponent(sessionId)}`,
    {
      headers: requestHeaders(options.apiKey),
      credentials: "include",
      signal: options.signal,
    },
  );
  if (!response.ok) {
    throw new ChatAttachmentApiError(await readFetchError(response), response.status);
  }
  return (await response.json()) as ChatAttachmentJobV1;
}

export async function cancelChatAttachmentJob(
  sessionId: string,
  jobId: string,
  apiKey?: string,
): Promise<ChatAttachmentJobV1> {
  const response = await fetch(
    `/api/chat/attachments/jobs/${encodeURIComponent(jobId)}?session_id=${encodeURIComponent(sessionId)}`,
    {
      method: "DELETE",
      headers: requestHeaders(apiKey),
      credentials: "include",
    },
  );
  if (!response.ok) {
    throw new ChatAttachmentApiError(await readFetchError(response), response.status);
  }
  return (await response.json()) as ChatAttachmentJobV1;
}

/**
 * Upload a conversation-scoped attachment. XMLHttpRequest is intentional:
 * the Fetch API does not expose request-body upload progress in browsers.
 */
export function uploadChatAttachment(
  // 指定附件归属的服务端会话；后端会据此校验当前账号是否拥有该会话。
  sessionId: string,
  // 浏览器选中的原始文件对象，包含文件内容、名称、大小和类型等信息。
  file: File,
  // 可选控制参数：认证密钥、上传进度回调和取消信号；未传入时使用空对象。
  options: ChatAttachmentUploadOptions = {},
  // 函数立即返回 Promise；上传成功时得到服务端生成的附件信息，失败时进入 reject。
): Promise<ChatAttachmentUploadResponse> {
  // 手动创建 Promise，将 XMLHttpRequest 的事件形式转换为 await 可等待的结果。
  return new Promise((resolve, reject) => {
    // 创建 XMLHttpRequest；这里不用 fetch，是因为浏览器的 fetch 无法提供请求体上传进度。
    const xhr = new XMLHttpRequest();
    // 创建 multipart/form-data 请求体，用于同时传递文本字段和二进制文件。
    const body = new FormData();
    // 写入会话 ID，服务端据此绑定附件的账号与会话归属。
    body.append("session_id", sessionId);
    // 写入文件内容，并显式带上原始文件名。
    body.append("file", file, file.name);

    // 配置请求方法和后端附件上传地址，但此时尚未真正发出请求。
    xhr.open("POST", "/api/chat/attachments");
    // 声明期望服务端返回 JSON，便于后续解析附件引用等信息。
    xhr.setRequestHeader("Accept", "application/json");
    // 只有调用方提供 API Key 时才附带认证请求头。
    if (options.apiKey) {
      // 将 API Key 写入后端约定的认证头。
      xhr.setRequestHeader("X-API-Key", options.apiKey);
    }

    // 监听浏览器上传请求体时产生的进度事件。
    xhr.upload.addEventListener("progress", (event) => {
      // 无法确定总大小时不能计算百分比，保留当前界面状态即可。
      if (!event.lengthComputable) return;
      // 将已上传字节数换算为整数百分比，最高暂报 99%，100% 只在服务端成功响应后显示。
      options.onProgress?.(Math.min(99, Math.round((event.loaded / event.total) * 100)));
    });
    // 请求完成并收到服务端响应时执行；完成不代表 HTTP 请求一定成功。
    xhr.addEventListener("load", () => {
      // 非 2xx 状态码视为上传失败，保留服务端返回的安全错误信息和状态码。
      if (xhr.status < 200 || xhr.status >= 300) {
        // 让调用方的 await 抛出统一的附件 API 错误。
        reject(new ChatAttachmentApiError(readErrorMessage(xhr), xhr.status));
        // 失败后不再继续解析响应。
        return;
      }
      // 成功响应仍可能是无效 JSON，因此继续在 try/catch 中解析。
      try {
        // 将服务端响应文本转换为约定的附件上传结果类型。
        const payload = JSON.parse(xhr.responseText) as ChatAttachmentUploadResponse;
        // attachment_ref 是后续提问、下载和删除附件所需的服务端引用，缺失时不能视为成功。
        if (!payload.attachment_ref) {
          // 返回可识别的协议错误，而不是让无效结果进入页面状态。
          reject(new ChatAttachmentApiError("附件服务未返回 attachment_ref", xhr.status));
          // 缺少必要引用时结束本次成功处理。
          return;
        }
        // 服务端已确认保存附件，此时才将进度明确更新为 100%。
        options.onProgress?.(100);
        // 兑现 Promise，使调用方拿到可用的附件引用和元数据。
        resolve(payload);
      // JSON 解析失败或响应结构异常时，转换为统一的可展示错误。
      } catch {
        // 拒绝 Promise，避免页面把未知响应误认为上传成功。
        reject(new ChatAttachmentApiError("附件服务返回了无效响应", xhr.status));
      }
    });
    // 网络断开、跨域失败等未获得正常 HTTP 响应的情况会触发 error。
    xhr.addEventListener("error", () => {
      // 将底层网络异常转换为用户可理解的上传错误。
      reject(new ChatAttachmentApiError("附件上传失败，请检查网络后重试", xhr.status));
    });
    // 调用 xhr.abort() 后触发 abort，调用方可据此区分取消和普通失败。
    xhr.addEventListener("abort", () => {
      // 使用标准 AbortError，方便上层逻辑静默处理用户主动取消。
      reject(new DOMException("附件上传已取消", "AbortError"));
    });

    // 调用方传入 AbortSignal 时，将其取消动作连接到当前 XMLHttpRequest。
    if (options.signal) {
      // 信号在开始上传前已取消时，立即中止请求，不再发送文件。
      if (options.signal.aborted) {
        // 尚未 send 时浏览器不保证触发 abort 事件，直接结束 Promise。
        reject(new DOMException("附件上传已取消", "AbortError"));
        // 已取消的请求不应继续执行 send。
        return;
      }
      // 之后只要上层调用 abort()，就中止本次上传；once 防止重复监听。
      options.signal.addEventListener("abort", () => xhr.abort(), { once: true });
    }
    // 真正将 multipart 请求体发送到服务端；后续结果由上面的事件监听器处理。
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
  signal?: AbortSignal,
): Promise<Blob> {
  const response = await fetch(
    `/api/chat/attachments/${encodeURIComponent(attachmentRef)}/content?session_id=${encodeURIComponent(sessionId)}`,
    {
      headers: requestHeaders(apiKey),
      credentials: "include",
      signal,
    },
  );
  if (!response.ok) {
    throw new ChatAttachmentApiError(await readFetchError(response), response.status);
  }
  return response.blob();
}

export async function fetchChatAttachmentPreview(
  sessionId: string, attachmentRef: string, apiKey?: string, signal?: AbortSignal,
): Promise<string> {
  const response = await fetch(
    `/api/chat/attachments/${encodeURIComponent(attachmentRef)}/preview?session_id=${encodeURIComponent(sessionId)}`,
    { headers: requestHeaders(apiKey), credentials: "include", signal },
  );
  if (!response.ok) throw new ChatAttachmentApiError(await readFetchError(response), response.status);
  const text: unknown = await response.json();
  if (typeof text !== "string") throw new Error("文档预览不可用");
  return text;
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
      detail?: string | { message?: string; code?: string };
      message?: string;
    };
    if (typeof payload.detail === "string") return payload.detail;
    if (payload.detail && typeof payload.detail.message === "string") {
      return payload.detail.message;
    }
    if (payload.detail && typeof payload.detail.code === "string") return attachmentErrorCode(payload.detail.code);
    if (typeof payload.message === "string") return payload.message;
  } catch {
    return text;
  }
  return `附件操作失败（${response.status}）`;
}

function readErrorMessage(xhr: XMLHttpRequest): string {
  try {
    const payload = JSON.parse(xhr.responseText) as {
      detail?: string | { message?: string; code?: string };
      message?: string;
    };
    if (typeof payload.detail === "string") return payload.detail;
    if (payload.detail && typeof payload.detail.message === "string") {
      return payload.detail.message;
    }
    if (payload.detail && typeof payload.detail.code === "string") return attachmentErrorCode(payload.detail.code);
    if (typeof payload.message === "string") return payload.message;
  } catch {
    // Fall through to the status-based message.
  }
  if (xhr.status === 413) return "文件超过上传大小限制";
  if (xhr.status === 415) return "暂不支持这种文件格式";
  return `附件上传失败（${xhr.status || "网络错误"}）`;
}

function attachmentErrorCode(code: string): string {
  const messages: Record<string, string> = {
    egress_source_denied: "等待管理员授权",
    ATTACHMENT_MODEL_ACCESS_DENIED: "等待管理员授权",
    ATTACHMENT_MODEL_UNAVAILABLE: "未配置可用的图片解析模型",
    ATTACHMENT_SOURCE_AUTHORIZATION_REQUIRED: "文件尚未获得外发解析授权",
    ATTACHMENT_ACCOUNT_PERMISSION_DENIED: "当前账号无附件解析权限",
    ATTACHMENT_NOT_FOUND: "原件不存在或已不可访问",
    ATTACHMENT_JOB_CONFLICT: "处理请求冲突，请刷新状态后重试",
    ATTACHMENT_REQUEST_INVALID: "附件请求无效，请检查文件和当前会话",
    ATTACHMENT_SERVICE_UNAVAILABLE: "附件处理服务暂不可用",
    ATTACHMENT_TYPE_UNSUPPORTED: "暂不支持这种文件格式",
    ATTACHMENT_SIGNATURE_INVALID: "文件内容与扩展名不一致，请另存为对应格式后重新上传。RTF 富文本请另存为 UTF-8 文本或 DOCX。",
    ATTACHMENT_TOO_LARGE: "文件超过上传大小限制",
  };
  return messages[code] ?? networkReason(code);
}
