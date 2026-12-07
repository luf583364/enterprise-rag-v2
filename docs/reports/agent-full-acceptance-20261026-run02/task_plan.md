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

1. DONE: freeze source/config/state and dependencies; identify exposed capabilities.
2. DONE: primary-source evaluation research; 29 capabilities, three scenarios each.
3. DONE: four fixture corrections; isolated browser/API runtime; omitted existing assets restored by hash.
4. DONE WITH RECORDED GAPS: real authorization, resources, model/file/business flows; unavailable prerequisites explicitly blocked.
5. DONE WITH RECORDED GAPS: 87 adjudicated cases; 35 PASS, 28 FAIL, 14 BLOCKED, 10 PARTIAL. No blocked or partial case counted as passed.
6. DONE: RESULTS / CASE_DETAILS / BUGS / OPEN_ITEMS, call observations, exact config rollback, draft archival and owned process cleanup.

Every result separates real employee flow, API-only, isolated mechanism, and not tested.
Three questions are coverage samples, not a statistical reliability guarantee. Preserve
first attempts and failures. Retry only after a new diagnosis, as a separately counted trial.

## Known setup issues
- BrowserAct is installed (1.4.2), but workflow loading failed because its log directory
  E:/Tools/browseract-data is outside the writable scope; its error handler also raised
  UnboundLocalError. Investigate bounded tool setup; existing local Playwright is a fallback.
- Initial broad command output was truncated. Use bounded reads and persist exact manifests.
