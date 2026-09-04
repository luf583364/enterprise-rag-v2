# Session Attachment Library Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a secure, session-scoped attachment drawer with list, download, delete, and conversation-delete cleanup.

**Architecture:** Extend the existing `FF_V2_CHAT_ATTACHMENTS_V1` boundary and filesystem attachment store. The API resolves every operation through the authenticated actor and requested session; the Vue dialogue page consumes safe metadata and never infers knowledge-base membership.

**Tech Stack:** FastAPI, Pydantic v2, Python filesystem storage, Vue 3, TypeScript, Pinia/Vitest.

---

### Task 1: Backend attachment management contract

**Files:**
- Modify: `apps/api/app/domain/context/chat_attachment.py`
- Modify: `apps/api/app/infrastructure/storage/chat_attachment_store.py`
- Modify: `apps/api/app/schemas/chat_attachments.py`
- Modify: `apps/api/app/api/chat_attachments.py`
- Test: `apps/api/app/tests/test_chat_attachments_v1.py`

1. Add failing tests for actor/session-scoped list, download, delete, and foreign-owner denial.
2. Run the focused backend test and verify the new cases fail.
3. Add store operations and safe response/download routes.
4. Run the focused backend test and verify it passes.

### Task 2: Conversation deletion cleanup

**Files:**
- Modify: `apps/api/app/domain/context/chat_attachment.py`
- Modify: `apps/api/app/api/sessions.py`
- Test: `apps/api/app/tests/test_chat_attachments_v1.py`

1. Add a failing test proving owned session deletion removes only that session's attachments.
2. Wire cleanup after successful session deletion without broadening access.
3. Run the focused backend tests.

### Task 3: Frontend attachment drawer

**Files:**
- Modify: `apps/web/src/types/chatAttachments.ts`
- Modify: `apps/web/src/api/chatAttachments.ts`
- Create: `apps/web/src/components/dialogue/SessionAttachmentDrawer.vue`
- Modify: `apps/web/src/views/DialogueView.vue`
- Test: `apps/web/src/components/dialogue/SessionAttachmentDrawer.test.ts`
- Test: `apps/web/src/views/DialogueView.test.ts`

1. Add failing tests for loading, empty, error, download, delete-confirmation, and keyboard-visible controls.
2. Add typed list/delete/download client methods.
3. Implement the contextual entry and drawer using existing design tokens.
4. Refresh the count after uploads and deletions.
5. Run focused frontend tests.

### Task 4: Documentation and verification

**Files:**
- Modify: `docs/api/chat_attachments_v1.md`
- Modify: `docs/architecture/system_operating_guide.md`
- Modify: `.planning/2026-09-03-session-attachment-library/*`

1. Document endpoint semantics, ownership checks, lifecycle, and rollback behavior.
2. Run focused backend tests, focused frontend tests, frontend production build, and `git diff --check` on touched files.
3. Record results and mark all plan phases complete.
