export type ChatAttachmentCapabilityMode = "sync_v1" | "async_job_v1" | "original_job_v1";

/** A message association only; content reads still require actor/session authorization. */
export interface ChatMessageAttachmentsBlockV1 {
  kind: "attachments";
  payload: { attachment_refs: string[] };
}

export interface ChatAttachmentCapabilityV1 {
  mode: ChatAttachmentCapabilityMode;
  /** Older servers omit this; clients must treat omission as false. */
  allow_csv?: boolean;
}

export type ChatAttachmentJobStatus = "queued" | "processing" | "ready" | "failed";
export type ChatAttachmentJobStage =
  | "queued"
  | "validating"
  | "parsing"
  | "persisting"
  | "ready"
  | "failed";

export interface ChatAttachmentJobV1 {
  schema_version: "chat-attachment-job.v1";
  job_id: string;
  session_id: string;
  status: ChatAttachmentJobStatus;
  stage: ChatAttachmentJobStage;
  progress: number;
  attachment_ref: string | null;
  error_code: string | null;
  created_at: string;
  updated_at: string;
  expires_at: string;
}
/** Personal catalog of attachments whose source conversations still exist. */
export interface ChatAttachmentAssetV1 {
  attachment_ref: string;
  file_name: string;
  content_type: string;
  source_type: "image" | "document";
  size_bytes: number;
  created_at: string;
  source_session_id: string;
  source_session_title: string;
  status: "ready" | "unavailable";
}

export interface ChatAttachmentCatalogPageV1 {
  schema_version: "chat-attachment-catalog.v1";
  items: ChatAttachmentAssetV1[];
  next_cursor: string | null;
}

export interface ChatAttachmentCatalogCapabilityV1 {
  schema_version: "chat-attachment-catalog.v1";
  enabled: boolean;
}
