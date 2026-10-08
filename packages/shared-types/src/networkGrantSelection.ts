import type { NetworkRecipientV1, SourceVersionRefV1 } from "./networkPolicy";

export interface EgressSourceChoiceV1 {
  source_kind: "document" | "attachment";
  source_id: string;
  display_name: string;
  scope_id: string;
  scope_display_name: string;
  status: "published" | "uploaded" | "ready";
}

export interface EgressSourceChoicePageV1 {
  schema_version: "network-grant-selection.v1";
  items: EgressSourceChoiceV1[];
  next_cursor: string | null;
}

export interface EgressSourceVersionV1 {
  schema_version: "network-grant-selection.v1";
  source: SourceVersionRefV1;
}

export interface EgressRecipientChoicesV1 {
  schema_version: "network-grant-selection.v1";
  model_access_release_id: string;
  items: NetworkRecipientV1[];
}
