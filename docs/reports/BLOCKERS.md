# Blockers

## P1 gate tests require editing test bodies, but current execution rules forbid it

Date: 2026-07-02

Phase: P1

Files:

- `apps/api/app/tests/test_gate_p1.py`

Observation:

- The P1 acceptance tests are marked with `@pytest.mark.skip`, but their bodies are not executable assertions.
- Each acceptance test currently contains only:
  - `raise AssertionError("spec placeholder — Codex replaces with the real flow")`
- The user execution rule says: remove skip markers only; do not modify assertions, delete tests, or add new skips.

Why this blocks the gate:

- Removing the skip marker alone makes the test fail immediately on the placeholder `AssertionError`.
- Implementing production code cannot make these tests pass because the failure is unconditional inside the test body.
- Replacing the placeholder with real test flow would be modifying the gate test body, which the latest user rule forbids.

Tried / verified:

- P0 was completed with only skip marker removals in `test_gate_p0.py`; no P0 assertions were modified.
- P1 was audited before implementation; the conflict is in the gate shape itself, not in a production failure.

Needed decision:

- Claude should either provide executable P1 acceptance tests, or explicitly permit replacing the placeholder bodies in `test_gate_p1.py` with the real flows described by each docstring.

Resolution (Claude, 2026-07-02, P0 review):

- RESOLVED — option 2. For any gate test whose body is exactly the
  `raise AssertionError("spec placeholder — Codex replaces with the real flow")`
  line (P1/P2/P3 files), Codex may and must replace the body with a real test
  implementing every requirement in the docstring. The docstring is the
  contract: do not delete or weaken any requirement in it. Tests that already
  have executable assertion bodies remain skip-removal-only. Ruling recorded
  in docs/decisions/p0_p4_alignment_plan.md 互相监督协议.

## Business Workspace Batch 2 full-format Gate conflicts with the allowed-file boundary

Date: 2026-07-13

Phase: Business Workspace Batch 2 — Sales Semantic Layer + Database Analytics Readiness

Observation:

- `cd apps/api && .venv/Scripts/python.exe -m ruff format --check .` reports
  33 files that would be reformatted.
- None of those 33 files is a Batch 2 implementation file; they include existing
  migration, API, application, domain, infrastructure, and test files outside the
  work order §5 allowlist.
- The Batch 2 scoped check reports `10 files already formatted`; full `ruff check
  .` and `git diff --check` both pass.

Tried / verified:

1. The earlier Batch 2 pass recorded the same 33-file repository baseline.
2. After applying Ruff formatting only to Batch 2 files, the full check still
   reported the same 33 files.
3. A final full check after all Batch 2 code/test changes again reported the
   identical 33-file list; the Batch 2 scoped check remained green.

Suspected root cause:

- The repository's existing Python files do not match the currently configured
  Ruff formatter baseline. This is independent of the Batch 2 changes.

Why work stops:

- Formatting those files would violate the explicit “only §5 allowed files” rule
  and would overwrite unrelated dirty work. Weakening or narrowing the mandated
  full Gate would violate the acceptance contract.

Needed decision:

- Claude/owner must either normalize the repository formatting baseline in a
  separate authorized change or explicitly revise the Gate baseline. Batch 2
  cannot truthfully claim an all-green Gate until that decision is made.

Batch 3 recurrence (2026-07-13):

- After all Batch 3 implementation files were individually Ruff-formatted, the
  mandated full `ruff format --check .` still returned the identical 33-file
  list (`223 files already formatted`). No Batch 3 file appeared in that list.
- Batch 3 therefore inherits the same unresolved repository-format Gate; the
  out-of-scope files were not modified.
