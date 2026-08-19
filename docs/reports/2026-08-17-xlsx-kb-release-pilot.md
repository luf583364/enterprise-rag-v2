# xlsx knowledge-base Release pilot (2026-08-17)

## Current checkpoint

Status: `BATCH_2_COMPLETE_ACTIVE_AND_RESTART_VALIDATED`.

This Batch 2 pilot is running only in the isolated verification profile
`kb-release-xlsx-pilot-20260817`. The default application database, default raw
document root, default Revision-blob root, and default candidate-artifact root
are not write targets. The approved baseline was applied and replayed, the
Owner-approved ProfileVersion and its single-member ProfileIndex were built,
and a candidate Release passed the immutable-artifact Validator. On
2026-08-18 the Owner explicitly approved activation. The Release was activated
with compare-and-swap, the isolated API was restarted, and the same immutable
artifacts passed validation again in the new process.

## Restore and isolation preflight

| Check | Result |
| --- | --- |
| Source restore point | `kb-release-pre-0026-20260817-101905` |
| Source database SHA-256 | `2DED2017D30A13DFE9D85791E54FC5CEC6A86652398F615503FFB615B6252752` |
| Source schema | `20260815_0025` |
| Clone upgrade | `20260815_0025 -> 20260816_0026` |
| Clone schema | `20260816_0026 (head)` |
| Clone database SHA-256 after upgrade | `1FEB2D7FDBAAAFCA34236E91E5125AC8635ED66A2AA188C175168B3FC2C98A54` |
| SQLite integrity check | `ok` |
| SQLite foreign-key violations | `0` |
| Alembic check | no pending upgrade operations |
| Raw restore | exact match, 107 files / 155,711,626 bytes |
| Raw verification algorithm | `sorted-relative-path-nul-size-nul-sha256-newline-v1` |
| Raw verification SHA-256 | `ee451b3b717355d2531ec88dea7a61e743429086bf8f79f3cd80cf0f08918eeb` |
| Default database SHA-256 after clone validation | `58664674E49F2613D167AE3511EABF3505245769A534EEDCD1B6114B15CA04CA` (unchanged from Batch 0) |

The isolated runtime is a physical application-code snapshot with its own
`data/` tree. This is required because the baseline and Release builders derive
raw, Revision, candidate-index, and ProfileIndex roots from the application
location; changing only `DATABASE_URL` would not isolate those artifacts.

## Baseline validate result

The isolated 0026 clone passed 16 independent plan checks:

- `xlsx` is active, `migration_state=legacy`, not emergency-disabled, with no
  active Release and `row_version=0`.
- The complete job set is exactly one `ready` and enabled job.
- The complete raw set is exactly one file.
- The plan's job/document binding, media type, byte length, recorded content
  hash, actual byte SHA-256, and timezone-aware source timestamp all match.
- There are zero existing `xlsx` Release rows and zero ActivationEvents.
- The plan envelope, canonical semantic hash, and deterministic IDs validate.

No customer display name or document content is reproduced in this report.

| Logical field | Value |
| --- | --- |
| Baseline plan hash | `004a24d1bf0f2232274f77e8adb06109ddb4120b60e2dd7b5261152146258665` |
| Plan file SHA-256 | `37C05EA290C6FFFA6F75124A2CB81C11F205917D19ECAA3B5DFA27471C1AD164` |
| Expected KB row version | `0` |
| Document count | `1` |
| Document ID | `69052861e7f844b1aa48b2343d4e4822` |
| Job ID | `7aa6ff635ea14a9684e9510b1760c923` |
| Revision ID | `baseline-revision-9f305f1f998d5430a65689c9eb0d4ad5f5bce9a809b7e1c6` |
| Content hash | `c1a33ac09e3e686469f80ffbd93d3719c3275d78bb4b8ca813adc7f872343ce1` |
| Byte size | `22691` |
| Media type | `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` |
| Proposed ContentVersion ID | `baseline-content-004a24d1bf0f2232274f77e8adb06109ddb4120b60e2dd7b` |

## Owner gate

The Owner approved exact plan hash
`004a24d1bf0f2232274f77e8adb06109ddb4120b60e2dd7b5261152146258665`.
Immediately before applying, the operator rechecked the clone schema, default
database hash, plan-file hash, KB row version, complete job/raw sets, and actual
raw SHA-256. No drift was found.

The Owner subsequently approved the safe Profile Draft semantics derived from
the supplied workbook's field structure. The profile contains no copied
customer names, prices, amounts, tokens, physical paths, collections, or
backend references.

## Baseline apply and replay result

- The first apply created exactly one Document, one immutable Revision 1, one
  ready ContentVersion 1, and one manifest item.
- The second apply of the same approved plan returned the same ContentVersion;
  no duplicate row or blob was created.
- Revision and ContentVersion retention deadlines are at least 360 days after
  creation.
- The isolated Revision blob is exactly 22,691 bytes and its byte SHA-256 is
  `c1a33ac09e3e686469f80ffbd93d3719c3275d78bb4b8ca813adc7f872343ce1`.
- Content manifest hash:
  `28af7be52dff75fc9672f1fa7f4d18b1a8ac03cc83f1d0369331799a4fe9937c`.
- The legacy index row count, total legacy vector row count, `xlsx` legacy
  TableFact count, and ingestion-job count exactly match the source backup.
- KB migration state remains `legacy`; active Release remains null; row version
  remains 0; ActivationEvent count remains 0.
- The default database SHA-256 remains the Batch 0 value.

## Approved Profile and candidate indexes

The approved profile is named `采购款知识库`. Its description, routing terms,
business domains, and entity types describe purchase-payment, purchase/sales,
contract/document, shipment, and settlement questions without reproducing
customer records or transaction values.

| Logical object | Result |
| --- | --- |
| Profile Draft ID | `profile-draft-86611267e16141719118eceef1c9ac60` |
| Approved Draft hash | `1d147b7468b1f0117202563dd54d33908130b8c1d308756877af6ad2157b11b6f` |
| ProfileVersion ID | `profile-version-ed4e671be9e94a91a757b740a9a76a91` |
| ProfileVersion number | `1` |
| DocumentIndexVersion ID | `document-index-462883f183144a44bf2eaf592aad9f54` |
| Document index status | `ready`; 91 chunks, 91 embedded, 0 unknown documents, 1/1 document smoke |
| TableFactIndexVersion ID | `table-fact-index-90def7d70bd44b2f83a6e800160a9460` |
| Table-fact index status | `ready`; 0 facts, 0 unknown documents |
| ProfileIndexVersion ID | `profile-index-3fd2a90e4ab24b11bca605704705211b` |
| Profile index status | `ready`; exact single member |

The first candidate-index attempt was made from a network-restricted process.
A fixed non-customer embedding probe reproduced the same socket denial. That
attempt therefore committed one immutable failed document/table candidate pair
with the safe failure code `DOCUMENT_INDEX_INGESTION_FAILED`, no ready artifact,
and no pointer change. After an explicitly approved network-enabled restart of
the same isolated profile, the fixed probe passed and a new candidate pair
completed successfully. The failed pair remains auditable and was not reused.

The current ProfileIndex is an immutable member/hash/fingerprint descriptor.
It proves approved-profile membership and restart-safe integrity; it is not yet
the semantic profile-vector index planned for the later routing batch.

## Candidate Release and Validator

| Logical field | Value |
| --- | --- |
| Release ID | `release-bb994b1dde8e48a8a831d9c63f48368b` |
| Release number | `1` |
| Release status | `ready` |
| Validator result | `valid`; no reason code |

The Release binds exactly the approved ContentVersion, ready document index,
ready zero-fact TableFact index, approved ProfileVersion, and exact
single-member ProfileIndex listed above. Before activation, the isolated KB
was rechecked as `migration_state=legacy`, with a null active pointer,
`row_version=0`, and zero ActivationEvents.

## Owner-approved activation and restart verification

Immediately before activation, the new authenticated operator session reran
the complete Release Validator. It returned `valid` with no reason code. The
single authorized CAS then produced:

| Activation field | Value |
| --- | --- |
| ActivationEvent ID | `3d97655b319640359fee9413925d1233` |
| Action | `activate` |
| Previous Release | null |
| Activated Release | `release-bb994b1dde8e48a8a831d9c63f48368b` |
| Expected row version | `0` |
| Resulting row version | `1` |

After the API process was stopped and started again from the same physical
isolated application snapshot:

- the Validator reopened the versioned document artifact, zero-fact table
  artifact, approved ProfileVersion, and single-member ProfileIndex and again
  returned `valid`;
- the authenticated Release history API returned exactly one ready Release;
- the authenticated ActivationEvent API returned exactly the one event above;
- the database authority row was `migration_state=release_v1`, with the active
  pointer equal to the approved Release and `row_version=1`;
- `integrity_check=ok` and the foreign-key violation count remained zero;
- the post-activation isolated database SHA-256 was
  `168236A03FE387374D3F87C52F2AB9A0556328CE904C8DA0BB266744C73220B3`;
- the default database SHA-256 remained
  `58664674E49F2613D167AE3511EABF3505245769A534EEDCD1B6114B15CA04CA`.

The temporary operator session was revoked, sensitive process environment
variables were cleared, and all pilot API listeners were stopped. No default
Feature Flag was changed and no production/default traffic was connected.

## Batch boundary

Batch 2 is complete. Batch 3 scoped live-query, request pinning, revocation,
rollback rehearsal, and flag rollback acceptance have not started.
