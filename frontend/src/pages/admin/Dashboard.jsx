import { Activity, BookOpen, BrainCircuit, CheckCircle2, Cpu, Database, FileText, GraduationCap, HeartPulse, Users, XCircle } from 'lucide-react'
import { SimpleBars } from '../../components/Charts'
import { Alert, Badge, Card, CardBody, CardHeader, Loading, PageHeader, StatCard } from '../../components/ui'
import { useApi } from '../../hooks/useApi'
import { Admin } from '../../services/api'
import { fmtDate, num, pct } from '../../utils/format'

function Health({ ok, label, detail }) {
  return (
    <div className="flex items-start gap-2.5 py-1.5">
      {ok ? <CheckCircle2 size={17} className="text-emerald-500 mt-0.5" /> : <XCircle size={17} className="text-rose-500 mt-0.5" />}
      <div><p className="text-sm font-medium">{label}</p><p className="text-xs text-slate-500">{detail}</p></div>
    </div>
  )
}

export default function AdminDashboard() {
  const { data: d, loading, error } = useApi(() => Admin.dashboard())
  const activity = useApi(() => Admin.activity())
  if (loading) return <Loading />
  if (error) return <Alert>{error}</Alert>
  const h = d.health
  return (
    <>
      <PageHeader title="Admin Dashboard" subtitle="Platform usage, AI activity and system health." />
      <div className="grid gap-4 grid-cols-2 lg:grid-cols-6 mb-6">
        <StatCard label="Users" value={d.users.total} hint={`${d.users.active} active`} icon={Users} />
        <StatCard label="Students" value={d.users.students} icon={GraduationCap} tone="sky" />
        <StatCard label="Teachers" value={d.users.teachers} icon={Users} tone="emerald" />
        <StatCard label="Subjects" value={d.subjects.total} hint={`${d.subjects.active} active`} icon={BookOpen} tone="amber" />
        <StatCard label="Documents" value={d.documents.total} hint={`${d.documents.chunks} chunks indexed`} icon={FileText} tone="violet" />
        <StatCard label="AI calls" value={d.ai.total_calls} hint={`success ${pct(d.ai.success_rate)}`} icon={Cpu} tone="violet" />
      </div>
      <div className="grid gap-5 lg:grid-cols-3">
        <Card>
          <CardHeader title="System health" icon={HeartPulse} />
          <CardBody>
            <Health ok={h.mongodb === 'ok'} label="MongoDB" detail={h.mongodb} />
            <Health ok={h.retrieval === 'ok'} label="Retrieval index (BM25 + TF-IDF on MongoDB)" detail={h.retrieval === 'ok' ? `${h.indexed_chunks} indexed chunks` : h.retrieval} />
            <Health ok={h.groq_configured} label="Groq LLM" detail={h.groq_configured ? `model ${h.groq_model}` : 'GROQ_API_KEY not configured — AI features return 503'} />
            <Health ok={h.ai_failures_last_hour === 0} label="AI reliability (last hour)" detail={`${h.ai_calls_last_hour} calls, ${h.ai_failures_last_hour} failures`} />
            <Health ok={h.documents_failed === 0} label="Document ingestion" detail={`${h.documents_processing} processing, ${h.documents_failed} failed`} />
            <p className="text-xs text-slate-500 mt-2">RL strategy: <Badge tone="violet">{h.rl_strategy}</Badge></p>
          </CardBody>
        </Card>
        <Card className="lg:col-span-2">
          <CardHeader title="AI calls per day (last 14 days)" icon={Cpu} accent="ai" />
          <CardBody>{d.ai.daily.length ? <SimpleBars data={d.ai.daily} xKey="date" yKey="calls" name="LLM calls" /> : <p className="text-sm text-slate-500">No AI calls recorded yet.</p>}</CardBody>
        </Card>
        <Card>
          <CardHeader title="Learning activity" icon={Activity} />
          <CardBody className="space-y-2 text-sm">
            {Object.entries({ 'Assessments completed': d.learning.assessments_completed, 'Assignments': d.learning.assignments,
              'Submissions': d.learning.submissions, 'RL activities completed': d.learning.activities_completed, 'Active roadmaps': d.learning.roadmaps })
              .map(([k, v]) => <div key={k} className="flex justify-between"><span className="text-slate-500">{k}</span><b>{v}</b></div>)}
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="RL policy" icon={BrainCircuit} accent="ai" />
          <CardBody className="text-sm space-y-1.5">
            <p>{d.rl.has_learned ? `${d.rl.feedback_events} real outcomes observed.` : 'No outcome feedback yet.'}</p>
            {d.rl.actions.map((a) => <div key={a.label} className="flex justify-between text-xs"><span>{a.label}</span><span>{a.observed ? `${num(a.avg_reward)} (n=${a.observed})` : '—'}</span></div>)}
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Recent system activity" icon={Database} />
          <CardBody className="space-y-2 max-h-72 overflow-y-auto">
            {activity.data?.length === 0 && <p className="text-sm text-slate-500">No activity yet.</p>}
            {activity.data?.map((e, i) => <div key={i} className="text-xs"><p className="text-slate-700">{e.text}</p><p className="text-slate-400">{fmtDate(e.at, true)}</p></div>)}
          </CardBody>
        </Card>
        <Card className="lg:col-span-3">
          <CardHeader title="New registrations (last 14 days)" icon={Users} />
          <CardBody>{d.signups.length ? <SimpleBars data={d.signups} xKey="date" yKey="count" name="Sign-ups" /> : <p className="text-sm text-slate-500">No registrations in the last 14 days.</p>}</CardBody>
        </Card>
      </div>
    </>
  )
}
