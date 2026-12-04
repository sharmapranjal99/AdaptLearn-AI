import { ArrowRight, BrainCircuit, CheckCircle2, ClipboardCheck, ClipboardList, Library, Map, Rocket, Target, TrendingUp } from 'lucide-react'
import { Link } from 'react-router-dom'
import { MasteryTimeline, TopicMasteryBars } from '../../components/Charts'
import { MasteryBadge, RLExplanation, RoadmapStatusBadge } from '../../components/Domain'
import { Alert, Badge, Button, Card, CardBody, CardHeader, EmptyState, Loading, PageHeader, ProgressBar, StatCard } from '../../components/ui'
import { useApi } from '../../hooks/useApi'
import { Students } from '../../services/api'
import { fmtDate, pct, timeAgo } from '../../utils/format'

export default function StudentDashboard() {
  const { data: d, loading, error } = useApi(() => Students.dashboard())
  const { data: prog } = useApi(() => Students.progress())
  if (loading) return <Loading />
  if (error) return <Alert>{error}</Alert>

  if (!d.subjects.length) {
    return (
      <>
        <PageHeader title={`Welcome, ${d.full_name.split(' ')[0]}`} subtitle="Let's set up your learning." />
        <Card><EmptyState icon={Library} title="You're not enrolled in any subject yet"
          message="Enrol in a subject, then take the diagnostic assessment so the system can measure your knowledge level."
          action={<Link to="/student/subjects"><Button icon={Library}>Browse subjects</Button></Link>} /></Card>
      </>
    )
  }
  const needsDiagnostic = d.subjects.filter((s) => !s.evidence_count)
  const rec = d.recommendations[0]
  const series = prog?.mastery_series?.find((s) => s.points.length > 1)

  return (
    <>
      <PageHeader title={`Welcome back, ${d.full_name.split(' ')[0]}`} subtitle="Here's where your learning stands today."
        actions={<Link to="/student/activities"><Button variant="ai" icon={BrainCircuit}>Start next activity</Button></Link>} />

      {needsDiagnostic.length > 0 && (
        <Card className="mb-5 p-4 border-violet-200 flex flex-wrap items-center gap-3">
          <Rocket size={20} className="text-violet-600" />
          <p className="flex-1 text-sm text-slate-700">
            We don't have measured evidence for <b>{needsDiagnostic.map((s) => s.subject_name).join(', ')}</b> yet. Show what you know
            the way that suits you - chat with an AI teacher, tell us about yourself - or simply start learning.
          </p>
          <Link to="/student/start"><Button size="sm" variant="ai">Choose how to start</Button></Link>
        </Card>
      )}

      <div className="grid gap-4 grid-cols-2 lg:grid-cols-4 mb-6">
        <StatCard label="Overall mastery" value={pct(d.overall_mastery)} hint="Across enrolled subjects" icon={Target} />
        <StatCard label="Roadmap progress" value={pct(d.roadmap_percent)} hint="Items completed" icon={Map} tone="emerald" />
        <StatCard label="Activities completed" value={d.completed_activities} hint="RL-recommended" icon={CheckCircle2} tone="violet" />
        <StatCard label="Pending assignments" value={d.pending_assignments.length} icon={ClipboardList} tone="amber" />
      </div>

      <div className="grid gap-5 lg:grid-cols-3">
        <Card className="lg:col-span-2 border-violet-200">
          <CardHeader title="Recommended next activity" subtitle="Selected by the reinforcement-learning policy" icon={BrainCircuit} accent="ai"
            action={rec && <Link to={`/student/activities/${rec.activity_id}`}><Button size="sm" variant="ai">Start <ArrowRight size={14} /></Button></Link>} />
          <CardBody>
            {rec ? (
              <div>
                <div className="flex flex-wrap items-center gap-2 mb-2">
                  <Badge tone="violet">{rec.action_label}</Badge><Badge tone="sky">{rec.topic_name}</Badge>
                  {rec.explored && <Badge tone="amber">Exploration</Badge>}
                </div>
                <RLExplanation interaction={rec} compact />
              </div>
            ) : (
              <EmptyState icon={BrainCircuit} title="No pending recommendation"
                message="Ask the RL policy for your next best learning activity."
                action={<Link to="/student/activities"><Button variant="ai" size="sm">Get recommendation</Button></Link>} />
            )}
          </CardBody>
        </Card>

        <Card>
          <CardHeader title="Pending assignments" icon={ClipboardList} action={<Link to="/student/assignments" className="text-xs text-navy-600 hover:underline">View all</Link>} />
          <CardBody className="space-y-2">
            {d.pending_assignments.length === 0 && <p className="text-sm text-slate-500">Nothing pending. 🎉</p>}
            {d.pending_assignments.map((a) => (
              <Link key={a.id} to={`/student/assignments/${a.id}`} className="block rounded-lg border border-slate-200 px-3 py-2 hover:bg-slate-50">
                <p className="text-sm font-medium text-slate-800 truncate">{a.title}</p>
                <p className="text-xs text-slate-500">{a.question_count} questions · {a.status === 'personal' ? 'Self-practice' : 'From teacher'}{a.time_limit_minutes ? ` · ${a.time_limit_minutes} min` : ''}</p>
              </Link>
            ))}
          </CardBody>
        </Card>

        {d.subjects.map((s) => (
          <Card key={s.subject_id} className="lg:col-span-2">
            <CardHeader title={s.subject_name} subtitle={`${s.code} · ${s.evidence_count} graded answers`} icon={Library} action={<MasteryBadge value={s.overall_mastery} />} />
            <CardBody className="grid gap-5 md:grid-cols-2">
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-2">Measured topic mastery</p>
                {s.evidence_count ? <TopicMasteryBars topics={s.topic_scores} /> : <p className="text-sm text-slate-500">No measured evidence yet.</p>}
                <div className="mt-2 flex flex-wrap gap-1.5 text-[11px]">
                  <Badge tone="emerald">{s.knowledge_status?.measured || 0} measured</Badge>
                  <Badge tone="amber">{s.knowledge_status?.estimated || 0} estimated</Badge>
                  <Badge tone="slate">{s.knowledge_status?.unknown || 0} unknown</Badge>
                </div>
                {s.topic_scores.some((t) => t.status === 'estimated') && (
                  <p className="mt-1 text-xs text-amber-700">
                    Estimated (self-reported / records, not verified): {s.topic_scores.filter((t) => t.status === 'estimated').map((t) => `${t.name} ~${Math.round(t.estimate)}%`).join(', ')}
                  </p>
                )}
              </div>
              <div className="space-y-4">
                <div>
                  <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-1.5">Strengths</p>
                  <div className="flex flex-wrap gap-1.5">{s.strengths.length ? s.strengths.map((x) => <Badge key={x} tone="emerald">{x}</Badge>) : <span className="text-xs text-slate-400">Not enough evidence yet</span>}</div>
                </div>
                <div>
                  <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-1.5">Needs work</p>
                  <div className="flex flex-wrap gap-1.5">{s.weaknesses.length ? s.weaknesses.map((x) => <Badge key={x} tone="rose">{x}</Badge>) : <span className="text-xs text-slate-400">None identified</span>}</div>
                </div>
                <div>
                  <div className="flex items-center justify-between mb-1.5">
                    <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Roadmap</p>
                    {s.roadmap && <RoadmapStatusBadge status={s.roadmap.status} />}
                  </div>
                  {s.roadmap ? (
                    <>
                      <ProgressBar value={s.roadmap.percent} tone="emerald" showLabel />
                      <ul className="mt-2 space-y-1">
                        {s.roadmap.next_items.slice(0, 3).map((it) => (
                          <li key={it.item_id} className="text-xs text-slate-600 flex gap-1.5"><ArrowRight size={12} className="mt-0.5 text-slate-400" />{it.title}</li>
                        ))}
                      </ul>
                    </>
                  ) : <Link to="/student/roadmap" className="text-xs text-navy-600 hover:underline">Generate a roadmap →</Link>}
                </div>
              </div>
            </CardBody>
          </Card>
        ))}

        <Card>
          <CardHeader title="Recent assessments" icon={ClipboardCheck} />
          <CardBody className="space-y-2">
            {d.recent_assessments.length === 0 && <p className="text-sm text-slate-500">No completed assessments yet.</p>}
            {d.recent_assessments.map((a) => (
              <Link key={a.id} to={`/student/assessment/${a.id}`} className="flex items-center justify-between gap-2 rounded-lg px-2 py-1.5 hover:bg-slate-50">
                <div className="min-w-0"><p className="text-sm truncate">{a.title}</p><p className="text-xs text-slate-400">{fmtDate(a.completed_at)}</p></div>
                <span className="text-sm font-semibold text-slate-800">{pct(a.result?.overall_score)}</span>
              </Link>
            ))}
          </CardBody>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader title="Learning progress" subtitle="Profile snapshots after each graded activity" icon={TrendingUp} />
          <CardBody>
            {series ? <MasteryTimeline points={series.points} /> : <p className="text-sm text-slate-500">Progress charts appear after two or more graded activities.</p>}
          </CardBody>
        </Card>

        <Card>
          <CardHeader title="Activity history" icon={CheckCircle2} />
          <CardBody className="space-y-2">
            {d.recent_activities.length === 0 && <p className="text-sm text-slate-500">No activities yet.</p>}
            {d.recent_activities.map((a) => (
              <Link key={a.id} to={`/student/activities/${a.id}`} className="flex items-center justify-between gap-2 rounded-lg px-2 py-1.5 hover:bg-slate-50">
                <div className="min-w-0"><p className="text-sm truncate">{a.title}</p><p className="text-xs text-slate-400">{timeAgo(a.created_at)}</p></div>
                {a.status === 'completed' ? <Badge tone="emerald">reward {a.reward?.toFixed(2)}</Badge> : <Badge tone="amber">{a.status}</Badge>}
              </Link>
            ))}
          </CardBody>
        </Card>
      </div>
    </>
  )
}
