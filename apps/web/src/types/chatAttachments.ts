export type {
  ChatAttachmentAssetV1,
  ChatAttachmentCatalogPageV1,
  ChatAttachmentCatalogCapabilityV1,
  ChatAttachmentCapabilityMode,
  ChatAttachmentCapabilityV1,
  ChatAttachmentJobStage,
  ChatAttachmentJobStatus,
  ChatAttachmentJobV1,
} from "@shared/chat-attachments";

export type ChatAttachmentStatus = "uploading" | "processing" | "ready" | "error";

export interface ChatAttachmentDraft {
  id: string;
  name: string;
  size: number;
  contentType: string;
  status: ChatAttachmentStatus;
  progress: number;
  sessionId?: string;
  jobId?: string;
  jobStage?: import("@shared/chat-attachments").ChatAttachmentJobStage;
  canRefreshJob?: boolean;
  attachmentRef?: string;
  error?: string;
}

export interface ChatAttachmentUploadResponse {
  attachment_ref: string;
  file_name: string;
  content_type: string;
  size_bytes: number;
  source_type: "image" | "document";
  status?: string;
  content_truncated: boolean;
}

export interface ChatAttachmentItem extends ChatAttachmentUploadResponse {
  created_at: string;
}

export interface DialogueSubmitPayload {
  message: string;
  attachmentRefs: string[];
}
