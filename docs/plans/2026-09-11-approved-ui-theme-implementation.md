# Approved UI Theme Implementation Plan

> Execution: Codex in the current shared workspace; the user explicitly approved implementation. Do not create a separate task, reset the dirty checkout, switch branches, or commit unrelated changes. The referenced superpowers execution skills are not installed; use the available Code workflow and bounded parallel agents.

**Goal:** Implement the approved four-theme visual design while retaining existing navigation, permissions, data flows, and knowledge-space cards.

**Architecture:** Frontend-only theme tokens and one shared accessible picker; page templates consume existing stores and components. No API/DTO/backend runtime capability, feature flag, or data-access change is needed. Primary/secondary navigation hierarchy, dimensions, expansion/collapse behavior, and route bindings are invariant.

**Tech Stack:** Existing Vue 3, TypeScript, Pinia, CSS variables, Vitest, Playwright.

## Approved boundaries

- Latest user instruction supersedes mockup menu geometry: retain actual first- and second-level menus. Change content visuals only.
- Original palette remains default; add slate/white, apricot/slate, violet/ivory. Picker visible at login and in shared topbar. Persist only this browser preference, not account data.
- Preserve LoginView background elements and exact animation parameters. Add only low-amplitude slow orbit drift / dot breathing to existing workspace background, honoring reduced motion.
- Use existing knowledge-space card overview; no new library rail or overview file table. Existing click-through detail and upload pipeline remain.
- Approved mockups are visual references, not assets or sources for facts. Do not insert example credentials, people, counts, claims, or citations.
- Current branch has unrelated authorization/attachment fixes. Inspect current content before patching; preserve existing modifications.
- Owner update during implementation: desktop-only product; do not expand mobile adaptation. Verify 1440 / 1920 / 2560 / 3840 desktop widths. Retain existing narrow-window fallback without making mobile a release gate.

## Task 1: Shared theme foundation (parallel A)

Files: apps/web/src/styles/tokens.css, new themes.css, new composables/useColorTheme.ts and tests, new components/ui/ThemePicker.vue and tests, apps/web/src/main.ts.

1. Add tests for default-original, persisted selection, invalid/storage failure fallback and no-reload switching.
2. Implement one typed four-theme registry, shared reactive preference, root attribute, startup initialization.
3. Extend existing semantic tokens, preserving original color values; add on-brand text contrast and display-font roles. No navigation geometry changes.
4. Implement accessible labelled picker with swatches, selected indication, keyboard/escape/outside-close and focus restoration.
5. Run new tests and lint only owned files. Share interfaces with root before integration.

## Task 2: Home and knowledge content (parallel B)

Files: apps/web/src/views/HomeView.vue and HomeView.test.ts; KnowledgeView.vue and relevant tests.

1. Preserve real capability gates and independent authorized catalog/runtime data loads.
2. Implement editorial homepage with rounded question composer, recent work, and authorized knowledge index. Retain safe access to existing attachment workflow; do not add a second upload pipeline.
3. Restyle knowledge cards according to 04-knowledge-spaces-v2.png, preserving admin/read-only differences and original card-to-detail behavior.
4. Replace page-local theme colors with shared roles; no fabricated data or extra library sidebar.
5. Run HomeView/KnowledgeView regression tests and lint changed files.

## Task 3: Console content (parallel C)

Files: apps/web/src/modules/console/styles/console.css, content components/pages for overview and user management as necessary.

1. Preserve menus entirely; do not modify navigation registry or ConsoleLayout menu responsibilities.
2. Harmonize content headers, toolbars, metrics, charts and tables using existing data/field definitions.
3. Keep row action authorization, safe error/empty/loading states and real chart option data.
4. Test relevant console pages and inspect scoped diffs.

## Task 4: Root integration and login/conversation visuals

Files: AppShell.vue, LoginView.vue/tests, ChangePasswordView.vue if needed for shared appearance, dialogue/composer/message surface styles only where necessary.

1. Add shared ThemePicker at topbar/auth entry without changing menu geometry.
2. Restyle login typography and icon-index/form, preserving submit validation, autofocus, autocomplete, password visibility, error and redirects.
3. Preserve original login decoration; implement mild workspace motion with reduced-motion and no interactive-element movement.
4. Make conversation/upload/read surfaces consume theme roles; preserve live SSE/Delivery contracts and stores.

## Task 5: Verify and hand off

1. Run affected Vitest tests; run npm.cmd test from apps/web where feasible, npm.cmd run build, and scoped eslint.
2. Use local browser diagnostics/Playwright with explicit fixtures for screenshots at 1440/1680/1920/2560/3840 desktop widths. Clearly label fixtures; do not treat mocks as real runtime proof. No mobile acceptance gate per the latest owner instruction.
3. Verify theme persistence, login states, menu layout invariants, knowledge cards, upload input visibility and no interruption during theme switching. Check reduced-motion and contrast.
4. Document exact changes, tests, pre-existing failures, limitations and rollback to original palette. No broad reset, deployment, or commit.

## Progress

- [x] User approval and boundaries recorded; current dirty branch inspected.
- [x] Shared theme foundation.
- [x] Home and knowledge content.
- [x] Console content.
- [x] Root integration / login / conversation / motion.
- [x] Tests, browser checks, delivery documentation. Build passes; desktop browser checks 39/39; full Vitest 687/689 with exactly the 2 baseline TracesPage.accounts failures unchanged. Details: docs/design/2026-09-11-desktop-theme-implementation.md.
