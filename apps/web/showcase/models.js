import { at } from "./knowledge.js";

const prefix = "/api/model-access/v1/";
const releaseId = "showcase-models-v2";
const catalog = [
  { id: "demo-quick", name: "示例 Flash", model: "showcase-flash", kind: "chat", reasoning: ["none", "low"], purpose: "answer" },
  { id: "demo-plan", name: "示例 Planner", model: "showcase-planner", kind: "chat", reasoning: ["low", "high"], purpose: "analysis_planning" },
  { id: "demo-embed", name: "示例 Embedding", model: "showcase-embedding", kind: "embedding", purpose: "embedding" },
];
const provider = {
  provider_key: "custom", display_name: "本地合成服务", adapter_ids: ["openai_compatible"], catalog_discovery: "unsupported",
};
const connection = {
  connection_id: "demo-connection", revision: 1, updated_at: at, state: "ready",
  display_name: provider.display_name, provider_key: provider.provider_key, adapter_id: "openai_compatible",
  service_kind: "model", base_url: "http://127.0.0.1:11434/v1", destination_id: "demo-destination",
  destination_revision: 1, credential_configured: false, credential_source: "none",
};
const models = catalog.map((item) => ({
  model_entry_id: item.id, display_name: item.name, model_id: item.model, model_kind: item.kind,
  revision: 1, connection_id: connection.connection_id, catalog_presence: "manual", validation_state: "ready",
  metadata_provenance: { source: "admin_confirmed", confirmed_at: at },
  capabilities: item.kind === "chat"
    ? { streaming: true, structured_output: true, context_tokens: 32000, max_output_tokens: 4096 }
    : { embedding_dimensions: 768, embedding_space_id: "demo-v1" },
}));
const bindings = [
  ["answer", 30, 4096], ["analysis_planning", 60, 4096], ["embedding", 20, null],
].map(([purpose_id, timeout_seconds, max_output_tokens]) => ({
  purpose_id, timeout_seconds, max_output_tokens, network_mode: "intranet",
  model_entry_id: catalog.find((item) => item.purpose === purpose_id).id,
  model_revision: 1, required_capabilities: [],
}));
const configuration = { connections: [connection], models, purpose_bindings: bindings };
const release = {
  ...configuration, release_id: releaseId, created_at: at, created_by: "visitor",
  source_draft_revision: 1, change_reason: "合成演示配置",
};
export const answerOptions = catalog.filter((item) => item.kind === "chat").map((item, index) => ({
  model_entry_id: item.id, display_name: item.name, model_id: item.model, is_default: index === 0,
  provider_key: provider.provider_key, provider_display_name: provider.display_name, reasoning_levels: item.reasoning,
}));
export const availability = {
  contract_version: "model-access.v1", availability_revision: releaseId, default_answer_method: "intranet",
  methods: ["intranet", "cloud", "web_search"].map((answer_method) => ({
    answer_method, available: answer_method === "intranet",
    reason_code: answer_method === "intranet" ? null : "purpose_model_unavailable",
    recipients: [],
    model_summary: answer_method === "intranet" ? catalog.map((item) => ({
      purpose_id: item.purpose, display_name: item.name, model_id: item.model, model_kind: item.kind,
    })) : [],
    answer_model_options: answer_method === "intranet" ? answerOptions : [],
  })),
};
export const modelReads = {
  [prefix + "availability"]: availability,
  [prefix + "draft"]: { ...configuration, draft_id: "demo-model-draft", revision: 1,
    base_release_id: releaseId, validation_state: "ready", updated_at: at },
  [prefix + "state"]: { active_release_id: releaseId, activation_revision: 1,
    disabled_connection_ids: [], last_activation_at: at },
  [prefix + "releases"]: { items: [release], next_cursor: null },
  [prefix + "releases/" + releaseId]: release,
  [prefix + "destinations"]: [{ destination_id: connection.destination_id, destination_revision: 1,
    display_name: provider.display_name, network_mode: "intranet", base_url: connection.base_url }],
};
const draftPath = prefix + "draft";
const draftStorageKey = "showcase.model-draft.v2";
try {
  const stored = JSON.parse(sessionStorage.getItem(draftStorageKey));
  if (stored && Number.isInteger(stored.revision) && Array.isArray(stored.purpose_bindings)) {
    modelReads[draftPath] = { ...modelReads[draftPath], ...stored };
  }
} catch {
  // Storage restrictions do not prevent using the bundled configuration.
}

export function saveModelAssignments(input) {
  const draft = modelReads[draftPath];
  const [written] = input.connections ?? [];
  if (input.expected_revision !== draft.revision) {
    return Response.json({ detail: { code: "DEMO_REVISION_CONFLICT", message: "请刷新演示模型配置。" } }, { status: 409 });
  }
  const assignments = input.purpose_bindings ?? [];
  const valid = input.connections?.length === 1 && written?.connection_id === connection.connection_id &&
    written.credential?.action === "retain" && written.input?.base_url === connection.base_url &&
    !input.search_service && assignments.every((item) => {
      const selected = models.find((model) => model.model_entry_id === item.model_entry_id);
      return selected && item.network_mode === "intranet" &&
        selected.model_kind === (item.purpose_id === "embedding" ? "embedding" : "chat");
    });
  if (!valid) {
    return Response.json({ detail: { code: "DEMO_READ_ONLY", message: "演示仅可保存内网用途分配的临时草稿。" } }, { status: 403 });
  }
  const changes = { revision: draft.revision + 1, validation_state: "draft",
    purpose_bindings: assignments.map(({ purpose_id, network_mode, model_entry_id, timeout_seconds, max_output_tokens }) => ({
      purpose_id, network_mode, model_entry_id, timeout_seconds, max_output_tokens,
      model_revision: 1, required_capabilities: [],
    })) };
  try {
    sessionStorage.setItem(draftStorageKey, JSON.stringify(changes));
  } catch {
    // Keep the draft in memory when storage is unavailable.
  }
  return (modelReads[draftPath] = { ...draft, ...changes });
}
