# Agent full acceptance — run02

Owner request: freeze the current version; improve the previous testing defects;
research mainstream Agent evaluation methods; verify every exposed capability with
three distinct questions/scenarios, from employee authorization to final conversation.
File egress and the permissions necessary for this acceptance are now authorized.
Budget confirmation: retain existing budgets, first complete three cases per capability.

Scope: preserve current product implementation in a hashed snapshot, use a separately
launched instance and cloned state for accounts/grants/publications/fault injection.
Use published model destinations and governed calls. Do not bypass authorization,
evidence verification, or per-call limits; no unbounded retries or live notifications.
Test-fixture corrections are authorized. Product defects are recorded against the
frozen version, not silently patched mid-acceptance. Shared service stays available.

1. IN PROGRESS: freeze source/config/state and dependencies; identify exposed capabilities.
2. IN PROGRESS: primary-source evaluation research; three questions and expected results per capability.
3. PENDING: repair test fixtures in isolated test overlay; launch frozen browser/API instance.
4. PENDING: employee authorization, resources, real-model conversation and all supported capabilities.
5. PENDING: validate answers, traces, citations, artifacts/all pages, persisted history and failure states.
6. PENDING: consolidated results, defects, coverage gaps, call accounting and cleanup/rollback record.

Every result separates real employee flow, API-only, isolated mechanism, and not tested.
Three questions are coverage samples, not a statistical reliability guarantee. Preserve
first attempts and failures. Retry only after a new diagnosis, as a separately counted trial.

## Known setup issues
- BrowserAct is installed (1.4.2), but workflow loading failed because its log directory
  E:/Tools/browseract-data is outside the writable scope; its error handler also raised
  UnboundLocalError. Investigate bounded tool setup; existing local Playwright is a fallback.
- Initial broad command output was truncated. Use bounded reads and persist exact manifests.
