import type { OfficeSkillPinV1 } from './chat';

export type TrialReviewCheck = 'goal' | 'values' | 'exceptions' | 'readability';
export interface SkillTrialReviewV1 {
  schema_version: 'office-trial-review.v1';
  skill_pin: OfficeSkillPinV1;
  run_id: string;
  run_payload_hash: string;
  plan_sha256: string | null;
  artifacts_sha256: string;
  case_kind: 'document' | 'concat:new_values' | 'enrich:new_values' | 'reconcile:new_values' | 'enrich:baseline_copy';
  case_id: string;
  expected_result: string;
  decision: 'accepted' | 'rejected';
  checks: TrialReviewCheck[];
  reviewer_id: string;
  reviewed_at: string;
}
