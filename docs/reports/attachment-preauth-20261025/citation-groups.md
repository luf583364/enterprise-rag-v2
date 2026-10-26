# Explicit map source groups

## Verified structural problem

`build_attachment_chunks` splits each source segment independently; `target_tokens`
does not aggregate short segments. The retained DOCX06 has 41 segments totaling
about 511 estimated tokens (median 13); XLSX06 has 61 table rows totaling about
2632 estimated tokens (median 37). Existing map-call grouping only controls the
input budget, leaving every tiny source as a separately selected reference.
This structure makes omissions possible; it does not prove every rejected claim
was caused by fragmentation. False classification or unsupported totals still
require independent rejection.

## Bounded implementation

Only the private proposer strategy changes. `_map_citation_groups` exposes exact,
same-source, same-version, consecutively ordered groups bounded by the actual
current map input and 256 original members. The model explicitly selects a presented G group or an
ungrouped E singleton. Group members retain complete original text and locations,
but have no separately selectable IDs in the map prompt. Both alias and canonical
spellings of hidden members are rejected; presented singletons retain canonical
compatibility with existing completion implementations.
The map restores selected groups to original canonical IDs and validates bounds,
scope and duplicates. Reduce and verification receive atomic IDs and original
texts. The one-to-one `EvidencePromptIds`, chunk manifests, retrieval, Evidence
DTOs, verifier and budgets are unchanged. Interpretations, including recommendations,
prefer existing full-text exact facts for each selected source. Long truncated
facts still require applicable findings; every premise and the full recommendation
remain independently verified. This corrects the local finding-only restriction,
not the generic premise-bound verification contract.

Actual map prompts include readable page/heading/sheet/row positions. Repeating
long internal locators made the saved 61-row XLSX prompt 8578 estimated tokens
and caused two map calls; those internal identities are retained in Evidence
and the verifier, but are not redundantly printed for the proposer. The final
previous optional-G implementation's saved XLSX Analysis input measured **6227**
tokens and **one** map (including the explicit cross-segment summary guidance). A sizing-only
projection of the retained DOCX parsed manifest (original text/locators, synthetic
Evidence IDs) measures **3022** tokens, **one** map and one selectable source group.
These are deterministic sizing checks, not model runs or runtime latency claims.

## Group-only and complete-fact binding correction

The later explicitly authorized capture
`logs/attachment-capture-20261026T012444Z` showed all 11 candidates choosing only
atomic E references despite available G groups. Its conclusion selected three
identity/title rows while describing the whole table; overview omitted its
identity row, and actions omitted their named audience's source. One action had
all finding premises verified but still failed `ANALYSIS_PREMISE_EVIDENCE_MISMATCH`
after those findings' support narrowed. These are distinct from the earlier
`003451Z` run; neither is presented as the uncaptured xlsx07 candidate payload.

The current map presents only G context units and ungrouped E singletons, with
each selected G expanded deterministically before formal candidate validation.
No unselected source is added. Complete exact facts now bind action source
context independently of displayed findings; unsupported audiences, changed
conditions and invented completion assertions still reach independent semantic
verification and are excluded on rejection. Existing long-source, scope,
cross-file and tampering rejection boundaries remain intact.

- `group-only-red.xml`: four failing synthetic cases before the fix, including
  the actual recommendation premise-evidence mismatch pattern.
- `group-only-regression.xml` and `group-only-regression-02.xml`: retained
  intermediate failures while adapting obsolete prompt expectations and preserving
  singleton canonical compatibility. Production scope was not widened to grouped
  hidden members to satisfy those fixtures.
- `group-only-joint.xml`: **148 passed** across six affected test files, covering
  explicit-only references, original text/locator retention, actual two-map scope,
  exact action premises, unsupported typed body/audience, long-source rejection,
  independent semantic verification, and adjacent document/Delivery behavior.
- Scoped Ruff and `git diff --check` pass. Generic verifier and formal DTO files
  were not changed in this correction. No real model call or shared reload was
  performed by this implementation task.
- `group-only-sizing.json`: complete saved XLSX prompt **5847 tokens, one map**;
  saved DOCX manifest with synthetic Evidence IDs **2752 tokens, one map**.
  All 61 XLSX sources supplied to each retained candidate give a maximum verifier
  prompt of **5536 tokens**. These remain below the existing 8000-token bounds;
  original documents were only read, no file regeneration or model invocation.

Real model selection, content correctness and shared-process activation remain
the parent's separate authorized browser acceptance; these offline results alone
do not establish successful full delivery.

## Current-map context boundary correction

The later authorized diagnostic `logs/attachment-capture-20261026T022844Z`
contained one map with two source groups: G1 covered 46 rows and G47 covered 15.
The parser's 2000-token chunk target was being reused as an unnecessary private
context-group cutoff. Candidates now explicitly selected groups, but conclusions
selected only the first group while describing the whole table, and actions
selected only the later group without the earlier identity context. Its seven
semantic rejections and one verifier response-format failure are retained; this
grouping correction does not prove that every rejected assertion was valid.

The strategy now removes only the second, local token cutoff. A group remains
bounded by its actual map input and 256 original members, with the same file,
version, table/page/heading and consecutive-order checks. Original chunks and
manifests are unchanged. Complete map input limits, explicit selection, reference
validation and independent semantic verification remain mandatory.

- `map-context-red.xml`: the same-map 61-row context case fails before the fix;
  the 256-member boundary already passes.
- `map-context-joint.xml`: 150 affected-module cases pass after the change.
- `map-context-sizing.json`: the saved diagnostic's 61 rows now form one G1 in
  one map, **5838 tokens**. The retained 41-part DOCX manifest projected with
  synthetic Evidence IDs and its saved actual browser query forms one G1 in one
  map, **2772 tokens**. This supersedes earlier proposal-sizing figures for the
  current private prompt representation. No model call or document regeneration
  occurred in these sizing checks.

The duplicate verifier ID is a distinct response-format issue handled by the
independent review task; this change neither relaxes its validation nor changes
the common verifier.

Final coordinated freeze: `attachment-final-context-verifier-joint.xml` has
**169 passed**, including the verifier's private duplicate-ID normalization,
trusted original-source ordering, and targeted-retrieval compatibility. Proposer
guidance now also distinguishes a source role from new decision authority and
unverified guarantees/ratings; typed negative candidates still receive independent
rejection. `attachment-final-context-sizing.json` uses both saved real Analysis
inputs: XLSX 61 sources, one map/group, **5974** map tokens and **5510** worst-case
verifier tokens; DOCX 41 sources, one map/group, **2907** and **2305** respectively.
These final figures supersede earlier private-prompt sizing; no model calls were
made for this regression or sizing run.

## Evidence and limits

- `citation-groups-red.xml`: two expected failures establishing missing group
  exposure/expansion; atomic single-source selection already passed.
- `citation-groups-regression.xml`: initial expanded suite includes a failed
  61-row fixture whose inherited 32-claim budget could not hold 61 exact coverage
  facts. The fixture budget was corrected; production limits were not changed.
- `citation-groups-final.xml`: final affected-module regression, including source
  boundaries, unknown/gapped order, collisions, explicit-only expansion,
  cross-map/overlap/duplicate rejection, maximum-reference validation, atomic
  downstream input and complete-prompt budgeting.
- `citation-groups-joint-final.xml`: latest joint regression after the additional
  actual two-map scope test, G-context clarification and adjacent verifier prompt
  locator compaction. This supersedes earlier runs for final source validation;
  counts from separate runs must not be added.
- Scoped Ruff and diff-check pass. No real model call or service reload was made
  for this implementation. Real document quality and timing require subsequent
  authorized runtime verification; grouping is not evidence of correctness.
