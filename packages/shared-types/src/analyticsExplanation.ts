/** Optional Analysis Output V2 extension. Prose is delivered through existing SummaryBlock. */
export interface ExplanationParagraphV1 {
  kind: 'fact' | 'interpretation' | 'recommendation' | 'limitation'
  text: string
  /** Deterministic, snapshot-local fact projection IDs; never client-selected citations. */
  fact_ids: string[]
}

export interface ExplanationCandidateV1 {
  paragraphs: ExplanationParagraphV1[]
}

export interface ExplanationVerdictV1 {
  candidate_hash: string
  supported: boolean[]
}

export type AnalyticsExplanationV1 = {
  schema_version: 'analytics-explanation.v1'
  snapshot_hash: string
} & ({
  outcome: 'verified'
  candidate: ExplanationCandidateV1
  verification: ExplanationVerdictV1
  reason_code: 'EXPLANATION_VERIFIED'
} | {
  outcome: 'degraded'
  candidate: null
  verification: null
  reason_code:
    | 'EXPLANATION_TIMEOUT'
    | 'EXPLANATION_UNAVAILABLE'
    | 'EXPLANATION_UNVERIFIED'
    | 'EXPLANATION_EGRESS_DENIED'
})
