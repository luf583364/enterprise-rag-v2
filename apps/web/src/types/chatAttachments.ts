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
export type { ChatAttachmentOriginalV1, ChatAttachmentProcessV1 } from "@shared/chat-attachment-originals";

export interface ChatAttachmentDraft {
  id: string;
  name: string;
  size: number;
  contentType: string;
  previewUrl?: string;
  status: ChatAttachmentStatus;
  progress: number;
  sessionId?: string;
  jobId?: string;
  jobStage?: import("@shared/chat-attachments").ChatAttachmentJobStage;
  canRefreshJob?: boolean;
  originalRef?: string;
  networkBindingRevision?: number;
  canReprocess?: boolean;
  attachmentRef?: string;
  workbookSuggestions?: import("@/utils/workbookStructure").SheetSuggestion[];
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
  skillSelection?: import("@shared/chat").OfficeSkillSelectionV1;
  instructionSkillSelection?: import("@shared/chat").InstructionSkillSelectionV1;
  requestedAnalysisOutputRef?: import("@shared/chat").RequestedAnalysisOutputRefV2;
}
