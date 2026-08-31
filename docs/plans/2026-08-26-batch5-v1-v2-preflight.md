# Batch 5 V1/V2 Authorization Preflight

- **Time:** 2026-08-26T03:37:19Z
- **Database revision:** `20260826_0033`
- **Authorization revision:** `1`
- **Mutation:** none; this was a read-only audit.

## Result

| Metric | Count |
| --- | ---: |
| ACTIVE users | 4 |
| Same | 0 |
| V2-only | 0 |
| Legacy-only | 4 |
| V2 empty | 4 |
| Unassigned | 3 |
| High-impact restriction | 4 |
| Unexpected | 0 |

The only active Grant is Organization-to-`pdf` QUERY. It is a frozen V1
compatibility source but is intentionally excluded from V2, which currently has
no active Department or USER direct Grant in the live database. All four
differences are therefore `LEGACY_COMPATIBILITY_ONLY`, and no automatic data
remediation was performed.

The formal V1 reader requires an active server session; it could be directly
evaluated for `admin`. The other ACTIVE users lack an active session, so the
same frozen V1 projection used by the Batch 4 comparator was used strictly for
the static, preflight comparison. This limitation must be considered before a
manual enforce decision.

## Gate

`UNEXPECTED=0`, so Batch 5 implementation may proceed. `HIGH_IMPACT_RESTRICTION=4`,
so the real runtime must remain out of enforce until human review and explicit
authorization-data governance are complete.
