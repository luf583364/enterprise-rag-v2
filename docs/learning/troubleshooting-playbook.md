## 2026-07-03 Gate placeholder tests cannot be fixed by removing skip only

- Observation: some skipped phase-gate tests contained only `raise AssertionError("spec placeholder ...")`; removing skip alone makes them fail immediately.
- Root cause: gate files mix contract pins and acceptance specs. A pure placeholder body is not an executable assertion.
- Fix: apply the 2026-07-02 ruling: replace pure placeholder bodies with real flows implementing the docstring; for contract pins with executable assertions, only remove skip and do not edit assertions.
- Verification: P1-P4, P7, and P8 gates reached zero fail; the ruling is recorded in `docs/reports/BLOCKERS.md`.
- Next check first: classify each skipped test as "pure placeholder body" or "executable contract pin" before editing.
- Related: `docs/reports/BLOCKERS.md` / `apps/api/app/tests/test_gate_p*.py`

## 2026-07-03 Windows console CJK JSON body can break curl parsing

- Observation: `curl -d '...'` with Chinese JSON body returned a body parsing error, while ASCII payloads on the same endpoint worked.
- Root cause: Git-Bash/Windows console argument encoding, not FastAPI business logic.
- Fix: write the JSON body to a file and send it with `curl --data-binary @file.json`.
- Verification: P1 manual validation completed CJK payload requests using this method.
- Next check first: when only Chinese request bodies fail on Windows, retry with `--data-binary @file.json` before debugging backend parsing.
- Related: `docs/reports/p1_report.md`
