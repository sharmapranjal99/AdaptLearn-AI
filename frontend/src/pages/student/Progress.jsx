import { Activity, BarChart3, BrainCircuit, CalendarDays, LineChart } from 'lucide-react'
import { useState } from 'react'
import { MasteryTimeline, PrePostBars, ScoreTimeline, SimpleBars } from '../../components/Charts'
import { SubjectPicker } from '../../components/Domain'
import WeeklyProgressReport from '../../components/WeeklyProgressReport'
import { Alert, Card, CardBody, CardHeader, Loading, PageHeader, StatCard } from '../../components/ui'
import { useApi } from '../../hooks/useApi'
import { Students } from '../../services/api'
import { fmtDate, num, pct } from '../../utils/format'

export default function StudentProgress() {
  const [subjectId, setSubjectId] = useState('')
  const { data, loading, error } = useApi(() => Students.progress(subjectId || undefined), [subjectId])
  const series = data?.mastery_series?.[0]
  const rewards = data?.activity_rewards || []
  const gains = rewards.map((r) => r.gain).filter((g) => g !== null && g !== undefined)
  const scored = [...(data?.assessments || []), ...(data?.submissions || [])].filter((x) => x.score !== null && x.score !== undefined)
    .sort((a, b) => new Date(a.at) - new Date(b.at))

  return (
    <>
      <PageHeader title="Progress & Analytics" subtitle="All charts are computed from your real graded work."
        actions={<SubjectPicker value={subjectId} onChange={setSubjectId} className="w-64" allowEmpty />} />
      <Alert>{error}</Alert>
      {loading ? <Loading /> : (
        <div className="space-y-5">
          <div className="grid gap-4 grid-cols-2 lg:grid-cols-4">
            <StatCard label="Graded assessments" value={(data.assessments || []).length + (data.submissions || []).length} icon={BarChart3} />
            <StatCard label="RL activities completed" value={rewards.length} icon={BrainCircuit} tone="violet" />
            <StatCard label="Avg learning gain" value={gains.length ? pct((100 * gains.reduce((a, b) => a + b, 0)) / gains.length) : '—'} hint="Normalised gain per activity" icon={Activity} tone="emerald" />
            <StatCard label="Avg reward" value={rewards.length ? num(rewards.reduce((a, r) => a + (r.reward || 0), 0) / rewards.length) : '—'} icon={LineChart} tone="amber" />
          </div>
          <WeeklyProgressReport subjectId={subjectId} />
          <div className="grid gap-5 lg:grid-cols-2">
            <Card className="lg:col-span-2">
              <CardHeader title={`Mastery over time${series?.subject_name ? ` · ${series.subject_name}` : ''}`} subtitle="Profile snapshots after each graded event" icon={LineChart} />
              <CardBody>{series?.points?.length > 1 ? <MasteryTimeline points={series.points} /> : <p className="text-sm text-slate-500">Needs at least two graded events.</p>}</CardBody>
            </Card>
            <Card>
              <CardHeader title="Assessment & assignment scores" icon={BarChart3} />
              <CardBody>{scored.length ? <ScoreTimeline data={scored} /> : <p className="text-sm text-slate-500">No graded work yet.</p>}</CardBody>
            </Card>
            <Card>
              <CardHeader title="Before vs after each RL activity" subtitle="Topic score before the activity vs the activity's check score" icon={BrainCircuit} />
              <CardBody>{rewards.length ? <PrePostBars rows={rewards} /> : <p className="text-sm text-slate-500">Complete an RL-recommended activity to see this.</p>}</CardBody>
            </Card>
            <Card className="lg:col-span-2">
              <CardHeader title="Daily practice (last 30 days)" subtitle="Answers submitted per day" icon={CalendarDays} />
              <CardBody>{data.daily_activity?.length ? <SimpleBars data={data.daily_activity} xKey="date" yKey="answers" name="Answers" /> : <p className="text-sm text-slate-500">No activity in the last 30 days.</p>}</CardBody>
            </Card>
            {rewards.length > 0 && (
              <Card className="lg:col-span-2">
                <CardHeader title="Activity log" icon={Activity} />
                <CardBody className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead><tr className="text-left text-xs text-slate-500"><th className="py-1">Date</th><th>Topic</th><th>Activity</th><th>Before</th><th>After</th><th>Gain</th><th>Reward</th></tr></thead>
                    <tbody>{[...rewards].reverse().map((r, i) => (
                      <tr key={i} className="border-t border-slate-100">
                        <td className="py-1.5">{fmtDate(r.at)}</td><td>{r.topic}</td><td>{r.action.replaceAll('_', ' ')}</td>
                        <td>{pct(r.pre)}</td><td>{pct(r.post)}</td><td>{r.gain === null ? '—' : `${(r.gain * 100).toFixed(0)}%`}</td><td>{num(r.reward)}</td>
                      </tr>))}</tbody>
                  </table>
                </CardBody>
              </Card>
            )}
          </div>
        </div>
      )}
    </>
  )
}
