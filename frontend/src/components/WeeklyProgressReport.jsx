import { BookOpen, CalendarRange, FileText, RotateCcw, Sparkles } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Students, errorMessage } from '../services/api'
import { num, pct } from '../utils/format'
import { AiWorking, Alert, Badge, Button, Card, CardBody, CardHeader, EmptyState, Select } from './ui'

const FIXED = { current_week: 'Current Week', previous_week: 'Previous Week', last_7_days: 'Last 7 Days' }
const optionValue = (p) => (p.period === 'week' ? `week:${p.week_start}` : p.period)
const optionLabel = (p) => `${FIXED[p.period] || 'Week of'} (${p.label}${p.is_partial ? ', so far' : ''})`

function Section({ title, items, empty }) {
  return (
    <div>
      <h4 className="text-sm font-semibold text-slate-800 mb-1.5">{title}</h4>
      {items?.length
        ? <ul className="list-disc pl-5 space-y-1 text-sm text-slate-700">{items.map((t, i) => <li key={i}>{t}</li>)}</ul>
        : <p className="text-sm text-slate-500">{empty}</p>}
    </div>
  )
}

function Metric({ label, value, hint }) {
  return (
    <div className="rounded-lg border border-slate-200 p-3">
      <p className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</p>
      <p className="mt-1 text-lg font-bold text-slate-900">{value}</p>
      {hint && <p className="text-xs text-slate-500">{hint}</p>}
    </div>
  )
}

function change(c) {
  if (c.change === null || c.change === undefined) return <span className="text-slate-500">{c.note}</span>
  const tone = c.change > 0 ? 'text-emerald-700' : c.change < 0 ? 'text-rose-700' : 'text-slate-600'
  return <span className={tone}>{pct(c.start, 1)} → {pct(c.end, 1)} ({c.change > 0 ? '+' : ''}{c.change} pts)</span>
}

function Report({ data }) {
  const m = data.metrics
  const r = data.report
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2">
        {data.status === 'complete' && <Badge tone="emerald">AI report · verified metrics</Badge>}
        {data.status === 'limited' && <Badge tone="amber">Limited history</Badge>}
        {data.status === 'fallback' && <Badge tone="amber">Fallback report · verified metrics only</Badge>}
        <Badge tone="slate">{data.subject_scope.label}</Badge>
        <Badge tone="slate">{data.period.label} ({data.period.timezone})</Badge>
      </div>
      {data.notice && <Alert tone="warning">{data.notice}</Alert>}

      <div>
        <h4 className="text-sm font-semibold text-slate-800 mb-1.5">Weekly Overview</h4>
        <p className="text-sm text-slate-700">{r.overview}</p>
      </div>

      <div>
        <h4 className="text-sm font-semibold text-slate-800 mb-2">Performance Metrics <span className="font-normal text-slate-500">(computed from your records)</span></h4>
        <div className="grid gap-3 grid-cols-2 lg:grid-cols-4">
          <Metric label="Graded assessments" value={m.graded_assessments} hint={`Average score ${pct(m.average_score, 1)}`} />
          <Metric label="RL activities completed" value={m.rl_activities_completed} hint={`${m.valid_rl_outcomes} valid outcome(s)`} />
          <Metric label="Avg learning gain" value={pct(m.average_learning_gain, 1)} hint="Normalised gain per activity" />
          <Metric label="Avg reward" value={num(m.average_reward)} hint={`${m.rewards_recorded} reward(s) recorded`} />
          <Metric label="Answers submitted" value={m.answers_submitted} hint={`Accuracy ${pct(m.answer_accuracy, 1)}`} />
          <Metric label="Active days" value={m.active_days} hint="Days with graded answers" />
          <Metric label="AI conversation checks" value={m.conversations_completed} />
        </div>
        {m.mastery?.length > 0 && (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="text-left text-xs text-slate-500"><th className="py-1">Subject</th><th>Overall mastery</th><th>Theoretical</th><th>Conceptual</th><th>Practical</th></tr></thead>
              <tbody>{m.mastery.map((x) => (
                <tr key={x.subject} className="border-t border-slate-100 align-top">
                  <td className="py-1.5 font-medium text-slate-800">{x.subject}</td><td>{change(x.overall)}</td>
                  <td>{change(x.theoretical_knowledge)}</td><td>{change(x.conceptual_understanding)}</td><td>{change(x.practical_skills)}</td>
                </tr>))}</tbody>
            </table>
          </div>
        )}
      </div>

      <div className="grid gap-5 md:grid-cols-2">
        <Section title="Learning Achievements" items={r.achievements} empty="No achievements recorded for this period." />
        <Section title="Strengths" items={r.strengths} empty="Not enough evidence to identify strengths yet." />
        <Section title="Areas for Improvement" items={r.improvements} empty="No weak areas identified from this period's evidence." />
        <Section title="Next Week's Learning Plan" items={r.next_week_plan} empty="—" />
      </div>

      <div>
        <h4 className="text-sm font-semibold text-slate-800 mb-1.5">Recommended Revision</h4>
        {r.revision?.length ? (
          <ul className="space-y-2">{r.revision.map((x, i) => (
            <li key={i} className="rounded-lg bg-slate-50 px-3 py-2 text-sm">
              <span className="font-medium text-slate-800">{x.topic}:</span> <span className="text-slate-700">{x.recommendation}</span>
              {x.source_refs?.length > 0 && <span className="ml-1 text-xs text-violet-700">[{x.source_refs.join(', ')}]</span>}
            </li>))}</ul>
        ) : <Alert tone="info">PDF-grounded revision recommendations are unavailable for this report (see Data Limitations).</Alert>}
      </div>

      <div>
        <h4 className="text-sm font-semibold text-slate-800 mb-1.5">PDF References</h4>
        {data.references?.length ? (
          <ul className="space-y-1 text-sm">{data.references.map((ref) => (
            <li key={ref.ref} className="flex items-start gap-2 text-slate-700">
              <BookOpen size={14} className="mt-0.5 text-violet-600 shrink-0" />
              <span>[{ref.ref}] <span className="font-medium">{ref.document_title}</span>, page {ref.page}</span>
            </li>))}</ul>
        ) : <p className="text-sm text-slate-500">No course PDF passages were used.</p>}
      </div>

      {data.limitations?.length > 0 && <Section title="Data Limitations" items={data.limitations} />}
    </div>
  )
}

export default function WeeklyProgressReport({ subjectId }) {
  const [periods, setPeriods] = useState([])
  const [choice, setChoice] = useState('current_week')
  const [state, setState] = useState({ phase: 'idle' })
  const requestId = useRef(0)

  useEffect(() => { // period options come from records only - no AI call
    let alive = true
    Students.progressReportPeriods(subjectId || undefined)
      .then((d) => alive && setPeriods(d.periods || []))
      .catch(() => alive && setPeriods([]))
    return () => { alive = false }
  }, [subjectId])

  useEffect(() => { // a changed subject or week invalidates any shown or in-flight report
    requestId.current += 1
    setState({ phase: 'idle' })
  }, [subjectId, choice])

  const selected = periods.find((p) => optionValue(p) === choice)

  const generate = async () => {
    const id = ++requestId.current
    setState({ phase: 'loading' })
    const [period, weekStart] = choice.startsWith('week:') ? ['week', choice.slice(5)] : [choice, null]
    try {
      const data = await Students.progressReport({ subject_id: subjectId || undefined, period, ...(weekStart ? { week_start: weekStart } : {}) })
      if (id === requestId.current) setState({ phase: 'done', data })
    } catch (e) {
      if (id === requestId.current) setState({ phase: 'error', message: errorMessage(e) })
    }
  }

  const busy = state.phase === 'loading'
  return (
    <Card>
      <CardHeader title="Weekly Progress Report" accent="ai" icon={FileText}
        subtitle="AI-written weekly note from your verified records, with revision advice grounded in your course PDFs" />
      <CardBody className="space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-end gap-3">
          <label className="block sm:w-96">
            <span className="block text-sm font-medium text-slate-700 mb-1">Reporting period</span>
            <Select value={choice} onChange={(e) => setChoice(e.target.value)} disabled={busy} aria-label="Reporting period">
              {(periods.length ? periods : [{ period: 'current_week', label: '…' }]).map((p) => (
                <option key={optionValue(p)} value={optionValue(p)}>{optionLabel(p)}</option>))}
            </Select>
          </label>
          <Button variant="ai" icon={Sparkles} loading={busy} disabled={busy} onClick={generate}>Generate Weekly Report</Button>
        </div>
        {selected && (
          <p className="flex items-center gap-1.5 text-xs text-slate-500">
            <CalendarRange size={14} /> {selected.label} · weeks run Monday to Sunday (UTC){selected.is_partial ? ' · in progress' : ''}
          </p>
        )}

        {state.phase === 'idle' && <p className="text-sm text-slate-500">Choose a period and select <span className="font-medium">Generate Weekly Report</span>. Reports are only generated when you ask.</p>}
        {busy && <AiWorking label="Generating your weekly progress report…" />}
        {state.phase === 'error' && (
          <Alert>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span>The report could not be generated: {state.message}</span>
              <Button variant="secondary" size="sm" icon={RotateCcw} onClick={generate}>Retry</Button>
            </div>
          </Alert>
        )}
        {state.phase === 'done' && state.data.status === 'no_activity' && (
          <EmptyState icon={CalendarRange} title="No learning activity in this period" message={state.data.notice} />
        )}
        {state.phase === 'done' && state.data.status !== 'no_activity' && <Report data={state.data} />}
      </CardBody>
    </Card>
  )
}
