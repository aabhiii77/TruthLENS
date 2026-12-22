import type { AnalysisMode, DatasetSchema, GuidelineComparison, GuidelineMeta } from '../../types/api'

export type PolicyPair = {
  previous: string
  updated: string
  previousChecksum: string
  updatedChecksum: string
  presetId?: string
}

function key(instance: string) {
  return `truthlens.analysis-policy.v1.${instance}`
}

export function readPolicy(instance: string, guidelines: GuidelineMeta[]): PolicyPair | null {
  try {
    const raw = localStorage.getItem(key(instance))
    if (!raw) return null
    const pair = JSON.parse(raw) as PolicyPair | null
    const matches = (id: string, checksum: string) => guidelines.some(
      guideline => guideline.guideline_id === id && guideline.sha256 === checksum,
    )
    if (pair && pair.previous !== pair.updated &&
        matches(pair.previous, pair.previousChecksum) && matches(pair.updated, pair.updatedChecksum)) return pair
  } catch {
    // Preferences are optional when storage is unavailable or the saved value is invalid.
  }
  savePolicy(instance, null)
  return null
}

export function savePolicy(instance: string, pair: PolicyPair | null) {
  try {
    if (pair) localStorage.setItem(key(instance), JSON.stringify(pair))
    else localStorage.removeItem(key(instance))
  } catch {
    // The current selection remains usable without browser storage.
  }
}

export function recommendMode(schema: DatasetSchema, comparison: GuidelineComparison): AnalysisMode {
  const modes = comparison.compatible_analysis_modes
  if (modes.includes('EXACT') && comparison.required_annotation_evidence.length > 0 &&
      comparison.required_annotation_evidence.every(field => schema.missing_counts[field] === 0)) {
    return 'EXACT'
  }
  if (modes.includes('ML_SETTING_1') && schema.text_available) return 'ML_SETTING_1'
  return 'REVIEW_ONLY'
}
