import { effectScope, nextTick, onBeforeUnmount, reactive, type Ref } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ChatAttachmentDraft, ChatAttachmentJobV1 } from "@/types/chatAttachments";
import { getDialogueStarters, type DialogueStarter } from "@/utils/dialoguePersonalization";
import { availableManagedSkills } from "@/api/managedSkills";
import { fetchChatSkillShortcuts } from "@/api/chatSkillShortcuts";
import { IdentityApiError } from "@/api/identity";
import type { AvailableManagedSkill } from "@/types/managedSkills";
import type { ChatSkillShortcutV1 } from "@shared/chatSkillShortcuts";

const dependencies = vi.hoisted(() => ({
  auth: null as unknown,
  sessions: null as unknown,
  dialogue: null as unknown,
  sendMessage: vi.fn(),
  emit: vi.fn(),
}));
vi.mock("vue", async (importOriginal) => ({
  ...(await importOriginal<typeof import("vue")>()),
  onMounted: vi.fn(),
  onBeforeUnmount: vi.fn(),
  useSSRContext: () => ({ modules: new Set() }),
}));
vi.mock("vue-router", () => ({
  useRoute: () => ({ query: {} }),
  useRouter: () => ({ replace: vi.fn() }),
}));
vi.mock("@/stores/auth", () => ({ useAuthStore: () => dependencies.auth }));
vi.mock("@/stores/sessions", () => ({ useSessionsStore: () => dependencies.sessions }));
vi.mock("@/stores/dialogue", () => ({ useDialogueStore: () => dependencies.dialogue }));
vi.mock("@/api/managedSkills", async original => ({
  ...(await original<typeof import("@/api/managedSkills")>()),
  availableManagedSkills: vi.fn(),
}));
vi.mock("@/api/chatSkillShortcuts", () => ({ fetchChatSkillShortcuts: vi.fn() }));
vi.mock("@/api/chatAttachments", () => ({
  cancelChatAttachmentJob: vi.fn(),
  createChatAttachmentJob: vi.fn(),
  deleteChatAttachment: vi.fn(),
  fetchChatAttachment: vi.fn(),
  getChatAttachmentCapability: vi.fn(),
  getChatAttachmentJob: vi.fn(),
  listChatAttachments: vi.fn(),
  uploadChatAttachment: vi.fn(),
  uploadChatAttachmentOriginal: vi.fn(),
  processChatAttachmentOriginal: vi.fn(),
}));
vi.mock("@/api/networkGrants", () => ({
  networkGrantsApi: {
    source: vi.fn(),
    recipients: vi.fn(),
    list: vi.fn(),
    create: vi.fn(),
  },
}));
vi.mock("@/composables/useResizableRail", () => ({
  useResizableRail: () => ({ railWidth: 196, collapsed: { value: false } }),
}));

import DialogueView from "./DialogueView.vue";
import {
  cancelChatAttachmentJob,
  getChatAttachmentJob,
  listChatAttachments,
  uploadChatAttachment,
  uploadChatAttachmentOriginal,
  processChatAttachmentOriginal,
  getChatAttachmentCapability,
} from "@/api/chatAttachments";
import { networkGrantsApi } from "@/api/networkGrants";

interface SetupBindings {
  loadSkills(): Promise<void>;
  skills: Ref<ChatSkillShortcutV1[]>;
  managedSkills: Ref<AvailableManagedSkill[]>;
  skillsError: Ref<string>;
  workspaceRail: { collapsed: Ref<boolean> };
  draft: Ref<string>;
  composerAttachments: Ref<ChatAttachmentDraft[]>;
  sessionAttachments: Ref<unknown[]>;
  attachmentPreparationBusy: Ref<boolean>;
  loadSessionAttachments(sessionId: string): Promise<void>;
  handleFilesSelected(files: File[]): Promise<void>;
  ensureAttachmentSession(): Promise<string | null>;
  removeComposerAttachment(attachmentId: string): void;
  retryComposerAttachment(attachmentId: string): Promise<void>;
  uploadAttachment(sessionId: string, file: File, draft: ChatAttachmentDraft): Promise<void>;
  pollAttachmentJob(
    sessionId: string,
    attachmentId: string,
    initial: ChatAttachmentJobV1,
    controller: AbortController,
    isCurrent: () => boolean,
  ): Promise<ChatAttachmentJobV1 | undefined>;
  reanalyzeAttachment(message: import("@/stores/chat").ChatMessage): Promise<void>;
  submitWithAttachments(payload: { message: string; attachmentRefs: string[] }): Promise<void>;
  changeAnswerMethod(method: "intranet" | "cloud" | "web_search"): Promise<void>;
  createNewSession(): Promise<void>;
  ensureDefaultAnswerMethod(): Promise<void>;
  selectedHistoricalAnalysisRef: Ref<unknown>;
  applyWelcomeStarter(starter: DialogueStarter): void;
}

const scopes: ReturnType<typeof effectScope>[] = [];
function workspace() {
  const scope = effectScope();
  scopes.push(scope);
  // Execute the real SFC setup, without a browser DOM or network. Lifecycle
  // mounting is mocked above; watchers and deferred submit callbacks are real.
  return scope.run(() =>
    (
      DialogueView as unknown as {
        setup(props: object, context: { expose: () => void; emit: typeof dependencies.emit }): SetupBindings;
      }
    ).setup({}, { expose: () => {}, emit: dependencies.emit }),
  )!;
}

function pendingSubmission() {
  let resolve!: (accepted: boolean) => void;
  const promise = new Promise<boolean>((done) => {
    resolve = done;
  });
  dependencies.sendMessage.mockReturnValueOnce(promise);
  return { resolve };
}

function attachment(): ChatAttachmentDraft {
  return {
    id: "draft-A",
    name: "private-A.txt",
    attachmentRef: "A-ref",
    status: "ready",
  } as ChatAttachmentDraft;
}

describe("DialogueView delayed submission lifecycle", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.stubGlobal("sessionStorage", { removeItem: vi.fn() });
    vi.mocked(cancelChatAttachmentJob).mockResolvedValue({} as never);
    dependencies.auth = reactive({ identityRevision: 1, user: null, hasCapability: () => false });
    dependencies.sessions = reactive({
      activeDialogueSessionId: "A",
      isHydrating: false,
      hydrationError: null,
      sessionsByType: () => [],
      isPersistedSession: () => false,
      activeSessionFor: () => ({ id: "A", title: "Existing conversation" }),
      generateTitleFromFirstMessage: vi.fn(),
      ensurePersistedSession: vi.fn(),
      createSession: vi.fn(),
    });
    dependencies.dialogue = reactive({
      draft: "",
      runningSessionIds: [],
      messages: [],
      inputLocked: false,
      isStreaming: false,
      historyLoadError: null,
      submissionError: null,
      selectSession: vi.fn(),
      sendMessage: dependencies.sendMessage,
      changeAnswerMethod: vi.fn(),
      createConversation: vi.fn(),
      loadNetworkAvailability: vi.fn(),
      prepareNetworkAvailability: vi.fn(),
    });
  });

  it.each([false, true])("preserves sidebar state while switching and restoring history (collapsed=%s)", async collapsed => {
    const view = workspace();
    view.workspaceRail.collapsed.value = collapsed;
    dependencies.emit.mockClear();
    const sessions = dependencies.sessions as { activeDialogueSessionId: string };
    const dialogue = dependencies.dialogue as { messages: unknown[]; historyLoadError: string | null };
    for (const id of ["B", "C", "A"]) {
      sessions.activeDialogueSessionId = id;
      dialogue.messages = [];
      await nextTick();
      expect(view.workspaceRail.collapsed.value).toBe(collapsed);
      dialogue.historyLoadError = "history unavailable";
      await nextTick();
      dialogue.historyLoadError = null;
      dialogue.messages = [{ id, role: "user", content: "Restored history" }];
      await nextTick();
      expect(view.workspaceRail.collapsed.value).toBe(collapsed);
    }
    expect(dependencies.emit).not.toHaveBeenCalled();
  });

  it("keeps prompt shortcuts working while surfacing a disabled office catalog, and clears the error on retry", async () => {
    const shortcut = { skillId: "knowledge.answer", displayName: "授权知识问答", safeDescription: "问答", prompt: "请问：", available: true, reasonCode: null };
    vi.mocked(fetchChatSkillShortcuts).mockResolvedValue([shortcut]);
    vi.mocked(availableManagedSkills)
      .mockRejectedValueOnce(new IdentityApiError("disabled", 404, "managed_skills_disabled"))
      .mockResolvedValueOnce([]);
    const view = workspace();
    await view.loadSkills();
    expect(view.skills.value).toEqual([shortcut]);
    expect(view.managedSkills.value).toEqual([]);
    expect(view.skillsError.value).toContain("企业技能尚未开放");
    await view.loadSkills();
    expect(view.skillsError.value).toBe("");
    expect(view.skills.value).toEqual([shortcut]);
    expect(dependencies.sendMessage).not.toHaveBeenCalled();
  });

  it.each([false, true])("collapses for a successful new conversation only (accepted=%s)", async accepted => {
    Object.assign(dependencies.dialogue as object, { networkState: "ready", networkBinding: { answer_method: "cloud" } });
    const view = workspace();
    view.workspaceRail.collapsed.value = false;
    dependencies.emit.mockClear();
    const dialogue = dependencies.dialogue as { createConversation: ReturnType<typeof vi.fn> };
    dialogue.createConversation.mockResolvedValueOnce(accepted);
    await view.createNewSession();
    expect(view.workspaceRail.collapsed.value).toBe(accepted);
    expect(dependencies.emit).toHaveBeenCalledTimes(accepted ? 1 : 0);
  });

  it("fills a welcome prompt without submitting or replacing an existing draft", () => {
    Object.assign(dependencies.auth as object, { hasCapability: () => true });
    const view = workspace();
    const [knowledge, attachment] = getDialogueStarters({ canUseKnowledge: true, canUseAnalytics: true });
    view.applyWelcomeStarter(knowledge);
    expect(view.draft.value).toBe(knowledge.prompt);
    view.applyWelcomeStarter(attachment);
    expect(view.draft.value).toBe(knowledge.prompt);
    expect(dependencies.sendMessage).not.toHaveBeenCalled();
  });

  it.each(["permission", "network", "upload"])("keeps welcome prompts blocked by %s", reason => {
    Object.assign(dependencies.auth as object, { hasCapability: () => reason !== "permission" });
    Object.assign(dependencies.dialogue as object, { networkBlocked: reason === "network" });
    const view = workspace();
    view.attachmentPreparationBusy.value = reason === "upload";
    view.applyWelcomeStarter(getDialogueStarters({ canUseKnowledge: true, canUseAnalytics: true })[0]);
    expect(view.draft.value).toBe("");
    expect(dependencies.sendMessage).not.toHaveBeenCalled();
  });
  afterEach(() => {
    scopes.splice(0).forEach((scope) => scope.stop());
    vi.unstubAllGlobals();
  });

  it.each([
    [false, ""], [true, ""],
    [false, "智能对话 1"], [true, "智能对话 1"],
    [false, "普通对话"], [true, "普通对话"],
  ] as const)("requests a bound title after completion for the original session (attachments=%s, title=%s)", async (attachments, title) => {
    const sessions = dependencies.sessions as { activeDialogueSessionId: string; activeSessionFor: () => { id: string; title: string }; generateTitleFromFirstMessage: ReturnType<typeof vi.fn> };
    sessions.activeSessionFor = () => ({ id: "A", title });
    const dialogue = dependencies.dialogue as { networkBinding: object; messagesBySession: Record<string, { status: string }[]> };
    dialogue.networkBinding = {};
    dialogue.messagesBySession = { A: [] };
    const view = workspace();
    const pending = pendingSubmission();
    const submitted = attachments
      ? view.submitWithAttachments({ message: "First question", attachmentRefs: ["A-ref"] })
      : view.submitWithAttachments({ message: "First question", attachmentRefs: [] });
    expect(sessions.generateTitleFromFirstMessage).not.toHaveBeenCalled();
    sessions.activeDialogueSessionId = "B";
    dialogue.messagesBySession.A = [{ status: "complete" }];
    pending.resolve(true);
    await submitted;
    expect(sessions.generateTitleFromFirstMessage).toHaveBeenCalledWith("A", "First question", title);
  });

  it.each([
    [false, "我手动设置的标题", false], [true, "我手动设置的标题", false],
    [false, "", true], [true, "", true],
  ] as const)("preserves a custom title or a later turn (attachments=%s, title=%s, hasHistory=%s)", async (attachments, title, hasHistory) => {
    const sessions = dependencies.sessions as { activeSessionFor: () => { id: string; title: string }; generateTitleFromFirstMessage: ReturnType<typeof vi.fn> };
    sessions.activeSessionFor = () => ({ id: "A", title });
    Object.assign(dependencies.dialogue as object, {
      networkBinding: {}, messages: hasHistory ? [{ role: "user", content: "Earlier question" }] : [],
      messagesBySession: { A: [{ status: "complete" }] },
    });
    const view = workspace();
    dependencies.sendMessage.mockResolvedValueOnce(true);
    if (attachments) await view.submitWithAttachments({ message: "Question", attachmentRefs: ["A-ref"] });
    else await view.submitWithAttachments({ message: "Question", attachmentRefs: [] });
    expect(sessions.generateTitleFromFirstMessage).not.toHaveBeenCalled();
  });

  it.each([false, true])("does not title a rejected or failed bound turn (accepted=%s)", async (accepted) => {
    const sessions = dependencies.sessions as { activeSessionFor: () => { id: string; title: string }; generateTitleFromFirstMessage: ReturnType<typeof vi.fn> };
    sessions.activeSessionFor = () => ({ id: "A", title: "智能对话 1" });
    Object.assign(dependencies.dialogue as object, { networkBinding: {}, messagesBySession: { A: [{ status: "error" }] } });
    const view = workspace();
    dependencies.sendMessage.mockResolvedValueOnce(accepted);
    await view.submitWithAttachments({ message: "First question", attachmentRefs: [] });
    expect(sessions.generateTitleFromFirstMessage).not.toHaveBeenCalled();
  });

  it("keeps text but clears attachments and historical references after mode creation succeeds", async () => {
    const view = workspace();
    view.draft.value = "尚未发送的草稿";
    view.composerAttachments.value = [attachment()];
    view.selectedHistoricalAnalysisRef.value = { artifact_id: "prior-result" };
    const change = vi.mocked((dependencies.dialogue as { changeAnswerMethod: () => Promise<boolean> }).changeAnswerMethod);
    change.mockResolvedValueOnce(false);
    await view.changeAnswerMethod("cloud");
    expect(view.composerAttachments.value).toHaveLength(1);
    change.mockResolvedValueOnce(true);
    await view.changeAnswerMethod("cloud");
    expect(view.draft.value).toBe("尚未发送的草稿");
    expect(view.composerAttachments.value).toEqual([]);
    expect(view.selectedHistoricalAnalysisRef.value).toBeNull();
  });

  it("keeps new conversation available when the selected legacy history failed to load", async () => {
    const sessions = dependencies.sessions as { hydrationError: string | null };
    const dialogue = dependencies.dialogue as {
      networkState: string;
      networkBinding?: object;
      networkAvailability?: { default_answer_method: "cloud" };
      changeAnswerMethod: ReturnType<typeof vi.fn>;
      createConversation: ReturnType<typeof vi.fn>;
    };
    sessions.hydrationError = "legacy history unavailable";
    Object.assign(dialogue, {
      networkState: "ready",
      networkBinding: undefined,
      networkAvailability: { default_answer_method: "cloud" },
    });
    dialogue.createConversation.mockResolvedValueOnce(true);

    const view = workspace();
    dialogue.changeAnswerMethod.mockClear();
    await view.createNewSession();

    expect(dialogue.createConversation).toHaveBeenCalledWith("cloud");
    expect(dialogue.changeAnswerMethod).not.toHaveBeenCalled();
  });

  it("can create a new conversation while the current one is processing", async () => {
    const dialogue = dependencies.dialogue as { createConversation: ReturnType<typeof vi.fn> };
    Object.assign(dialogue, { inputLocked: true, isStreaming: true, networkState: "ready",
      networkBinding: { answer_method: "cloud" } });
    const view = workspace();
    view.draft.value = "A next draft";
    await view.createNewSession();
    expect(dialogue.createConversation).toHaveBeenCalledWith("cloud");
    expect(view.draft.value).toBe("A next draft");
  });

  it.each([false, true])("preserves a newly edited draft when the previous submit is rejected (attachments=%s)", async attachments => {
    const view = workspace();
    const pending = pendingSubmission();
    const submitted = attachments
      ? view.submitWithAttachments({ message: "First question", attachmentRefs: ["A-ref"] })
      : view.submitWithAttachments({ message: "First question", attachmentRefs: [] });
    view.draft.value = "Next question draft";
    pending.resolve(false);
    await submitted;
    expect(view.draft.value).toBe("Next question draft");
  });
  it("recovers when a superseding availability request becomes ready after mount", async () => {
    const dialogue = dependencies.dialogue as {
      networkState: string;
      networkBinding?: object;
      networkAvailability?: { default_answer_method: "cloud" };
      changeAnswerMethod: ReturnType<typeof vi.fn>;
    };
    Object.assign(dialogue, {
      networkState: "loading",
      networkBinding: undefined,
      networkAvailability: { default_answer_method: "cloud" },
    });
    workspace();

    dialogue.networkState = "ready";
    await nextTick();

    expect(dialogue.changeAnswerMethod).toHaveBeenCalledTimes(1);
    expect(dialogue.changeAnswerMethod).toHaveBeenCalledWith("cloud");
  });
  it.each([true, false])("waits for history restoration before default-mode recovery (restored binding=%s)", async bindingRestored => {
    const sessions = dependencies.sessions as { isHydrating: boolean };
    const dialogue = dependencies.dialogue as { networkBinding?: object; changeAnswerMethod: ReturnType<typeof vi.fn> };
    sessions.isHydrating = true;
    Object.assign(dialogue, { networkState: "ready", networkAvailability: { default_answer_method: "cloud" } });
    workspace();
    await nextTick();
    expect(dialogue.changeAnswerMethod).not.toHaveBeenCalled();
    if (bindingRestored) dialogue.networkBinding = { answer_method: "cloud" };
    sessions.isHydrating = false;
    await nextTick();
    expect(dialogue.changeAnswerMethod).toHaveBeenCalledTimes(bindingRestored ? 0 : 1);
  });
  it("opens a usable default conversation when the selected legacy session has no network binding", async () => {
    const dialogue = dependencies.dialogue as {
      messages: unknown[];
      networkState: string;
      networkBinding?: object;
      networkAvailability?: { default_answer_method: "cloud" };
      changeAnswerMethod: ReturnType<typeof vi.fn>;
    };
    Object.assign(dialogue, {
      messages: [{ id: "legacy-message" }],
      networkState: "ready",
      networkBinding: undefined,
      networkAvailability: { default_answer_method: "cloud" },
    });
    const view = workspace();
    await view.ensureDefaultAnswerMethod();
    expect(dialogue.changeAnswerMethod).toHaveBeenCalledWith("cloud");

    dialogue.changeAnswerMethod.mockClear();
    dialogue.networkBinding = { answer_method: "cloud" };
    await view.ensureDefaultAnswerMethod();
    expect(dialogue.changeAnswerMethod).not.toHaveBeenCalled();
  });
  it("reanalyzes the full persisted input even when only one attachment has visible citations", async () => {
    const view = workspace();
    await view.reanalyzeAttachment({ id: "answer", role: "assistant", content: "result", citations: [],
      attachmentAnalysisRequest: { message: "compare originals", attachment_refs: ["att-a", "att-b"] },
      answerView: { schema_version: "answer-view-model.v1", citations: [] } as never,
    });
    expect(dependencies.sendMessage).toHaveBeenCalledWith("compare originals", ["att-a", "att-b"], undefined, true);
  });

  it("reanalyzes a failed persisted attachment request without requiring an AnswerView", async () => {
    const view = workspace();
    await view.reanalyzeAttachment({
      id: "failed-answer", role: "assistant", status: "error", content: "附件分析未完成",
      citations: [],
      attachmentAnalysisRequest: { message: "analyze original", attachment_refs: ["att-a"] },
    });

    expect(dependencies.sendMessage).toHaveBeenCalledWith(
      "analyze original", ["att-a"], undefined, true,
    );
  });

  it.each([false, true])(
    "does not restore another session's rejected draft (attachments=%s)",
    async (withAttachments) => {
      const view = workspace();
      const pending = pendingSubmission();
      view.composerAttachments.value = [attachment()];
      const submission = withAttachments
        ? view.submitWithAttachments({ message: "private A prompt", attachmentRefs: ["A-ref"] })
        : view.submitWithAttachments({ message: "private A prompt", attachmentRefs: [] });
      (dependencies.sessions as { activeDialogueSessionId: string }).activeDialogueSessionId = "B";
      await nextTick();
      view.draft.value = "B draft";
      pending.resolve(false);
      await submission;
      expect(view.draft.value).toBe("B draft");
      expect(view.composerAttachments.value).toEqual([]);
    },
  );

  it.each([false, true])(
    "does not restore a signed-out actor's rejected draft (attachments=%s)",
    async (withAttachments) => {
      const view = workspace();
      const pending = pendingSubmission();
      view.composerAttachments.value = [attachment()];
      const submission = withAttachments
        ? view.submitWithAttachments({ message: "private A prompt", attachmentRefs: ["A-ref"] })
        : view.submitWithAttachments({ message: "private A prompt", attachmentRefs: [] });
      (dependencies.auth as { identityRevision: number }).identityRevision += 1;
      await nextTick();
      pending.resolve(false);
      await submission;
      expect(view.draft.value).toBe("");
      expect(view.composerAttachments.value).toEqual([]);
    },
  );

  it("still restores a rejected attachment turn in the original identity and session", async () => {
    const view = workspace();
    const pending = pendingSubmission();
    view.composerAttachments.value = [attachment()];
    const submission = view.submitWithAttachments({
      message: "retry this",
      attachmentRefs: ["A-ref"],
    });
    pending.resolve(false);
    await submission;
    expect(view.draft.value).toBe("retry this");
    expect(view.composerAttachments.value).toEqual([attachment()]);
  });

  it("does not restore drafts after the component was unmounted", async () => {
    const view = workspace();
    const pending = pendingSubmission();
    const submission = view.submitWithAttachments({ message: "private prompt", attachmentRefs: [] });
    vi.mocked(onBeforeUnmount).mock.calls.forEach(([callback]) => callback());
    pending.resolve(false);
    await submission;
    expect(view.draft.value).toBe("");
  });

  it("drops late attachment lists even when a new actor has the same active session ID", async () => {
    const view = workspace();
    (dependencies.sessions as { isPersistedSession: () => boolean }).isPersistedSession = () =>
      true;
    let resolve!: (items: never[]) => void;
    vi.mocked(listChatAttachments).mockReturnValueOnce(
      new Promise((done) => {
        resolve = done;
      }),
    );
    const request = view.loadSessionAttachments("A");
    (dependencies.auth as { identityRevision: number }).identityRevision += 1;
    resolve([{ attachment_ref: "private-A" }] as never[]);
    await request;
    expect(view.sessionAttachments.value).toEqual([]);
  });

  it("does not create sessions or restore private filenames after identity changes during upload preparation", async () => {
    const view = workspace();
    const sessions = dependencies.sessions as {
      ensurePersistedSession: ReturnType<typeof vi.fn>;
      createSession: ReturnType<typeof vi.fn>;
    };
    let resolve!: (persisted: boolean) => void;
    sessions.ensurePersistedSession.mockReturnValueOnce(
      new Promise((done) => {
        resolve = done;
      }),
    );
    const upload = view.handleFilesSelected([
      { name: "private-A.txt", size: 3, type: "text/plain" } as File,
    ]);
    (dependencies.auth as { identityRevision: number }).identityRevision += 1;
    resolve(false);
    await upload;
    expect(view.composerAttachments.value).toEqual([]);
    expect(view.attachmentPreparationBusy.value).toBe(false);
    expect(sessions.createSession).not.toHaveBeenCalled();
  });

  it.each([
    ["A", false, "A"],
    ["other-session", false, null],
    ["A", true, null],
  ])("reuses only the available owned network session for uploads (%s, blocked=%s)", async (boundSession, blocked, expected) => {
    Object.assign(dependencies.dialogue as object, {
      networkBinding: { session_id: boundSession }, networkBlocked: blocked,
    });
    const view = workspace();
    expect(await view.ensureAttachmentSession()).toBe(expected);
    const sessions = dependencies.sessions as {
      ensurePersistedSession: ReturnType<typeof vi.fn>;
      createSession: ReturnType<typeof vi.fn>;
    };
    expect(sessions.ensurePersistedSession).not.toHaveBeenCalled();
    expect(sessions.createSession).not.toHaveBeenCalled();
  });

  it("keeps rejected files in the composer without creating a session or uploading", async () => {
    const view = workspace();
    const sessions = dependencies.sessions as {
      ensurePersistedSession: ReturnType<typeof vi.fn>;
      createSession: ReturnType<typeof vi.fn>;
    };

    await view.handleFilesSelected([
      { name: "unsupported.exe", size: 1, type: "application/octet-stream" } as File,
      { name: "empty.txt", size: 0, type: "text/plain" } as File,
    ]);

    expect(view.composerAttachments.value).toMatchObject([
      { name: "unsupported.exe", status: "error", error: "仅支持 PNG、JPG、PDF、DOCX、XLSX、TXT、MD" },
      { name: "empty.txt", status: "error", error: "文件内容为空" },
    ]);
    expect(sessions.ensurePersistedSession).not.toHaveBeenCalled();
    expect(sessions.createSession).not.toHaveBeenCalled();
    expect(uploadChatAttachment).not.toHaveBeenCalled();
  });

  it("saves the original once and explicitly reprocesses after permission denial with the frozen binding", async () => {
    Object.assign(dependencies.dialogue as object, { networkBinding: { session_id: "A", revision: 7 } });
    const view = workspace();
    const draft = { id: "original", name: "a.txt", size: 1, contentType: "text/plain", status: "uploading", progress: 0 } as ChatAttachmentDraft;
    view.composerAttachments.value = [draft];
    vi.mocked(getChatAttachmentCapability).mockResolvedValueOnce({ mode: "original_job_v1" });
    vi.mocked(uploadChatAttachmentOriginal).mockResolvedValueOnce({ attachment_ref: "raw-a", session_id: "A" } as never);
    const job = { job_id: "job-1", session_id: "A", status: "failed", error_code: "ATTACHMENT_MODEL_UNAVAILABLE" } as ChatAttachmentJobV1;
    vi.mocked(processChatAttachmentOriginal).mockResolvedValueOnce(job);
    await view.uploadAttachment("A", {} as File, draft);
    expect(view.composerAttachments.value[0]).toMatchObject({
      originalRef: "raw-a", status: "error", canReprocess: true, canRefreshJob: false,
      error: "原件已保存，未配置可用的图片解析模型",
    });
    expect(view.composerAttachments.value[0]?.attachmentRef).toBeUndefined();
    await view.submitWithAttachments({ message: "Analyze", attachmentRefs: [] });
    expect(dependencies.sendMessage).not.toHaveBeenCalled();
    expect(processChatAttachmentOriginal).toHaveBeenCalledTimes(1);
    Object.assign(dependencies.dialogue as object, { networkBinding: { session_id: "A", revision: 8 } });
    vi.mocked(processChatAttachmentOriginal).mockResolvedValueOnce({ ...job, job_id: "job-2", status: "ready", attachment_ref: "raw-a" });
    await view.retryComposerAttachment("original");
    expect(uploadChatAttachmentOriginal).toHaveBeenCalledTimes(1);
    expect(uploadChatAttachment).not.toHaveBeenCalled();
    expect(getChatAttachmentJob).not.toHaveBeenCalled();
    const requests = vi.mocked(processChatAttachmentOriginal).mock.calls;
    for (const call of requests) expect(call).toEqual(["raw-a", expect.objectContaining({ session_id: "A", expected_network_binding_revision: 7 }), expect.anything()]);
    expect(requests[0]?.[1].client_correlation_id).not.toBe(requests[1]?.[1].client_correlation_id);
    expect(view.composerAttachments.value[0]).toMatchObject({ status: "ready", attachmentRef: "raw-a", canReprocess: false });
  });

  it.each(["local", "ocr", "still-denied", "cancelled", "non-manager", "other-failure"])("authorizes OCR only after actual parser denial, bounded once: %s", async mode => {
    vi.mocked(processChatAttachmentOriginal).mockReset();
    (dependencies.auth as { hasCapability: (key: string) => boolean }).hasCapability =
      (key) => mode !== "non-manager" && key === "network.egress_grant.manage";
    Object.assign(dependencies.dialogue as object, { networkBinding: { session_id: "A", revision: 7 } });
    const source = {
      kind: "attachment" as const,
      source_id: "original:raw-a",
      version: `sha256:${"a".repeat(64)}`,
      content_hash: "a".repeat(64),
    };
    vi.mocked(networkGrantsApi.source).mockResolvedValue({
      schema_version: "network-grant-selection.v1",
      source,
    });
    vi.mocked(networkGrantsApi.recipients).mockResolvedValue({
      schema_version: "network-grant-selection.v1",
      model_access_release_id: "release-1",
      items: [{
        destination_id: "glm-current",
        destination_revision: 1,
        display_name: "智谱 AI",
        service_host: "open.bigmodel.cn",
        purposes: mode === "local" ? ["attachment_analysis"] : ["ocr", "attachment_analysis"],
      }],
    });
    vi.mocked(networkGrantsApi.list).mockResolvedValue({ items: [], next_cursor: null });
    vi.mocked(networkGrantsApi.create).mockResolvedValue({
      grant_id: "grant-1",
      source_kind: "attachment",
      source_id: source.source_id,
      source_version: source.version,
      content_hash: source.content_hash,
      destination_id: "glm-current",
      destination_revision: 1,
      purpose: "ocr",
      reason: "用户在对话中上传并确认用于文字识别",
      status: "ACTIVE",
      revision: 1,
      approved_by: "admin",
      approved_at: new Date().toISOString(),
    });
    const ready = {
      job_id: "job-1",
      session_id: "A",
      status: "ready",
      stage: "ready",
      progress: 100,
      attachment_ref: "raw-a",
      error_code: null,
    } as ChatAttachmentJobV1;
    const denied = { ...ready, status: "failed", stage: "failed", attachment_ref: null,
      error_code: "ATTACHMENT_SOURCE_AUTHORIZATION_REQUIRED" } as ChatAttachmentJobV1;
    vi.mocked(processChatAttachmentOriginal).mockResolvedValueOnce(mode === "local" ? ready : {
      ...denied, error_code: mode === "other-failure" ? "ATTACHMENT_PARSER_FAILED" : denied.error_code,
    });
    if (mode === "ocr" || mode === "still-denied") vi.mocked(processChatAttachmentOriginal)
      .mockResolvedValueOnce(mode === "ocr" ? { ...ready, job_id: "job-2" } : { ...denied, job_id: "job-2" });
    const view = workspace();
    view.composerAttachments.value = [{
      id: "original",
      originalRef: "raw-a",
      sessionId: "A",
      networkBindingRevision: 7,
      status: "error",
      canReprocess: true,
      name: "text-only.docx", contentType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    } as ChatAttachmentDraft];
    if (mode === "cancelled") vi.mocked(networkGrantsApi.create).mockImplementationOnce(async () => {
      view.removeComposerAttachment("original");
      return {} as never;
    });
    let releaseGrant: (() => void) | undefined;
    if (mode === "ocr") vi.mocked(networkGrantsApi.create).mockImplementationOnce(() => new Promise(resolve => {
      releaseGrant = () => resolve({} as never);
    }));
    const processing = view.retryComposerAttachment("original");
    if (mode === "ocr") {
      await vi.waitFor(() => expect(releaseGrant).toBeDefined());
      try {
        expect(view.composerAttachments.value[0]).toMatchObject({ status: "processing", canReprocess: false, error: undefined });
        await view.retryComposerAttachment("original");
        expect(processChatAttachmentOriginal).toHaveBeenCalledTimes(1);
      } finally { releaseGrant!(); }
    }
    await processing;

    const purposes = mode === "local" ? ["attachment_analysis"] : mode === "ocr" ? ["ocr", "attachment_analysis"]
      : ["still-denied", "cancelled"].includes(mode) ? ["ocr"] : [];
    expect(vi.mocked(networkGrantsApi.create).mock.calls.map(([value]) => value.purpose)).toEqual(purposes);
    expect(processChatAttachmentOriginal).toHaveBeenCalledTimes(["ocr", "still-denied"].includes(mode) ? 2 : 1);
    if (purposes.length) expect(vi.mocked(processChatAttachmentOriginal).mock.invocationCallOrder[0])
      .toBeLessThan(vi.mocked(networkGrantsApi.create).mock.invocationCallOrder[0]!);
    if (mode === "cancelled") expect(view.composerAttachments.value).toEqual([]);
    else expect(view.composerAttachments.value[0]).toMatchObject(["local", "ocr"].includes(mode)
      ? { status: "ready", attachmentRef: "raw-a" } : { status: "error", canReprocess: true });
  });

  it.each([false, true])("uses enterprise attachment preparation without grant requests (grant manager=%s)", async manager => {
    (dependencies.auth as { hasCapability: (key: string) => boolean }).hasCapability =
      key => manager && key === "network.egress_grant.manage";
    const recipient = { destination_id: "glm-current", destination_revision: 1,
      display_name: "智谱 AI", service_host: "cloud.example", purposes: ["ocr", "attachment_analysis"] };
    Object.assign(dependencies.dialogue as object, {
      networkState: "ready",
      networkBinding: { session_id: "A", revision: 7, answer_method: "cloud" },
      networkAvailability: {
        network_binding_revision: 7,
        methods: [{ answer_method: "cloud", available: true, recipients: [recipient] }],
        attachment_preauthorization: { schema_version: "attachment-model-preauthorization.v1",
          policy_hash: "a".repeat(64), recipients: [recipient] },
      },
    });
    vi.mocked(processChatAttachmentOriginal).mockResolvedValueOnce({ job_id: "job-1", session_id: "A",
      status: "ready", stage: "ready", progress: 100, attachment_ref: "raw-a", error_code: null } as ChatAttachmentJobV1);
    const view = workspace();
    view.composerAttachments.value = [{ id: "original", originalRef: "raw-a", sessionId: "A",
      networkBindingRevision: 7, status: "error", canReprocess: true } as ChatAttachmentDraft];
    await view.retryComposerAttachment("original");
    expect(processChatAttachmentOriginal).toHaveBeenCalledTimes(1);
    expect(view.composerAttachments.value[0]).toMatchObject({ status: "ready", attachmentRef: "raw-a" });
    expect(networkGrantsApi.source).not.toHaveBeenCalled();
    expect(networkGrantsApi.recipients).not.toHaveBeenCalled();
    expect(networkGrantsApi.list).not.toHaveBeenCalled();
    expect(networkGrantsApi.create).not.toHaveBeenCalled();
  });

  it("renews an expired attachment-analysis grant before sending", async () => {
    (dependencies.auth as { hasCapability: (key: string) => boolean }).hasCapability =
      (key) => key === "network.egress_grant.manage";
    const source = {
      kind: "attachment" as const,
      source_id: "original:raw-a",
      version: `sha256:${"a".repeat(64)}`,
      content_hash: "a".repeat(64),
    };
    vi.mocked(networkGrantsApi.source).mockResolvedValue({
      schema_version: "network-grant-selection.v1",
      source,
    });
    vi.mocked(networkGrantsApi.recipients).mockResolvedValue({
      schema_version: "network-grant-selection.v1",
      model_access_release_id: "release-1",
      items: [{
        destination_id: "glm-current",
        destination_revision: 1,
        display_name: "智谱 AI",
        service_host: "open.bigmodel.cn",
        purposes: ["attachment_analysis"],
      }],
    });
    vi.mocked(networkGrantsApi.list).mockResolvedValue({
      items: [{
        grant_id: "expired",
        source_kind: "attachment",
        source_id: source.source_id,
        source_version: source.version,
        content_hash: source.content_hash,
        destination_id: "glm-current",
        destination_revision: 1,
        purpose: "attachment_analysis",
        reason: "old",
        expires_at: "2020-01-01T00:00:00Z",
        status: "ACTIVE",
        revision: 1,
        approved_by: "admin",
        approved_at: "2020-01-01T00:00:00Z",
      }],
      next_cursor: null,
    });
    vi.mocked(networkGrantsApi.create).mockResolvedValue({} as never);
    dependencies.sendMessage.mockResolvedValueOnce(true);
    const view = workspace();
    view.composerAttachments.value = [{
      id: "original",
      name: "report.png",
      originalRef: "raw-a",
      attachmentRef: "raw-a",
      sessionId: "A",
      status: "ready",
    } as ChatAttachmentDraft];

    await view.submitWithAttachments({ message: "总结文件", attachmentRefs: ["raw-a"] });

    expect(networkGrantsApi.create).toHaveBeenCalledWith(
      expect.objectContaining({
        source_id: "original:raw-a",
        purpose: "attachment_analysis",
      }),
      expect.any(AbortSignal),
    );
    expect(dependencies.sendMessage).toHaveBeenCalledWith(
      "总结文件",
      ["raw-a"],
      undefined,
      false,
      undefined,
      undefined,
    );
    expect(vi.mocked(networkGrantsApi.create).mock.invocationCallOrder[0])
      .toBeLessThan(dependencies.sendMessage.mock.invocationCallOrder[0]);
  });

  it.each(["identity", "session"])("does not start processing after the %s changes during original upload", async (change) => {
    Object.assign(dependencies.dialogue as object, { networkBinding: { session_id: "A", revision: 1 } });
    const view = workspace();
    const draft = { id: "original", name: "a.txt", status: "uploading" } as ChatAttachmentDraft;
    view.composerAttachments.value = [draft];
    vi.mocked(getChatAttachmentCapability).mockResolvedValueOnce({ mode: "original_job_v1" });
    let resolve!: (result: never) => void;
    vi.mocked(uploadChatAttachmentOriginal).mockReturnValueOnce(new Promise((done) => { resolve = done; }));
    const upload = view.uploadAttachment("A", {} as File, draft);
    await nextTick();
    if (change === "identity") (dependencies.auth as { identityRevision: number }).identityRevision++;
    else (dependencies.sessions as { activeDialogueSessionId: string }).activeDialogueSessionId = "B";
    resolve({ attachment_ref: "raw-a", session_id: "A" } as never);
    await upload;
    expect(processChatAttachmentOriginal).not.toHaveBeenCalled();
    expect(view.composerAttachments.value).toEqual([]);
  });

  it("refreshes an existing original job without starting another processing request", async () => {
    const view = workspace();
    view.composerAttachments.value = [{ id: "original", originalRef: "raw-a", sessionId: "A", jobId: "job-a", status: "error", canRefreshJob: true } as ChatAttachmentDraft];
    vi.mocked(getChatAttachmentJob).mockResolvedValueOnce({ job_id: "job-a", status: "ready", attachment_ref: "raw-a" } as ChatAttachmentJobV1);
    await view.retryComposerAttachment("original");
    expect(getChatAttachmentJob).toHaveBeenCalledWith("A", "job-a", expect.anything());
    expect(processChatAttachmentOriginal).not.toHaveBeenCalled();
    expect(view.composerAttachments.value[0]).toMatchObject({ status: "ready", attachmentRef: "raw-a" });
  });

  it("keeps a rejected original processing request for manual retry without resending on conflict", async () => {
    const view = workspace();
    view.composerAttachments.value = [{ id: "original", originalRef: "raw-a", sessionId: "A", networkBindingRevision: 3, status: "error", canReprocess: true } as ChatAttachmentDraft];
    vi.mocked(processChatAttachmentOriginal).mockRejectedValueOnce(new Error("配置版本冲突"));
    await view.retryComposerAttachment("original");
    expect(processChatAttachmentOriginal).toHaveBeenCalledTimes(1);
    expect(view.composerAttachments.value[0]).toMatchObject({ status: "error", originalRef: "raw-a", canReprocess: true, error: "原件已保存，配置版本冲突" });
  });

  it("stops polling after three network failures and keeps a manual refresh path", async () => {
    vi.useFakeTimers();
    try {
      const view = workspace();
      view.composerAttachments.value = [
        {
          id: "draft-job",
          name: "report.pdf",
          size: 10,
          contentType: "application/pdf",
          status: "processing",
          progress: 99,
          sessionId: "A",
          jobId: "attjob-a",
        },
      ];
      vi.mocked(getChatAttachmentJob).mockRejectedValue(new Error("offline"));
      const initial = {
        schema_version: "chat-attachment-job.v1",
        job_id: "attjob-a",
        session_id: "A",
        status: "processing",
        stage: "parsing",
        progress: 60,
        attachment_ref: null,
        error_code: null,
        created_at: "2026-09-08T00:00:00Z",
        updated_at: "2026-09-08T00:00:01Z",
        expires_at: "2026-09-09T00:00:00Z",
      } satisfies ChatAttachmentJobV1;
      const polling = view.pollAttachmentJob(
        "A",
        "draft-job",
        initial,
        new AbortController(),
        () => true,
      );

      await vi.advanceTimersByTimeAsync(2250);
      await polling;

      expect(getChatAttachmentJob).toHaveBeenCalledTimes(3);
      expect(view.composerAttachments.value[0]).toMatchObject({
        status: "error",
        jobId: "attjob-a",
        canRefreshJob: true,
        error: "无法获取处理状态，请刷新重试",
      });
    } finally {
      vi.useRealTimers();
    }
  });

  it("best-effort cancels a manually removed processing job", () => {
    const view = workspace();
    view.composerAttachments.value = [
      {
        id: "draft-job",
        name: "report.pdf",
        size: 10,
        contentType: "application/pdf",
        status: "processing",
        progress: 99,
        sessionId: "A",
        jobId: "attjob-a",
      },
    ];

    view.removeComposerAttachment("draft-job");

    expect(view.composerAttachments.value).toEqual([]);
    expect(cancelChatAttachmentJob).toHaveBeenCalledWith("A", "attjob-a", undefined);
  });

  it("only stops local polling when the view unmounts", () => {
    const view = workspace();
    view.composerAttachments.value = [
      {
        id: "draft-job",
        name: "report.pdf",
        size: 10,
        contentType: "application/pdf",
        status: "processing",
        progress: 99,
        sessionId: "A",
        jobId: "attjob-a",
      },
    ];

    vi.mocked(onBeforeUnmount).mock.calls.forEach(([callback]) => callback());

    expect(view.composerAttachments.value).toEqual([]);
    expect(cancelChatAttachmentJob).not.toHaveBeenCalled();
  });
});
