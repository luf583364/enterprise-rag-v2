import { createPinia, setActivePinia } from "pinia";
import { beforeEach, afterEach, describe, expect, it, vi } from "vitest";
import type { IdentityUser } from "@/types/identity";
import type { SessionDTO } from "@/types/sessions";
import type { BusinessMessagePayload } from "@shared/business";
import type { NetworkAvailabilityV1 } from "@shared/networkPolicy";
import { sessionsApi, SessionsApiError } from "@/api/sessions";
import { fetchNetworkAvailability } from "@/api/networkPolicy";
import { runBusinessTurn } from "@/api/business";
import { useDialogueStore } from "./dialogue";
import { useAuthStore } from "./auth";
import { useSessionsStore } from "./sessions";

vi.mock("@/api/business", () => ({ runBusinessTurn: vi.fn() }));
vi.mock("@/api/networkPolicy", async (original) => ({
  ...await original<typeof import("@/api/networkPolicy")>(), fetchNetworkAvailability: vi.fn(),
}));

const availability: NetworkAvailabilityV1 = {
  contract_version: "model-access.v1", availability_revision: "available-1", default_answer_method: "cloud",
  methods: ["intranet", "cloud", "web_search"].map(method => ({
    answer_method: method as "intranet" | "cloud" | "web_search", available: method !== "web_search",
    reason_code: method === "web_search" ? "web_search_unavailable" : null,
    recipients: [], model_summary: [],
  })),
};
function remote(id = "controlled-1"): SessionDTO {
  return { session_id: id, session_type: "dialogue", title: "会话", message_revision: 0,
    created_at: "2026-09-14T00:00:00Z", updated_at: "2026-09-14T00:00:00Z",
    network_binding: { session_id: id, actor_id: "actor", workspace_id: "workspace",
      data_profile_version: "profile-1", answer_method: "cloud", revision: 1,
      recipient_set_hash: "a".repeat(64), created_at: "2026-09-14T00:00:00Z" },
  };
}
function result(status = 200, code: string | null = null): BusinessMessagePayload {
  return { kind: "text", capability: "general_chat", status: status >= 400 ? "failed" : "success",
    text: "回答", decision: null, analytics: null, lookup: null,
    source: { source_profile: "unknown", freshness: "", data_as_of: null, limitations: [], production_binding_enabled: false },
    diagnostics: { endpoint: "/api/chat", request_id: "request", http_status: status, latency_ms: 1, error_code: code },
    raw_response: {}, citations: [],
  };
}
async function fixture() {
  const auth = useAuthStore();
  auth.user = { user_id: "actor", status: "ACTIVE" } as IdentityUser;
  const sessions = useSessionsStore();
  await sessions.ensureHydrated();
  const store = useDialogueStore();
  store.selectSession(sessions.activeDialogueSessionId);
  await store.loadNetworkAvailability();
  return { store, sessions, auth };
}
beforeEach(() => {
  vi.restoreAllMocks();
  setActivePinia(createPinia());
  vi.mocked(fetchNetworkAvailability).mockReset().mockResolvedValue(availability);
  vi.mocked(runBusinessTurn).mockReset().mockResolvedValue(result());
  vi.spyOn(sessionsApi, "list").mockResolvedValue([{ ...remote("old"), network_binding: null }]);
  vi.spyOn(sessionsApi, "listMessages").mockResolvedValue([]);
  vi.spyOn(sessionsApi, "create").mockResolvedValue(remote());
  vi.spyOn(sessionsApi, "updateNetworkBinding").mockImplementation(async (id, req) => ({
    ...remote(id),
    network_binding: {
      ...remote(id).network_binding!,
      answer_method: req.network_preference.answer_method,
      answer_model_entry_id: req.network_preference.answer_model_entry_id,
      revision: req.expected_binding_revision + 1,
    },
  }));
  vi.spyOn(sessionsApi, "appendMessage").mockResolvedValue({} as never);
  vi.spyOn(sessionsApi, "memoryCapability").mockImplementation(async id => ({
    session_id: id, enabled: true, mode: "primary", session_revision: 0, turn_state: "ready",
    client_history_required: false, client_message_writes_allowed: false, expected_revision_required: true,
  }));
});
afterEach(() => { vi.restoreAllMocks(); });

describe("controlled dialogue context", () => {
  it.each([false, true])("keeps disabled menu visible without changing retained binding protection (%s)", async bound => {
    if (bound) vi.mocked(sessionsApi.list).mockResolvedValue([remote()]);
    vi.mocked(fetchNetworkAvailability).mockResolvedValue({ ...availability,
      default_answer_method: null,
      methods: availability.methods.map(method => ({ ...method, available: false,
        reason_code: "network_modes_unavailable", recipients: [], model_summary: [],
      })),
    });
    const { store } = await fixture();
    expect(store.networkAvailability?.methods).toHaveLength(3);
    expect(store.networkState).toBe("off");
    expect(store.networkBlocked).toBe(bound);
    expect(await store.changeAnswerMethod("cloud")).toBe(false);
    expect(sessionsApi.create).not.toHaveBeenCalled();
    expect(await store.sendMessage("已有配置测试")).toBe(!bound);
    expect(runBusinessTurn).toHaveBeenCalledTimes(bound ? 0 : 1);
  });
  it("adds the first binding to historical conversation without creating another session", async () => {
    const { store, sessions } = await fixture();
    const ids = sessions.sessions.map(item => item.id);
    expect(store.networkBlocked).toBe(true);
    expect(await store.changeAnswerMethod("cloud")).toBe(true);
    expect(sessionsApi.create).not.toHaveBeenCalled();
    expect(sessionsApi.updateNetworkBinding).toHaveBeenCalledWith(
      "old",
      {
        network_preference: {
          contract_version: "network-policy.v1",
          answer_method: "cloud",
          expected_availability_revision: "available-1",
        },
        expected_binding_revision: 0,
      },
      "",
    );
    expect(sessions.sessions.map(item => item.id)).toEqual(ids);
    expect(store.sessionId).toBe("old");
    await store.sendMessage("新问题");
    expect(runBusinessTurn).toHaveBeenCalledWith(expect.objectContaining({
      sessionId: "old", history: [], networkBinding: remote("old").network_binding,
    }), expect.anything());
    expect(sessionsApi.appendMessage).not.toHaveBeenCalled();
  });
  it("switches the current conversation in place without adding history rows", async () => {
    vi.mocked(sessionsApi.list).mockResolvedValue([remote()]);
    vi.mocked(fetchNetworkAvailability).mockResolvedValue({
      ...availability,
      methods: availability.methods.map(item => ({ ...item, available: true, reason_code: null })),
    });
    const { store, sessions } = await fixture();
    const ids = sessions.sessions.map(item => item.id);
    expect(await store.changeAnswerMethod("web_search")).toBe(true);
    expect(sessionsApi.create).not.toHaveBeenCalled();
    expect(sessionsApi.updateNetworkBinding).toHaveBeenCalledWith(
      "controlled-1",
      {
        network_preference: {
          contract_version: "network-policy.v1",
          answer_method: "web_search",
          expected_availability_revision: "available-1",
        },
        expected_binding_revision: 1,
      },
      "",
    );
    expect(sessions.sessions.map(item => item.id)).toEqual(ids);
    expect(store.sessionId).toBe("controlled-1");
    expect(store.networkBinding?.answer_method).toBe("web_search");
    expect(store.networkBinding?.revision).toBe(2);
  });

  it("changes the answer model on the current conversation and applies it to the next request", async () => {
    vi.mocked(sessionsApi.list).mockResolvedValue([{
      ...remote(),
      network_binding: { ...remote().network_binding!, answer_model_entry_id: "model-a" },
    }]);
    vi.mocked(fetchNetworkAvailability).mockResolvedValue({
      ...availability,
      methods: availability.methods.map(item => item.answer_method === "cloud" ? {
        ...item,
        answer_model_options: [
          { model_entry_id: "model-a", display_name: "Model A", model_id: "a", is_default: true },
          { model_entry_id: "model-b", display_name: "Model B", model_id: "b", is_default: false },
        ],
      } : item),
    });
    const { store, sessions } = await fixture();
    const ids = sessions.sessions.map(item => item.id);

    expect(await store.changeAnswerModel("model-b")).toBe(true);
    expect(sessionsApi.create).not.toHaveBeenCalled();
    expect(sessionsApi.updateNetworkBinding).toHaveBeenCalledWith(
      "controlled-1",
      {
        network_preference: {
          contract_version: "network-policy.v1",
          answer_method: "cloud",
          answer_model_entry_id: "model-b",
          expected_availability_revision: "available-1",
        },
        expected_binding_revision: 1,
      },
      "",
    );
    expect(sessions.sessions.map(item => item.id)).toEqual(ids);
    expect(store.networkBinding?.answer_model_entry_id).toBe("model-b");

    await store.sendMessage("next turn");
    expect(runBusinessTurn).toHaveBeenCalledWith(expect.objectContaining({
      networkBinding: expect.objectContaining({ answer_model_entry_id: "model-b", revision: 2 }),
    }), expect.anything());
  });

  it("does not switch or retry stale historical binding", async () => {
    const { store } = await fixture();
    vi.mocked(sessionsApi.updateNetworkBinding).mockRejectedValueOnce(
      new SessionsApiError("stale", 409),
    );
    expect(await store.changeAnswerMethod("cloud")).toBe(false);
    expect(store.sessionId).toBe("old");
    expect(sessionsApi.updateNetworkBinding).toHaveBeenCalledTimes(1);
    expect(store.networkError).toContain("草稿已保留");
  });
  it("rejects unavailable choices without creating sessions", async () => {
    const { store } = await fixture();
    expect(await store.changeAnswerMethod("web_search")).toBe(false);
    expect(sessionsApi.create).not.toHaveBeenCalled();
  });
  it("restores bindings from server sessions and refuses flag-off legacy fallback", async () => {
    vi.mocked(sessionsApi.list).mockResolvedValue([remote()]);
    const { store } = await fixture();
    expect(store.networkBinding?.answer_method).toBe("cloud");
    vi.mocked(fetchNetworkAvailability).mockResolvedValue(null);
    await store.loadNetworkAvailability();
    expect(await store.sendMessage("禁止降级")).toBe(false);
    expect(runBusinessTurn).not.toHaveBeenCalled();
  });
  it("requires primary memory before any controlled message append or send", async () => {
    const { store } = await fixture();
    await store.changeAnswerMethod("cloud");
    vi.mocked(sessionsApi.memoryCapability).mockResolvedValue({
      session_id: "old", enabled: false, mode: "disabled", session_revision: 0,
      turn_state: "ready", client_history_required: true, client_message_writes_allowed: true,
      expected_revision_required: false,
    });
    expect(await store.sendMessage("保留草稿")).toBe(false);
    expect(sessionsApi.appendMessage).not.toHaveBeenCalled();
    expect(runBusinessTurn).not.toHaveBeenCalled();
  });
  it.each(["network_context_changed", "session_revision_conflict"])("does not resend controlled 409 %s", async code => {
    const { store } = await fixture();
    await store.changeAnswerMethod("cloud");
    vi.mocked(runBusinessTurn).mockResolvedValue(result(409, code));
    expect(await store.sendMessage("保留此问题")).toBe(false);
    expect(runBusinessTurn).toHaveBeenCalledTimes(1);
    expect(store.messages).toEqual([]);
  });
  it("keeps in-flight output on the old bound session when the mode creates a new context", async () => {
    const { store } = await fixture();
    await store.changeAnswerMethod("cloud");
    let finish!: (value: BusinessMessagePayload) => void;
    vi.mocked(runBusinessTurn).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    const sending = store.sendMessage("旧问题");
    await Promise.resolve(); await Promise.resolve();
    vi.mocked(sessionsApi.create).mockResolvedValue(remote("controlled-2"));
    await store.createConversation("cloud");
    finish(result());
    await sending;
    expect(store.messages).toEqual([]);
    expect(store.messagesBySession.old.at(-1)?.content).toBe("回答");
    expect(store.sessionId).toBe("controlled-2");
  });
  it("ignores a late historical binding result after the user selects another conversation", async () => {
    const { store, sessions } = await fixture();
    let finish!: (value: SessionDTO) => void;
    vi.mocked(sessionsApi.updateNetworkBinding).mockImplementationOnce(
      () => new Promise(resolve => { finish = resolve; }),
    );
    const switching = store.changeAnswerMethod("cloud");
    store.selectSession("other");
    finish(remote("old"));
    expect(await switching).toBe(false);
    expect(store.sessionId).toBe("other");
    expect(sessions.activeDialogueSessionId).toBe("old");
  });
});
