# Per-claim reference guidance repair

This is a bounded private prompt repair inside the existing attachment Analysis strategy. It changes no DTO, verifier, authorization, model purpose, repair count, or call/output/time budget. No model request or service reload was performed for this repair.

## Observed failure

The authorized local diagnostic in `logs/attachment-capture-20261026T003451Z/` belongs to request `6d59fd38-5758-4b25-8c0c-b234e9274f14`, not the earlier XLSX05 request. `proposal.json`, `verification.json`, and numbered completion input/output files are the private original evidence; user document contents are not copied into regression fixtures.

| Candidate | Actual verification | Source-reference defect |
| --- | --- | --- |
| `attachment-semantic-claim-9f0de4a9a352037c2377ee28` (conclusion) | `ATTACHMENT_SEMANTIC_NOT_ENTAILED` | Only the title was cited, while the conclusion stated body-level facts. |
| `attachment-semantic-claim-f107eace2daa3ca8164c5ecf` (overview) | `ATTACHMENT_SEMANTIC_NOT_ENTAILED` | Early fragments did not establish claims about later parts of the file. |
| `attachment-semantic-claim-4076889e6269bdc3918d3598` (finding) | `ATTACHMENT_SEMANTIC_NOT_ENTAILED` | The multi-period statement omitted the relevant period and defining header support. |

Independent review also found accepted statements needing caution: an audience example biased the candidate toward an unsupported personnel role, and a thematic synthesis merged differing source classifications. Those were **not** recorded as rejected by the model verifier. The repair removes the fixed personnel example and instructs preservation of row classifications; it does not establish that future real outputs will comply or that all semantic false positives are solved.

## Minimal change and coverage

`_CLAIM_REFERENCE_RULES` is shared by map, reduce and schema-repair prompts, for both typed-document and compatibility narrative candidates. It states that independent verification sees only each claim's selected sources, requires body evidence for summaries, preserves distinct periods and their header units, and uses a small generic title/header/quarter/year example. Schema repair explicitly cannot invent or expand missing IDs. Existing invalid-JSON retry reuses the original prompt and therefore receives the same guidance without adding a call. Existing grouping and input-budget checks count the added prompt text.

The document rules use actual evidence-supported audiences and retain limitations for erroneous/ambiguous table values instead of inferring totals or completion levels. Ordinary overview/core-findings requests explicitly summarize themes without enumerating every row; explicit complete checklists/item-by-item reviews retain their details. Source text, schema ceilings and budgets are unchanged. No source ID is added mechanically by server code.

Regression evidence:

- `claim-reference-guidance-red.xml`: 6 expected prompt-boundary failures and 4 already-passing selected-source boundary cases.
- `claim-reference-guidance-green.xml`: 110 nodes across five affected test files passed, no skips/errors. This single run includes the 10 new generic cases; counts are not added across runs.
- `claim-reference-guidance-final.xml`: final thematic-granularity wording and the latest adjacent verifier tests passed, 113 nodes across the same five files. This is the final run, not 113 additional cases.
- The four behavioral cases send a title-only versus correctly selected header/period bundle through the actual verifier, for both conclusion and finding. A synthetic completion inspects the actual input and responds deterministically. They prove missing same-file evidence is not silently injected; they do not measure real-model accuracy.
- Scoped Ruff passed. The initial sandbox invocation failed before collection because its temporary directory was inaccessible; the isolated local test invocation used the existing repository temporary directory.

Real-model verification of the revised prompt remains pending. The private captured diagnostic predates this prompt change.
