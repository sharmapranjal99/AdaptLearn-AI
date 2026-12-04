import { ClipboardList, Clock, Send, Sparkles } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { EvaluationSummary, SubjectPicker, useSubject } from '../../components/Domain'
import { QuestionForm, QuestionResults, toAnswerPayload } from '../../components/Questions'
import { AiWorking, Alert, Badge, Button, Card, CardBody, CardHeader, EmptyState, Field, Loading, MultiToggle, PageHeader, Select, StatCard } from '../../components/ui'
import { useApi } from '../../hooks/useApi'
import { Assignments, errorMessage } from '../../services/api'
import { QTYPE_LABELS, fmtDate, pct } from '../../utils/format'

const TYPE_OPTIONS = Object.entries(QTYPE_LABELS).map(([value, label]) => ({ value, label }))

function Generator({ onCreated }) {
  const [subjectId, setSubjectId] = useState('')
  const { data: subject } = useSubject(subjectId)
  const [form, setForm] = useState({ topic_ids: [], difficulty: 'auto', question_count: 5, question_types: ['mcq', 'conceptual', 'problem_solving'], time_limit_minutes: 30 })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  useEffect(() => setForm((f) => ({ ...f, topic_ids: subject?.topics?.slice(0, 1).map((t) => t.id) || [] })), [subject])
  const go = async () => {
    setBusy(true)
    setErr('')
    try { onCreated(await Assignments.generate({ subject_id: subjectId, ...form })) } catch (e) { setErr(errorMessage(e)) } finally { setBusy(false) }
  }
  if (busy) return <Card><AiWorking label="Assignment Generation Agent is creating your practice set…" /></Card>
  return (
    <Card>
      <CardHeader title="Generate a practice assignment" subtitle="Adapted to your measured mastery; avoids questions you've already seen" icon={Sparkles} accent="ai" />
      <CardBody className="space-y-4">
        <Alert>{err}</Alert>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Subject"><SubjectPicker value={subjectId} onChange={setSubjectId} /></Field>
          <Field label="Difficulty"><Select value={form.difficulty} onChange={(e) => setForm({ ...form, difficulty: e.target.value })}>
            <option value="auto">Adaptive</option><option value="beginner">Beginner</option><option value="intermediate">Intermediate</option><option value="advanced">Advanced</option>
          </Select></Field>
        </div>
        {subject && <Field label="Topics"><MultiToggle options={subject.topics.map((t) => ({ value: t.id, label: t.name }))} value={form.topic_ids} onChange={(v) => setForm({ ...form, topic_ids: v.slice(0, 6) })} /></Field>}
        <Field label="Question types"><MultiToggle options={TYPE_OPTIONS} value={form.question_types} onChange={(v) => setForm({ ...form, question_types: v })} /></Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Number of questions"><Select value={form.question_count} onChange={(e) => setForm({ ...form, question_count: +e.target.value })}>{[3, 5, 8, 10, 15].map((n) => <option key={n}>{n}</option>)}</Select></Field>
          <Field label="Time limit"><Select value={form.time_limit_minutes} onChange={(e) => setForm({ ...form, time_limit_minutes: +e.target.value })}>{[10, 20, 30, 45, 60, 90].map((n) => <option key={n} value={n}>{n} minutes</option>)}</Select></Field>
        </div>
        <Button variant="ai" icon={Sparkles} disabled={!subjectId || !form.topic_ids.length || !form.question_types.length} onClick={go}>Generate</Button>
      </CardBody>
    </Card>
  )
}

function Timer({ minutes, started }) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t) }, [])
  const left = minutes * 60 - Math.floor((now - started) / 1000)
  const over = left < 0
  const m = Math.floor(Math.abs(left) / 60), s = Math.abs(left) % 60
  return <Badge tone={over ? 'rose' : left < 120 ? 'amber' : 'slate'}><Clock size={12} />{over ? 'Over time ' : ''}{m}:{String(s).padStart(2, '0')}</Badge>
}

function Take({ assignment, onSubmitted }) {
  const [answers, setAnswers] = useState({})
  const [started] = useState(Date.now())
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const submit = async () => {
    setBusy(true)
    setErr('')
    try {
      onSubmitted(await Assignments.submit({ assignment_id: assignment.id, answers: toAnswerPayload(assignment.questions, answers),
        time_spent_seconds: Math.round((Date.now() - started) / 1000) }))
    } catch (e) { setErr(errorMessage(e)) } finally { setBusy(false) }
  }
  if (busy) return <Card><AiWorking label="Evaluating your answers against the rubric…" /></Card>
  return (
    <div className="space-y-4">
      <Card className="p-4 flex flex-wrap items-center justify-between gap-3">
        <div><p className="font-semibold">{assignment.title}</p><p className="text-xs text-slate-500">{assignment.questions.length} questions · {assignment.difficulty}</p></div>
        <div className="flex items-center gap-3">{assignment.time_limit_minutes && <Timer minutes={assignment.time_limit_minutes} started={started} />}<Button icon={Send} onClick={submit}>Submit</Button></div>
      </Card>
      <Alert>{err}</Alert>
      <QuestionForm questions={assignment.questions} answers={answers} onChange={setAnswers} />
      <Button icon={Send} className="w-full" onClick={submit}>Submit assignment</Button>
    </div>
  )
}

function Detail({ id }) {
  const { data, loading, error, setData } = useApi(() => Assignments.get(id), [id])
  if (loading) return <Loading />
  if (error) return <Alert>{error}</Alert>
  if (!data.submission) return <Take assignment={data} onSubmitted={setData} />
  const r = data.submission.result
  return (
    <div className="space-y-5">
      {data.warnings?.length > 0 && <Alert tone="warning">{data.warnings.join(' ')}</Alert>}
      <div className="grid gap-4 grid-cols-2 lg:grid-cols-4">
        <StatCard label="Score" value={pct(r.overall_score)} />
        <StatCard label="Points" value={`${r.total_awarded}/${r.total_max}`} />
        <StatCard label="Answered" value={`${r.attempted}/${r.total}`} />
        <StatCard label="Submitted" value={fmtDate(data.submission.created_at)} hint={data.submission.late ? 'Submitted after time limit' : undefined} />
      </div>
      <EvaluationSummary summary={r.summary} comparison={r.comparison} />
      <QuestionResults items={r.items} questions={data.questions} />
    </div>
  )
}

export default function StudentAssignments() {
  const { id } = useParams()
  const navigate = useNavigate()
  const { data, loading, error } = useApi(() => Assignments.list(), [id])
  return (
    <>
      <PageHeader title="Assignments" subtitle="Teacher-published assignments and your personalised practice sets."
        actions={id && <Link to="/student/assignments"><Button variant="secondary" size="sm">All assignments</Button></Link>} />
      {id ? <Detail id={id} /> : (
        <div className="grid gap-5 lg:grid-cols-5">
          <div className="lg:col-span-2"><Generator onCreated={(a) => navigate(`/student/assignments/${a.id}`)} /></div>
          <Card className="lg:col-span-3">
            <CardHeader title="Your assignments" icon={ClipboardList} />
            <CardBody>
              <Alert>{error}</Alert>
              {loading ? <Loading /> : !data?.length ? <EmptyState icon={ClipboardList} title="No assignments yet" message="Generate a practice set or wait for your teacher to publish one." /> : (
                <div className="divide-y divide-slate-100">
                  {data.map((a) => (
                    <Link key={a.id} to={`/student/assignments/${a.id}`} className="flex flex-wrap items-center justify-between gap-2 py-3 hover:bg-slate-50 px-2 rounded-lg">
                      <div className="min-w-0">
                        <p className="text-sm font-medium text-slate-800">{a.title}</p>
                        <p className="text-xs text-slate-500">{a.question_count} questions · {a.difficulty} · {fmtDate(a.created_at)}</p>
                      </div>
                      <div className="flex items-center gap-2">
                        <Badge tone={a.status === 'personal' ? 'violet' : 'navy'}>{a.status === 'personal' ? 'Self-practice' : 'Teacher'}</Badge>
                        {a.submitted ? <Badge tone="emerald">{pct(a.score)}</Badge> : <Badge tone="amber">To do</Badge>}
                      </div>
                    </Link>
                  ))}
                </div>
              )}
            </CardBody>
          </Card>
        </div>
      )}
    </>
  )
}
