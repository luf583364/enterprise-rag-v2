// P4-C KB-management wire types. Mirror app/schemas/admin.py (single source of
// truth: the backend DTO). Keep in sync if the contract changes (iron law #10).

export interface AdminKb {
  kb_id: string;
  name: string;
  file_count: number;
}

export interface AdminFile {
  file_id: string;
  kb_id: string;
  filename: string;
  content_type: string;
  status: string;
  enabled: boolean;
  error: string | null;
}

export interface AdminSummary {
  kb_count: number;
  file_count: number;
  collection_count: number;
}

export interface ActionResult {
  ok: boolean;
  detail: string;
  fields: Record<string, string>;
}
