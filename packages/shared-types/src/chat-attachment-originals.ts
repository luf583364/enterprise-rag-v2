import type { SourceVersionRefV1 } from "./networkPolicy";

/** Stored original; processing starts only through the explicit jobs request. */
export interface ChatAttachmentOriginalV1 {
  schema_version: "chat-attachment-original.v1";
  attachment_ref: string;
  session_id: string;
  file_name: string;
  content_type: string;
  size_bytes: number;
  source_type: "image" | "document";
  status: "uploaded";
  content_truncated: false;
  created_at: string;
  source_version: SourceVersionRefV1;
}

export interface ChatAttachmentProcessV1 {
  schema_version: "chat-attachment-process.v1";
  session_id: string;
  client_correlation_id: string;
  expected_network_binding_revision: number;
}
