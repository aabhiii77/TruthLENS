import type { AnalysisMode, ImpactStatus, ReviewStatus } from '../types/api'

export function methodLabel(mode: AnalysisMode) {
  return {
    EXACT: 'Exact numerical analysis',
    ML_SETTING_1: 'ML review prioritization (text only)',
    ML_SETTING_2: 'ML review prioritization (text and prior labels)',
    REVIEW_ONLY: 'Human review only',
    AUTO: 'Automatic routing',
  }[mode]
}

export const resultLabels: Record<ImpactStatus, string> = {
  VERIFIED_AFFECTED: 'Verified label change',
  VERIFIED_UNAFFECTED: 'Verified unchanged',
  ML_RANKED_UNVERIFIED: 'Ranked for review',
  ABSTAINED: 'Could not evaluate',
}

export const reviewQueueLabels: Record<ReviewStatus, string> = {
  UNRESOLVED: 'Needs a decision',
  REQUIRED: 'Review required',
  NOT_QUEUED: 'Outside the queue',
  SELECTED: 'Selected for review',
  DEFERRED_BY_BUDGET: 'Outside the review budget',
  UNRESOLVED_NOT_SELECTED: 'Unresolved and outside the queue',
  NOT_REQUIRED_FOR_REVIEW_QUEUE: 'Outside the queue',
}

export function runDestination(section: 'review' | 'exports', id: string) {
  return '/workspace/' + section + '?' + new URLSearchParams({ run: id })
}
