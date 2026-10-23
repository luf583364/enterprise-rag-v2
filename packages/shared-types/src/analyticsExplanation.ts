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
  reason_codes?: Array<
    'SUPPORTED' | 'WRONG_NUMBER' | 'WRONG_PERIOD' | 'WRONG_UNIT' | 'UNSUPPORTED_FACT'
    | 'UNGROUNDED_CAUSE' | 'IRRELEVANT_QUESTION' | 'MISCLASSIFIED' | 'OTHER'
  >
}

export type AnalyticsExplanationV1 = {
  schema_version: 'analytics-explanation.v1'
  snapshot_hash: string
} & ({
  outcome: 'verified' | 'partially_verified'
  candidate: ExplanationCandidateV1
  verification: ExplanationVerdictV1
  reason_code: 'EXPLANATION_VERIFIED' | 'EXPLANATION_PARTIAL'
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
