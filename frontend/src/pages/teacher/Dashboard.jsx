import { AlertTriangle, BookOpen, ClipboardList, FileText, Map, Target, Users } from 'lucide-react'
import { Link } from 'react-router-dom'
import { TopicMasteryBars } from '../../components/Charts'
import { Alert, Badge, Card, CardBody, CardHeader, EmptyState, Loading, PageHeader, StatCard } from '../../components/ui'
import { useApi } from '../../hooks/useApi'
import { Teacher } from '../../services/api'
import { fmtDate, pct } from '../../utils/format'

export default function TeacherDashboard() {
  const { data: d, loading, error } = useApi(() => Teacher.dashboard())
  if (loading) return <Loading />
  if (error) return <Alert>{error}</Alert>
  const t = d.totals
  return (
    <>
      <PageHeader title="Teacher Dashboard" subtitle="Live overview of your subjects and students." />
      <div className="grid gap-4 grid-cols-2 lg:grid-cols-5 mb-6">
        <StatCard label="Students" value={t.students} icon={Users} />
        <StatCard label="Subjects" value={t.subjects} icon={BookOpen} tone="sky" />
        <StatCard label="Documents" value={t.documents} hint={`${t.documents_ready} indexed for RAG`} icon={FileText} tone="violet" />
        <StatCard label="Roadmaps to review" value={t.pending_roadmaps} icon={Map} tone="amber" />
        <StatCard label="Submissions" value={d.assignment_stats.submissions} hint={`avg ${pct(d.assignment_stats.avg_score)}`} icon={ClipboardList} tone="emerald" />
      </div>

      {t.subjects === 0 && (
        <Card className="mb-6"><EmptyState icon={BookOpen} title="Create your first subject" message="Add a subject with topics, then upload notes so the AI agents can ground their content."
          action={<Link to="/teacher/subjects" className="text-sm font-medium text-navy-700 hover:underline">Go to Subjects →</Link>} /></Card>
      )}

      <div className="grid gap-5 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader title="Learning plans awaiting approval" icon={Map} />
          <CardBody>
            {d.pending_roadmaps.length === 0 ? <p className="text-sm text-slate-500">No roadmaps pending review.</p> : (
              <div className="divide-y divide-slate-100">
                {d.pending_roadmaps.map((r) => (
                  <Link key={r.id} to={`/teacher/students/${r.student_id}`} className="flex flex-wrap items-center justify-between gap-2 py-2.5 px-2 rounded-lg hover:bg-slate-50">
                    <div><p className="text-sm font-medium">{r.student_name}</p><p className="text-xs text-slate-500">{r.subject_name} · v{r.version} · {r.duration_weeks} weeks · {fmtDate(r.created_at)}</p></div>
                    <Badge tone="amber">Review →</Badge>
                  </Link>
                ))}
              </div>
            )}
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Students needing support" icon={AlertTriangle} />
          <CardBody className="space-y-2 max-h-80 overflow-y-auto">
            {d.needs_support.length === 0 && <p className="text-sm text-slate-500">No students flagged.</p>}
            {d.needs_support.map((s) => (
              <Link key={s.student_id} to={`/teacher/students/${s.student_id}`} className="block rounded-lg border border-slate-200 px-3 py-2 hover:bg-slate-50">
                <p className="text-sm font-medium">{s.full_name}</p>
                <ul className="mt-1 space-y-0.5">{s.flags.map((f) => <li key={f} className="text-xs text-rose-700">• {f}</li>)}</ul>
              </Link>
            ))}
          </CardBody>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader title="Topic-wise knowledge gaps" subtitle="Average measured mastery across assessed students (weakest first)" icon={Target} />
          <CardBody>
            {d.topic_gaps.length === 0 ? <p className="text-sm text-slate-500">No assessment data yet.</p> : (
              <>
                <TopicMasteryBars topics={d.topic_gaps.map((g) => ({ name: `${g.topic_name}`, score: g.avg_score }))} />
                <p className="text-xs text-slate-500 mt-2">
                  {d.topic_gaps.filter((g) => g.struggling).map((g) => `${g.topic_name}: ${g.struggling}/${g.assessed} below 50%`).join(' · ')}
                </p>
              </>
            )}
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Performance by subject" icon={BookOpen} />
          <CardBody className="space-y-4">
            {d.performance.map((p) => (
              <div key={p.subject_id}>
                <div className="flex justify-between text-sm"><span className="font-medium">{p.subject_name}</span><span>{pct(p.avg_mastery)}</span></div>
                <p className="text-xs text-slate-500">{p.assessed}/{p.students} students assessed</p>
                <div className="mt-1.5 flex gap-1.5 text-[11px]">
                  <Badge tone="rose">Low {p.distribution.low}</Badge><Badge tone="amber">Medium {p.distribution.medium}</Badge><Badge tone="emerald">High {p.distribution.high}</Badge>
                </div>
              </div>
            ))}
            {d.performance.length === 0 && <p className="text-sm text-slate-500">No subjects yet.</p>}
          </CardBody>
        </Card>
        <Card className="lg:col-span-3">
          <CardHeader title="Assignment statistics" icon={ClipboardList} action={<Link to="/teacher/assignments" className="text-xs text-navy-600 hover:underline">Manage</Link>} />
          <CardBody className="flex flex-wrap gap-6 text-sm">
            {['draft', 'published', 'archived'].map((s) => <div key={s}><p className="text-xs uppercase text-slate-500">{s}</p><p className="text-xl font-bold">{d.assignment_stats.by_status[s] || 0}</p></div>)}
            <div><p className="text-xs uppercase text-slate-500">Submissions</p><p className="text-xl font-bold">{d.assignment_stats.submissions}</p></div>
            <div><p className="text-xs uppercase text-slate-500">Average score</p><p className="text-xl font-bold">{pct(d.assignment_stats.avg_score)}</p></div>
          </CardBody>
        </Card>
      </div>
    </>
  )
}
