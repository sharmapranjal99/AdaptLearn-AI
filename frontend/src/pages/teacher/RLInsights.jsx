import { BrainCircuit, FlaskConical, Layers, MessageCircle, Scale, TrendingUp, Users } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ActivityRewardBars, InitialCurrentBars, MethodBars } from '../../components/Charts'
import { SubjectPicker } from '../../components/Domain'
import { Alert, Badge, Card, CardBody, CardHeader, EmptyState, Loading, PageHeader, StatCard } from '../../components/ui'
import { useAuth } from '../../context/AuthContext'
import { useApi } from '../../hooks/useApi'
import { Teacher } from '../../services/api'
import { METHOD_LABELS, num, pct } from '../../utils/format'

const BANDS = ['unknown', 'low', 'medium', 'high']
const Empty = ({ text }) => <p className="text-sm text-slate-500 py-4">{text}</p>

export default function RLInsights() {
  const { user } = useAuth()
  const [subjectId, setSubjectId] = useState('')
  const { data: d, loading, error } = useApi(() => Teacher.insights(subjectId || undefined), [subjectId])
  const base = user.role === 'admin' ? '/admin' : '/teacher'

  return (
    <>
      <PageHeader title="Learning & RL Insights"
        subtitle="What students actually know, how it was measured, and which learning activities produce real learning gains."
        actions={<SubjectPicker value={subjectId} onChange={setSubjectId} allowEmpty scope={user.role === 'admin' ? 'all' : 'mine'} className="w-60" />} />
      <Alert className="mb-4">{error}</Alert>
      {loading ? <Loading /> : !d ? null : (() => {
        const g = d.rl
        const notUsed = Object.entries(g.outcomes_not_used || {})
        return (
          <div className="space-y-5">
            <Alert tone={g.has_learned ? 'ai' : 'warning'}>{g.learning_status}</Alert>
            <div className="grid gap-4 grid-cols-2 lg:grid-cols-4">
              <StatCard label="Students in scope" value={d.scope.students} hint={`${d.scope.subjects} subject(s)`} icon={Users} />
              <StatCard label="Valid RL outcomes" value={g.valid_outcomes} hint="Your students; used to update the policy" icon={Scale} tone="violet" />
              <StatCard label="Policy updates (global)" value={`${g.total_feedback_events} · v${g.policy_version}`} hint={`${g.strategy === 'linucb' ? 'LinUCB' : 'ε-greedy'} shared policy`} icon={BrainCircuit} tone="sky" />
              <StatCard label="Avg learning gain" value={d.rl_avg_learning_gain === null ? '—' : `${(d.rl_avg_learning_gain * 100).toFixed(0)}%`} hint="Normalised gain, valid outcomes" icon={TrendingUp} tone="emerald" />
              <StatCard label="Pending recommendations" value={g.pending_recommendations} hint="Awaiting a student outcome" tone="amber" />
              <StatCard label="Delayed retention measured" value={g.retention.measured} hint={g.retention.avg_retention === null ? 'No delayed reassessments yet' : `avg retention ${pct(g.retention.avg_retention * 100)}`} tone="emerald" />
              <StatCard label="Outcomes not used for RL" value={notUsed.reduce((a, [, n]) => a + n, 0)}
                hint={notUsed.length ? notUsed.map(([k, n]) => `${n} ${k.replace('_', ' ')}`).join(', ') : 'No baseline / no attempt'} tone="rose" />
              <StatCard label="Conversations" value={(d.conversational_sessions.completed || 0)} hint={`${d.conversational_sessions.active || 0} active · ${d.conversational_sessions.abandoned || 0} skipped`} icon={MessageCircle} tone="violet" />
            </div>

            <div className="grid gap-5 lg:grid-cols-2">
              <Card>
                <CardHeader title="Assessment method distribution" subtitle="Graded answers per method (measured evidence only)" icon={Layers} />
                <CardBody>
                  {d.methods.length ? (
                    <>
                      <MethodBars methods={d.methods} />
                      <table className="w-full text-sm mt-3">
                        <thead><tr className="text-left text-xs text-slate-500"><th className="py-1">Method</th><th>Answers</th><th>Students</th><th>Avg score</th></tr></thead>
                        <tbody>{d.methods.map((m) => (
                          <tr key={m.method} className="border-t border-slate-100"><td className="py-1.5">{m.label}</td><td>{m.answers}</td><td>{m.students}</td><td className="font-medium">{pct(m.avg_score)}</td></tr>
                        ))}</tbody>
                      </table>
                    </>
                  ) : <EmptyState icon={Layers} title="No graded evidence yet" message="Analytics appear once students complete conversations, assignments, activities or diagnostics." />}
                </CardBody>
              </Card>
              <Card>
                <CardHeader title="Evidence sources" subtitle="Where measured knowledge came from (events = sessions / submissions / activities)" icon={FlaskConical} />
                <CardBody>
                  {d.sources.length ? (
                    <table className="w-full text-sm">
                      <thead><tr className="text-left text-xs text-slate-500"><th className="py-1">Source</th><th>Events</th><th>Answers</th><th>Avg score</th></tr></thead>
                      <tbody>{d.sources.map((s) => (
                        <tr key={s.source} className="border-t border-slate-100"><td className="py-1.5">{s.label}</td><td>{s.events}</td><td>{s.answers}</td><td>{pct(s.avg_score)}</td></tr>
                      ))}</tbody>
                    </table>
                  ) : <Empty text="No evidence recorded yet." />}
                </CardBody>
              </Card>

              <Card className="lg:col-span-2">
                <CardHeader title="Initial vs current knowledge by topic" subtitle="Average first measured score vs current measured mastery (students with evidence only)" icon={TrendingUp} />
                <CardBody>
                  {d.topics.some((t) => t.avg_current !== null) ? <InitialCurrentBars topics={d.topics} /> : <Empty text="No measured topic knowledge yet." />}
                  {d.topics.length > 0 && (
                    <div className="overflow-x-auto mt-3">
                      <table className="w-full text-sm">
                        <thead><tr className="text-left text-xs text-slate-500">
                          <th className="py-1">Topic</th><th>Initial</th><th>Current</th><th>Change</th><th>Measured / estimated / unknown</th>
                          <th>Self-reported prior <span className="font-normal">(not verified)</span></th>
                        </tr></thead>
                        <tbody>{d.topics.map((t) => (
                          <tr key={t.topic_id} className="border-t border-slate-100">
                            <td className="py-1.5">{t.topic_name}</td><td>{pct(t.avg_initial)}</td><td className="font-medium">{pct(t.avg_current)}</td>
                            <td>{t.avg_improvement === null ? '—' : <span className={t.avg_improvement >= 0 ? 'text-emerald-600' : 'text-rose-600'}>{t.avg_improvement >= 0 ? '+' : ''}{t.avg_improvement}</span>}</td>
                            <td><Badge tone="emerald">{t.status.measured}</Badge> <Badge tone="amber">{t.status.estimated}</Badge> <Badge>{t.status.unknown}</Badge></td>
                            <td className="text-amber-700 italic">{t.avg_self_reported_prior === null ? <span className="text-slate-300 not-italic">—</span> : `${pct(t.avg_self_reported_prior)} (${t.students_with_prior})`}</td>
                          </tr>))}</tbody>
                      </table>
                    </div>
                  )}
                </CardBody>
              </Card>

              <Card>
                <CardHeader title="Activity effectiveness" subtitle="Average reward per activity - valid outcomes of your students" icon={BrainCircuit} accent="ai" />
                <CardBody>{g.valid_outcomes ? <ActivityRewardBars actions={g.actions} /> : <Empty text="No valid learning outcomes yet - nothing to show without real feedback." />}</CardBody>
              </Card>
              <Card>
                <CardHeader title="Reward by learner mastery band" subtitle="The same activity can work differently at different levels" />
                <CardBody className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead><tr className="text-left text-xs text-slate-500"><th className="py-1">Activity</th>{BANDS.map((b) => <th key={b} className="capitalize">{b}</th>)}<th>Avg gain</th></tr></thead>
                    <tbody>{g.actions.map((a) => (
                      <tr key={a.action} className="border-t border-slate-100">
                        <td className="py-1.5">{a.code}. {a.label}</td>
                        {BANDS.map((b) => <td key={b}>{a.by_band[b] ? <span>{num(a.by_band[b].avg_reward)} <span className="text-xs text-slate-400">n={a.by_band[b].n}</span></span> : <span className="text-slate-300">—</span>}</td>)}
                        <td>{a.avg_learning_gain === null ? '—' : `${(a.avg_learning_gain * 100).toFixed(0)}%`}</td>
                      </tr>))}</tbody>
                  </table>
                </CardBody>
              </Card>

              <Card className="lg:col-span-2">
                <CardHeader title="Student learning history" subtitle="Measured knowledge and evidence per student" icon={Users} />
                <CardBody className="overflow-x-auto">
                  {d.students.length === 0 ? <Empty text="No students in scope." /> : (
                    <table className="w-full text-sm">
                      <thead><tr className="text-left text-xs text-slate-500"><th className="py-1">Student</th><th>Initial</th><th>Current</th><th>Evidence by method</th><th>RL outcomes (valid)</th><th>Avg reward</th></tr></thead>
                      <tbody>{d.students.map((s) => (
                        <tr key={`${s.student_id}-${s.subject_id}`} className="border-t border-slate-100 align-top">
                          <td className="py-1.5"><Link to={`${base}/students/${s.student_id}`} className="text-navy-700 hover:underline">{s.full_name}</Link></td>
                          <td>{pct(s.initial_mastery)}</td>
                          <td className="font-medium">{s.current_mastery === null ? (s.estimated_only ? <Badge tone="amber">Estimated only</Badge> : <Badge>Unknown</Badge>) : pct(s.current_mastery)}</td>
                          <td className="text-xs text-slate-600">{Object.entries(s.evidence_by_method).map(([k, n]) => `${METHOD_LABELS[k]}: ${n}`).join(' · ') || '—'}</td>
                          <td>{s.rl_outcomes} ({s.rl_valid_outcomes})</td><td>{num(s.avg_reward)}</td>
                        </tr>))}</tbody>
                    </table>
                  )}
                </CardBody>
              </Card>
            </div>
            <div className="text-xs text-slate-500 space-y-1">{Object.values(d.notes).map((n) => <p key={n}>• {n}</p>)}
              <p>• Reward = 0.6 × normalised learning gain + 0.2 × completion + 0.2 × delayed retention; outcomes without a measured baseline are recorded but never used to update the policy.</p>
            </div>
          </div>
        )
      })()}
    </>
  )
}
