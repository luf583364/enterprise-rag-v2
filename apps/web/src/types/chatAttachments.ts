export type ChatAttachmentStatus = "uploading" | "ready" | "error";

export interface ChatAttachmentDraft {
  id: string;
  name: string;
  size: number;
  contentType: string;
  status: ChatAttachmentStatus;
  progress: number;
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
