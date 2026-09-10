import { effectScope, nextTick, onBeforeUnmount, reactive, type Ref } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ChatAttachmentDraft, ChatAttachmentJobV1 } from "@/types/chatAttachments";

const dependencies = vi.hoisted(() => ({
  auth: null as unknown,
  sessions: null as unknown,
  dialogue: null as unknown,
  sendMessage: vi.fn(),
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
vi.mock("@/api/chatAttachments", () => ({
  cancelChatAttachmentJob: vi.fn(),
  createChatAttachmentJob: vi.fn(),
  deleteChatAttachment: vi.fn(),
  fetchChatAttachment: vi.fn(),
  getChatAttachmentCapability: vi.fn(),
  getChatAttachmentJob: vi.fn(),
  listChatAttachments: vi.fn(),
  uploadChatAttachment: vi.fn(),
}));
vi.mock("@/api/business", () => ({ requestAnalyticsCapabilities: vi.fn() }));
vi.mock("@/composables/useResizableRail", () => ({
  useResizableRail: () => ({ railWidth: 196 }),
}));

import DialogueView from "./DialogueView.vue";
import {
  cancelChatAttachmentJob,
  getChatAttachmentJob,
  listChatAttachments,
  uploadChatAttachment,
} from "@/api/chatAttachments";

interface SetupBindings {
  draft: Ref<string>;
  composerAttachments: Ref<ChatAttachmentDraft[]>;
  sessionAttachments: Ref<unknown[]>;
  attachmentPreparationBusy: Ref<boolean>;
  loadSessionAttachments(sessionId: string): Promise<void>;
  handleFilesSelected(files: File[]): Promise<void>;
  removeComposerAttachment(attachmentId: string): void;
  pollAttachmentJob(
    sessionId: string,
    attachmentId: string,
    initial: ChatAttachmentJobV1,
    controller: AbortController,
    isCurrent: () => boolean,
  ): Promise<void>;
  submit(message: string): Promise<void>;
  reanalyzeAttachment(message: import("@/stores/chat").ChatMessage): Promise<void>;
  submitWithAttachments(payload: { message: string; attachmentRefs: string[] }): Promise<void>;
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
        setup(props: object, context: { expose: () => void }): SetupBindings;
      }
    ).setup({}, { expose: () => {} }),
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
      messages: [],
      inputLocked: false,
      isStreaming: false,
      historyLoadError: null,
      submissionError: null,
      routingPreference: "auto",
      selectSession: vi.fn(),
      sendMessage: dependencies.sendMessage,
    });
  });
  afterEach(() => {
    scopes.splice(0).forEach((scope) => scope.stop());
  });

  it("reanalyzes the full persisted input even when only one attachment has visible citations", async () => {
    const view = workspace();
    await view.reanalyzeAttachment({ id: "answer", role: "assistant", content: "result", citations: [],
      attachmentAnalysisRequest: { message: "compare originals", attachment_refs: ["att-a", "att-b"] },
      answerView: { schema_version: "answer-view-model.v1", citations: [] } as never,
    });
    expect(dependencies.sendMessage).toHaveBeenCalledWith("compare originals", ["att-a", "att-b"], undefined, true);
  });

  it.each([false, true])(
    "does not restore another session's rejected draft (attachments=%s)",
    async (withAttachments) => {
      const view = workspace();
      const pending = pendingSubmission();
      view.composerAttachments.value = [attachment()];
      const submission = withAttachments
        ? view.submitWithAttachments({ message: "private A prompt", attachmentRefs: ["A-ref"] })
        : view.submit("private A prompt");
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
        : view.submit("private A prompt");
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
    const submission = view.submit("private prompt");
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
