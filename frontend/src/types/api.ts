export type ApiErrorBody = {
  error_code: string
  message: string
  request_id?: string | null
  details?: unknown
  retryable?: boolean
}

export type Page<T> = { items: T[]; total: number; page: number; page_size: number }
export type AnalysisMode = 'AUTO' | 'EXACT' | 'ML_SETTING_1' | 'ML_SETTING_2' | 'REVIEW_ONLY'
export type AnalysisStatus = 'QUEUED' | 'VALIDATING' | 'RUNNING' | 'COMPLETED' | 'FAILED' | 'CANCELLED' | 'INTERRUPTED'
export type RuleType = 'numerical_threshold' | 'logical_conjunction' | 'logical_disjunction'
export type GuidelineChange = 'UNCHANGED' | 'THRESHOLD_EXPANSION' | 'THRESHOLD_CONTRACTION' | 'LOGICAL_EXPANSION' | 'LOGICAL_CONTRACTION' | 'COMPLEX_CHANGE' | 'UNSUPPORTED_CHANGE'
export type Health = { status: 'ok'; api_version: string; engine_version: string }
export type Readiness = { status: 'READY' | 'DEGRADED' | 'NOT_READY'; database_ready: boolean; storage_ready: boolean; engine_ready: boolean; model_registry_ready: boolean; unavailable_models: string[] }
export type DatasetUploadResponse = Omit<Dataset, 'id' | 'dataset_id'> & { dataset_id: string }
export type Dataset = {
  id?: string
  dataset_id?: string
  original_filename: string
  sha256: string
  size_bytes: number
  record_count: number
  validation_status: string
  created_at: string
  available_fields?: string[]
  available_evidence?: string[]
  warnings?: string[]
}
export type DatasetDetail = Omit<Dataset, 'id' | 'dataset_id'> & { id: string }
export type DatasetSchema = {
  columns: string[]
  observed_types: Record<string, string[]>
  missing_counts: Record<string, number>
  available_evidence: string[]
  text_available: boolean
  record_id_available: boolean
  supported_field_mappings: { record_id: string; text: string }
}
export type AnnotationField = 'toxicity' | 'severe_toxicity' | 'obscene' | 'threat' | 'insult' | 'identity_attack' | 'sexual_explicit'
export type RuleOperator = '>=' | '>' | '<=' | '<' | '==' | '!=' 
export type ThresholdRule = { field: AnnotationField; operator: RuleOperator; threshold: number }
export type PresetVersion = { rule: ThresholdRule; guideline_id: string | null; sha256: string | null }
export type PolicyPreset = {
  id: string
  title: string
  previous: PresetVersion
  updated: PresetVersion
  status: 'READY' | 'NEEDS_CONFIRMATION' | 'CONFLICT'
  conflicting_ids: string[]
  ml_setting_1_available: boolean
}
export type PolicyPresetList = { instance_id: string; items: PolicyPreset[] }
export type GuidelineRule = ThresholdRule | { rules: ThresholdRule[] }
export type GuidelineChangeType = 'UNCHANGED' | 'THRESHOLD_EXPANSION' | 'THRESHOLD_CONTRACTION' | 'LOGICAL_EXPANSION' | 'LOGICAL_CONTRACTION' | 'COMPLEX_CHANGE' | 'UNSUPPORTED_CHANGE'
export type ReviewStatus = 'UNRESOLVED' | 'REQUIRED' | 'NOT_QUEUED' | 'SELECTED' | 'DEFERRED_BY_BUDGET' | 'UNRESOLVED_NOT_SELECTED' | 'NOT_REQUIRED_FOR_REVIEW_QUEUE'
export type ImpactStatus = 'VERIFIED_AFFECTED' | 'VERIFIED_UNAFFECTED' | 'ML_RANKED_UNVERIFIED' | 'ABSTAINED'
export type Guideline = {
  guideline_id: string
  version: string
  target_attribute: AnnotationField | 'composite_moderation'
  title: string
  description: string
  rule_type: RuleType
  rule: GuidelineRule
  missing_value_policy: 'not_evaluable'
  uncertain_case_policy: 'not_evaluable'
  change_rationale: string
  provenance: { origin: string; [key: string]: unknown }
  experimental_status: 'EXPERIMENTAL_NOT_HISTORICAL'
}
export type GuidelineMeta = { guideline_id: string; version: string; sha256: string; created_at: string }
export type GuidelineComparison = {
  comparison: { change_type: GuidelineChangeType; direction: 'UNKNOWN' | 'unchanged' | 'expansion' | 'contraction'; changed_parameters: string[]; reason_codes: string[] }
  compatible_analysis_modes: AnalysisMode[]
  compatible_ml_scenario: string | null
  required_annotation_evidence: string[]
  warnings: string[]
  previous_checksum: string
  updated_checksum: string
}
export type Capabilities = {
  analysis_modes: AnalysisMode[]
  rule_types: RuleType[]
  guideline_changes: GuidelineChange[]
  available_ml_scenarios: string[]
  unavailable_models: { model_id: string; status: string }[]
  dataset_formats: ('csv' | 'jsonl')[]
  upload_limits: { max_upload_bytes: number; max_records: number; max_text_characters: number }
  score_interpretation: string
  semantic_migration: string
  automatic_relabelling: string
}
export type Run = {
  run_id: string
  status: AnalysisStatus
  requested_mode: AnalysisMode
  dataset_id: string
  previous_guideline_id: string
  updated_guideline_id: string
  created_at: string
  started_at: string | null
  completed_at: string | null
  progress: { stage: string; processed_records?: number | null; total_records?: number | null; percent?: number | null }
  total_records: number | null
  processed_records: number
  can_cancel?: boolean
  can_retry?: boolean
  warning_summary: string[]
  error_summary: ApiErrorBody | null
}
export type AnalysisListItem = {
  dataset_name?: string
  id: string
  status: AnalysisStatus
  mode: AnalysisMode
  dataset_id: string
  created_at: string
  started_at: string | null
  completed_at: string | null
}
export type AnalysisRequest = {
  dataset_id: string
  previous_guideline_id: string
  updated_guideline_id: string
  mode?: AnalysisMode
  review_budget?: { type?: 'percent' | 'absolute'; value?: number }
  batch_size?: number | null
  analysis_settings?: Record<string, unknown>
}
export type ReviewDecisionValue = 'APPROVE_PROPOSAL' | 'REJECT_PROPOSAL' | 'CONFIRM_UNCHANGED' | 'ASSIGN_UPDATED_LABEL' | 'DEFER' | 'NEEDS_CONTEXT'
export type ReviewProgress = {
  total: number
  pending: number
  completed: number
  approved: number
  deferred: number
}
export type ReviewDecisionRequest = {
  record_id: string
  decision: ReviewDecisionValue
  updated_label?: 0 | 1 | null
  note?: string | null
  expected_version?: number | null
}
export type ReviewWriteResponse = {
  decision_id: string
  record_id: string
  decision: ReviewDecisionValue
  version: number
  duplicate?: boolean | null
  run_id?: string | null
  updated_label?: 0 | 1 | null
  supersedes?: string | null
  created_at?: string | null
}
export type ExportType = 'summary.json' | 'impact_results.jsonl' | 'review_queue.csv' | 'migration_proposals.csv' | 'approved_migration_patch.csv' | 'run_manifest.json' | 'human_review_audit.json' | 'engine_audit.json'
export type RetryAcceptedResponse = { run_id: string; parent_run_id: string; status: 'QUEUED'; created_at: string }
export type RunSummary = {
  review_candidate_records?: number | null
  total_submitted_records: number
  verified_affected_records: number
  verified_unaffected_records: number
  ml_ranked_records: number
  selected_review_records: number
  unreviewed_records: number
  abstained_records: number
  proposed_migration_count: number
  actual_review_workload: number
  processing_duration_seconds: number
  affected_record_recall: null
  structurally_valid_records: number
  invalid_records: number
  exact_evaluation_records: number
  conditional_policy_exclusions: number
  deferred_mandatory_review_records: number
  requested_review_budget: { type: 'percent' | 'absolute'; value: number }
  review_workload_reduction: number | null
  model_usage_distribution: Record<string, number>
  routing_reason_distribution: Record<string, number>
  warning_count: number
  error_count: number
  guideline_change_classification: GuidelineChangeType
  denominator_convention: string
}
export type ImpactResult = {
  record_id: string
  run_id: string
  impact_status: ImpactStatus
  previous_label: number | null
  computed_previous_label: number | null
  proposed_updated_label: number | null
  verified_transition: string | null
  effective_method: 'EXACT_RULES' | 'ML_RANKING' | 'ABSTAIN'
  review_status: ReviewStatus
  review_priority: 'MANDATORY' | 'MODEL_RANKED' | null
  model_id: string | null
  scenario_id: string | null
  ranking_score: number | null
  score_type: string | null
  calibrated_probability: null
  evidence_summary: Record<string, unknown> | null
  reason_codes: string[]
  abstention_reason: string | null
  review_mandatory: boolean
  analysis_mode: AnalysisMode
  previous_guideline_id: string
  previous_guideline_version: string
  updated_guideline_id: string
  updated_guideline_version: string
  guideline_change_type: GuidelineChangeType
  constraint_status: 'NOT_APPLICABLE' | 'CONDITIONAL' | 'UNSUPPORTED'
  input_validity: 'VALID' | 'INVALID'
  routing_reason: string | null
}
export type ReviewItem = {
  record_id: string
  review_status: ReviewStatus
  review_priority: 'MANDATORY' | 'MODEL_RANKED' | null
  model_id: string | null
  recommendation: string
  proposed_updated_label: number | null
  reason_codes: string[]
  decision_status: ReviewDecisionValue | 'PENDING'
  executed: boolean
}
export type ReviewDecision = {
  id: string
  record_id: string
  decision: ReviewDecisionValue
  approved_label: 0 | 1 | null
  version: number
  supersedes_id: string | null
  note: string | null
  guideline_id: string
  created_at: string
}
