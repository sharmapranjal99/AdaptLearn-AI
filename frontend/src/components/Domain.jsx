import { AlertCircle, Brain, CheckCircle2, Circle, CircleDot, Clock, Compass, Flag, MinusCircle, Sparkles, Target, TrendingDown, TrendingUp } from 'lucide-react'
import { useEffect } from 'react'
import { useApi } from '../hooks/useApi'
import { Subjects } from '../services/api'
import { DIMENSION_LABELS, METHOD_LABELS, fmtDate, masteryColor, pct } from '../utils/format'
import { DimensionRadar, TopicMasteryBars } from './Charts'
import { Badge, Card, CardBody, CardHeader, ProgressBar, Select, cx } from './ui'

/** Loads the caller's subjects (enrolled for students, taught for teachers) and renders a select. */
export function SubjectPicker({ value, onChange, scope = 'mine', className = '', allowEmpty }) {
  const { data } = useApi(() => Subjects.list(scope), [scope])
  useEffect(() => {
    if (!value && data?.length && !allowEmpty) onChange(data[0].id, data[0])
  }, [data]) // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Select className={className} value={value || ''} onChange={(e) => onChange(e.target.value, data?.find((s) => s.id === e.target.value))}>
      {(allowEmpty || !data?.length) && <option value="">{data?.length ? 'All subjects' : 'No subjects'}</option>}
      {data?.map((s) => <option key={s.id} value={s.id}>{s.name} ({s.code})</option>)}
    </Select>
  )
}

export function useSubject(id) {
  return useApi(() => (id ? Subjects.get(id) : Promise.resolve(null)), [id])
}

export function MasteryBadge({ value }) {
  const tone = masteryColor(value)
  const label = value === null || value === undefined ? 'Unknown' : value < 40 ? 'Beginner' : value < 70 ? 'Developing' : 'Proficient'
  return <Badge tone={tone}>{label}{value !== null && value !== undefined ? ` · ${Math.round(value)}%` : ''}</Badge>
}

const KS = {
  measured: ['emerald', 'Measured', 'From graded work'],
  estimated: ['amber', 'Estimated', 'Low-weight estimate from self-report / academic records - not verified'],
  unknown: ['slate', 'Unknown', 'No evidence yet'],
}

export function KnowledgeStatusBadge({ status }) {
  const [tone, label, title] = KS[status] || KS.unknown
  return <span title={title}><Badge tone={tone}>{label}</Badge></span>
}

/** Per-topic table that keeps measured, estimated and unknown knowledge visibly distinct. */
export function TopicEstimatesTable({ estimates }) {
  const rows = Object.entries(estimates || {})
  if (!rows.length) return null
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead><tr className="text-left text-xs text-slate-500">
          <th className="py-1.5">Topic</th><th>Status</th><th>Measured</th><th>Estimate</th><th>Evidence</th><th>Prior sources (self-reported / records)</th>
        </tr></thead>
        <tbody>
          {rows.map(([id, e]) => (
            <tr key={id} className="border-t border-slate-100 align-top">
              <td className="py-2 font-medium">{e.name}</td>
              <td><KnowledgeStatusBadge status={e.status} /></td>
              <td>{e.measured === null || e.measured === undefined ? <span className="text-slate-400">—</span> : pct(e.measured)}</td>
              <td>{e.estimate === null || e.estimate === undefined ? <span className="text-slate-400">—</span>
                : <span className={e.status === 'estimated' ? 'italic text-amber-700' : ''}>{pct(e.estimate)}</span>}</td>
              <td className="text-xs text-slate-500">{e.evidence_count} answers · {e.event_count} events</td>
              <td className="text-xs text-slate-500">
                {e.prior?.sources?.length ? e.prior.sources.map((s, i) => (
                  <div key={i}>{s.label}{s.verified && <Badge tone="emerald" className="ml-1">verified</Badge>}</div>
                )) : <span className="text-slate-300">none</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-xs text-slate-500">
        Estimates only help choose a starting point. As graded evidence accumulates, measured performance outweighs them.
      </p>
    </div>
  )
}

export function EvidenceByMethod({ methods }) {
  const entries = Object.entries(methods || {})
  if (!entries.length) return <p className="text-sm text-slate-500">No graded evidence yet.</p>
  return (
    <div className="space-y-2">
      {entries.sort((a, b) => b[1].answers - a[1].answers).map(([k, v]) => (
        <div key={k}>
          <div className="flex justify-between text-xs mb-0.5">
            <span className="text-slate-600">{METHOD_LABELS[k] || k}</span>
            <span className="text-slate-800 font-medium">{v.answers} answers · avg {pct(v.avg_score)}</span>
          </div>
          <ProgressBar value={v.avg_score} tone="navy" />
        </div>
      ))}
    </div>
  )
}

/** Full multi-dimensional profile (used by student profile page and teacher student detail). */
export function ProfileView({ profile }) {
  const topics = Object.entries(profile.topic_scores || {}).map(([id, t]) => ({ id, ...t }))
  const conf = profile.confidence || {}
  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <Card className="lg:col-span-2">
        <CardHeader title="Knowledge by topic" subtitle="Measured vs estimated vs unknown, kept separate" icon={Compass} />
        <CardBody><TopicEstimatesTable estimates={profile.topic_estimates} /></CardBody>
      </Card>
      <Card>
        <CardHeader title="Evidence by assessment method" subtitle="Graded responses only" icon={Flag} />
        <CardBody><EvidenceByMethod methods={profile.evidence_by_method} />
          {profile.weak_prerequisites?.length > 0 && (
            <div className="mt-4">
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-1">Weak prerequisites</p>
              <div className="flex flex-wrap gap-1.5">{profile.weak_prerequisites.map((w) => <Badge key={w} tone="rose">{w}</Badge>)}</div>
            </div>
          )}
        </CardBody>
      </Card>
      <Card className="lg:col-span-1">
        <CardHeader title="Knowledge dimensions" subtitle="Computed from graded answers" icon={Target} />
        <CardBody>
          <DimensionRadar dimensions={profile.dimensions} />
          <div className="mt-3 space-y-1.5">
            {Object.entries(DIMENSION_LABELS).map(([k, l]) => (
              <div key={k} className="flex justify-between text-xs">
                <span className="text-slate-500">{l}</span>
                <span className="font-semibold text-slate-800">{profile.dimensions?.[k] === null || profile.dimensions?.[k] === undefined ? 'Unknown' : pct(profile.dimensions[k])}</span>
              </div>
            ))}
          </div>
        </CardBody>
      </Card>
      <Card className="lg:col-span-2">
        <CardHeader title="Topic-wise mastery" subtitle={`${profile.evidence_count || 0} graded answers · recency-weighted`} icon={Compass}
          action={<MasteryBadge value={profile.overall_mastery} />} />
        <CardBody>
          {topics.some((t) => t.score !== null) ? <TopicMasteryBars topics={topics} /> : (
            <p className="text-sm text-slate-500">No topic has been assessed yet.</p>
          )}
        </CardBody>
      </Card>

      <Card>
        <CardHeader title="Strengths" icon={TrendingUp} />
        <CardBody className="flex flex-wrap gap-2">
          {profile.strengths?.length ? profile.strengths.map((s) => <Badge key={s} tone="emerald">{s}</Badge>) :
            <p className="text-sm text-slate-500">Not enough evidence yet.</p>}
        </CardBody>
      </Card>
      <Card>
        <CardHeader title="Weaknesses" icon={TrendingDown} />
        <CardBody className="flex flex-wrap gap-2">
          {profile.weaknesses?.length ? profile.weaknesses.map((s) => <Badge key={s} tone="rose">{s}</Badge>) :
            <p className="text-sm text-slate-500">None identified with sufficient evidence.</p>}
        </CardBody>
      </Card>
      <Card>
        <CardHeader title="Confidence calibration" subtitle="Confidence is compared with accuracy, never counted as knowledge" icon={Brain} />
        <CardBody className="text-sm space-y-1.5">
          <p>Average confidence: <b>{conf.average ?? 'Unknown'}{conf.average ? ' / 5' : ''}</b> <span className="text-xs text-slate-400">({conf.ratings_count || 0} ratings)</span></p>
          {conf.calibration_gap !== null && conf.calibration_gap !== undefined && (
            <p>
              {conf.calibration_gap > 0.15 ? <Badge tone="amber">Overconfident</Badge> : conf.calibration_gap < -0.15 ? <Badge tone="sky">Underconfident</Badge> : <Badge tone="emerald">Well calibrated</Badge>}
              <span className="text-xs text-slate-500 ml-2">gap {(conf.calibration_gap * 100).toFixed(0)} pts</span>
            </p>
          )}
          <p className="text-xs text-slate-500">Confident-but-wrong answers: {conf.overconfident_errors || 0}</p>
        </CardBody>
      </Card>

      {profile.misconceptions?.length > 0 && (
        <Card className="lg:col-span-3">
          <CardHeader title="Observed misconceptions" icon={AlertCircle} />
          <CardBody>
            <ul className="list-disc pl-5 space-y-1 text-sm text-slate-700">{profile.misconceptions.map((m) => <li key={m}>{m}</li>)}</ul>
          </CardBody>
        </Card>
      )}

      {profile.self_vs_measured?.length > 0 && (
        <Card className="lg:col-span-3">
          <CardHeader title="Self-assessment vs measured" subtitle="Self-ratings are shown for reflection only" icon={Flag} />
          <CardBody className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="text-left text-xs text-slate-500"><th className="py-1">Topic</th><th>Self rating</th><th>Self estimate</th><th>Measured</th></tr></thead>
              <tbody>
                {profile.self_vs_measured.map((s) => (
                  <tr key={s.topic_id} className="border-t border-slate-100">
                    <td className="py-1.5">{s.topic}</td><td>{s.self_rating}/5</td><td>{pct(s.self_estimate)}</td>
                    <td>{s.measured === null ? <span className="text-slate-400">Not yet measured</span> : pct(s.measured)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </CardBody>
        </Card>
      )}

      {profile.analysis && (
        <Card className="lg:col-span-3 border-violet-200">
          <CardHeader title="AI profile analysis" subtitle={`Student Profiling Agent · ${fmtDate(profile.analysis.generated_at, true)} · based on ${profile.analysis.evidence_count} answers`} icon={Sparkles} accent="ai" />
          <CardBody className="grid gap-4 md:grid-cols-2 text-sm">
            <p className="md:col-span-2 text-slate-700">{profile.analysis.summary}</p>
            <ListBlock title="Knowledge gaps" items={profile.analysis.knowledge_gaps} />
            <ListBlock title="Recommended focus" items={profile.analysis.recommended_focus} />
            <ListBlock title="Misconceptions" items={profile.analysis.misconceptions} />
            <ListBlock title="Evidence still needed" items={profile.analysis.evidence_requests} />
          </CardBody>
        </Card>
      )}

      {profile.data_gaps?.length > 0 && (
        <Card className="lg:col-span-3 bg-amber-50/40 border-amber-200">
          <CardHeader title="Missing information" subtitle="Unknown values are never invented — add evidence to complete your profile" icon={AlertCircle} />
          <CardBody><ul className="list-disc pl-5 space-y-1 text-sm text-slate-700">{profile.data_gaps.map((g) => <li key={g}>{g}</li>)}</ul></CardBody>
        </Card>
      )}
    </div>
  )
}

function ListBlock({ title, items }) {
  if (!items?.length) return null
  return (
    <div>
      <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-1">{title}</p>
      <ul className="list-disc pl-5 space-y-0.5 text-slate-700">{items.map((i) => <li key={i}>{i}</li>)}</ul>
    </div>
  )
}

const STATUS_ICON = { completed: CheckCircle2, in_progress: CircleDot, skipped: MinusCircle, pending: Circle }
const STATUS_TONE = { completed: 'text-emerald-500', in_progress: 'text-blue-500', skipped: 'text-slate-400', pending: 'text-slate-300' }
const ROADMAP_STATUS = {
  pending_review: ['amber', 'Awaiting teacher review'], approved: ['emerald', 'Approved by teacher'],
  changes_requested: ['rose', 'Changes requested'], archived: ['slate', 'Archived'],
}

export function RoadmapStatusBadge({ status }) {
  const [tone, label] = ROADMAP_STATUS[status] || ['slate', status]
  return <Badge tone={tone}>{label}</Badge>
}

/** Week-by-week roadmap. onItemStatus(item, status) enables status editing. */
export function RoadmapView({ roadmap, onItemStatus, busyItem }) {
  const items = roadmap.weeks.flatMap((w) => w.items)
  const done = items.filter((i) => i.status === 'completed').length
  return (
    <div className="space-y-4">
      <Card className="p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-slate-900">{roadmap.title}</h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Version {roadmap.version} · {roadmap.duration_weeks} weeks · {roadmap.weekly_minutes} min/week budget · created {fmtDate(roadmap.created_at)}
            </p>
          </div>
          <RoadmapStatusBadge status={roadmap.status} />
        </div>
        <p className="text-sm text-slate-600 mt-3">{roadmap.rationale}</p>
        {roadmap.review?.comment && (
          <p className="mt-3 rounded-lg bg-slate-50 px-3 py-2 text-sm"><b>{roadmap.review.by_name}:</b> {roadmap.review.comment}</p>
        )}
        {roadmap.assumptions?.length > 0 && (
          <ul className="mt-3 text-xs text-amber-700 list-disc pl-5">{roadmap.assumptions.map((a) => <li key={a}>{a}</li>)}</ul>
        )}
        <div className="mt-4 flex items-center gap-3">
          <div className="h-2 flex-1 rounded-full bg-slate-100 overflow-hidden">
            <div className="h-full bg-emerald-500 rounded-full" style={{ width: `${items.length ? (100 * done) / items.length : 0}%` }} />
          </div>
          <span className="text-xs font-medium text-slate-600">{done}/{items.length} done</span>
        </div>
      </Card>
      {roadmap.weeks.map((w) => (
        <Card key={w.week}>
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-5 py-3">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-navy-600">Week {w.week}</p>
              <p className="font-semibold text-slate-900">{w.focus}</p>
            </div>
            <span className="inline-flex items-center gap-1 text-xs text-slate-500"><Clock size={13} />{w.total_minutes} min</span>
          </div>
          {w.objectives?.length > 0 && (
            <ul className="px-5 pt-3 text-xs text-slate-600 list-disc pl-9">{w.objectives.map((o) => <li key={o}>{o}</li>)}</ul>
          )}
          <ul className="divide-y divide-slate-100">
            {w.items.map((it) => {
              const Icon = STATUS_ICON[it.status] || Circle
              return (
                <li key={it.item_id} className="flex flex-col sm:flex-row sm:items-center gap-3 px-5 py-3">
                  <Icon size={18} className={cx('shrink-0', STATUS_TONE[it.status])} />
                  <div className="flex-1 min-w-0">
                    <p className={cx('text-sm font-medium', it.status === 'completed' ? 'text-slate-400 line-through' : 'text-slate-800')}>{it.title}</p>
                    <p className="text-xs text-slate-500">{it.description}</p>
                    <div className="mt-1 flex flex-wrap gap-1.5">
                      <Badge tone="sky">{it.topic_name}</Badge>
                      <Badge tone="violet">{it.activity_label}</Badge>
                      <Badge tone="slate">{it.est_minutes} min</Badge>
                    </div>
                  </div>
                  {onItemStatus && (
                    <Select className="sm:w-36 text-xs" value={it.status} disabled={busyItem === it.item_id}
                      onChange={(e) => onItemStatus(it, e.target.value)}>
                      <option value="pending">Pending</option>
                      <option value="in_progress">In progress</option>
                      <option value="completed">Completed</option>
                      <option value="skipped">Skipped</option>
                    </Select>
                  )}
                </li>
              )
            })}
          </ul>
        </Card>
      ))}
    </div>
  )
}

/** Why the RL policy recommended this activity. */
export function RLExplanation({ interaction, compact }) {
  const e = interaction.explanation || {}
  const scores = Object.entries(interaction.candidate_scores || {}).sort((a, b) => (b[1].ucb ?? b[1].expected) - (a[1].ucb ?? a[1].expected))
  return (
    <div className="space-y-2 text-sm">
      <p className="text-slate-700">{e.summary}</p>
      {e.facts?.length > 0 && <ul className="list-disc pl-5 text-xs text-slate-600 space-y-0.5">{e.facts.map((f) => <li key={f}>{f}</li>)}</ul>}
      {e.disclaimer && <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">{e.disclaimer}</p>}
      {!compact && scores.length > 0 && (
        <details className="text-xs">
          <summary className="cursor-pointer text-violet-700 font-medium">Policy scores ({interaction.strategy})</summary>
          <table className="mt-2 w-full">
            <thead><tr className="text-left text-slate-500"><th className="py-1">Activity</th><th>Est. reward</th><th>Bonus</th><th>UCB</th><th>n</th></tr></thead>
            <tbody>
              {scores.map(([k, s]) => (
                <tr key={k} className={cx('border-t border-slate-100', k === interaction.action && 'font-semibold text-violet-700')}>
                  <td className="py-1">{k.replaceAll('_', ' ')}</td><td>{s.expected?.toFixed(3)}</td><td>{s.bonus?.toFixed(3) ?? '—'}</td>
                  <td>{s.ucb?.toFixed(3) ?? '—'}</td><td>{s.n}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
    </div>
  )
}

export function EvaluationSummary({ summary, comparison }) {
  if (!summary) return null
  return (
    <Card className="border-violet-200">
      <CardHeader title="Feedback report" subtitle={summary.generated_by === 'llm' ? 'Assessment & Evaluation Agent' : 'Computed from scores (AI summary unavailable)'}
        icon={Sparkles} accent="ai" />
      <CardBody className="space-y-4 text-sm">
        <p className="text-slate-700">{summary.overall_feedback}</p>
        <div className="grid gap-4 md:grid-cols-2">
          <ListBlock title="Strengths" items={summary.strengths} />
          <ListBlock title="Improve" items={summary.improvement_areas} />
          <ListBlock title="Repeated mistakes" items={summary.repeated_mistakes} />
          <ListBlock title="Next steps" items={summary.next_steps} />
        </div>
        {comparison?.some((c) => c.pre !== null && c.pre !== undefined) && (
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-1">Before vs after</p>
            <table className="w-full text-sm">
              <tbody>
                {comparison.map((c) => (
                  <tr key={c.topic_id} className="border-t border-slate-100">
                    <td className="py-1.5">{c.topic_name}</td>
                    <td className="text-slate-500">{c.pre === null ? 'no prior score' : pct(c.pre)}</td>
                    <td>→ {pct(c.post)}</td>
                    <td>{c.change !== null && c.change !== undefined && (
                      <span className={c.change >= 0 ? 'text-emerald-600 font-semibold' : 'text-rose-600 font-semibold'}>
                        {c.change >= 0 ? '+' : ''}{c.change.toFixed(1)}
                      </span>)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardBody>
    </Card>
  )
}

export function WorkflowTrace({ trace }) {
  if (!trace?.length) return null
  return (
    <details className="text-xs text-slate-500">
      <summary className="cursor-pointer hover:text-violet-700">Agent workflow trace ({trace.length} steps)</summary>
      <ol className="mt-2 space-y-1 pl-4 list-decimal">
        {trace.map((t, i) => (
          <li key={i}><span className="font-medium text-violet-700">{t.node}</span>{' '}
            <span className="text-slate-400">{Object.entries(t).filter(([k]) => k !== 'node').map(([k, v]) => `${k}=${typeof v === 'object' ? JSON.stringify(v) : v}`).join(' · ')}</span>
          </li>
        ))}
      </ol>
    </details>
  )
}
