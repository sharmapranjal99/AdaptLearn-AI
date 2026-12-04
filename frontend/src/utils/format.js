export const pct = (v, digits = 0) => (v === null || v === undefined ? '—' : `${Number(v).toFixed(digits)}%`)
export const num = (v, digits = 2) => (v === null || v === undefined ? '—' : Number(v).toFixed(digits))

export function fmtDate(iso, withTime = false) {
  if (!iso) return '—'
  const d = new Date(iso)
  return withTime
    ? d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
    : d.toLocaleDateString(undefined, { dateStyle: 'medium' })
}

export function timeAgo(iso) {
  if (!iso) return ''
  const s = Math.floor((Date.now() - new Date(iso).getTime()) / 1000)
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)}m ago`
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`
  return `${Math.floor(s / 86400)}d ago`
}

export const masteryColor = (v) =>
  v === null || v === undefined ? 'slate' : v < 40 ? 'rose' : v < 70 ? 'amber' : 'emerald'

export const DIMENSION_LABELS = {
  theoretical_knowledge: 'Theoretical knowledge',
  conceptual_understanding: 'Conceptual understanding',
  practical_skills: 'Practical skills',
  learning_consistency: 'Learning consistency',
}

export const METHOD_LABELS = {
  mcq: 'MCQ',
  descriptive: 'Descriptive / conceptual',
  practical: 'Practical / problem solving',
  conversational: 'Conversational',
}

export const SOURCE_LABELS = {
  diagnostic: 'Diagnostic assessment',
  assignment: 'Assignments',
  activity_check: 'Learning-activity checks',
  baseline_check: 'Baseline checks',
  conversational: 'AI conversation',
  learning_check: 'Understanding checks',
  practical: 'Practical task (legacy)',
}

export const ACTIVITY_LABELS = {
  conceptual_explanation: 'Conceptual explanation',
  guided_practice: 'Guided practice',
  mcq_quiz: 'MCQ quiz',
  practical_coding: 'Practical coding',
  assignment: 'Assignment',
  revision_session: 'Revision session',
}

export const QTYPE_LABELS = {
  mcq: 'Multiple choice',
  conceptual: 'Conceptual',
  scenario: 'Scenario',
  problem_solving: 'Problem solving',
  coding: 'Coding',
}

// Validated categorical palette (fixed slot order; see dataviz reference palette).
// Assigned by entity, never by rank, so a series keeps its color across charts.
export const SERIES = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647']
export const SINGLE_HUE = '#257de0'

export const ACTIVITY_COLORS = {
  conceptual_explanation: SERIES[0],
  guided_practice: SERIES[1],
  mcq_quiz: SERIES[2],
  practical_coding: SERIES[3],
  assignment: SERIES[4],
  revision_session: SERIES[5],
}

export const DIMENSION_COLORS = {
  overall_mastery: SERIES[0],
  theoretical_knowledge: SERIES[1],
  conceptual_understanding: SERIES[2],
  practical_skills: SERIES[3],
}
