import { ClipboardCheck, History, Map, Send, Sparkles, Target } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { TopicMasteryBars } from '../../components/Charts'
import { EvaluationSummary, SubjectPicker, WorkflowTrace, useSubject } from '../../components/Domain'
import { QuestionForm, QuestionResults, toAnswerPayload } from '../../components/Questions'
import { AiWorking, Alert, Badge, Button, Card, CardBody, CardHeader, Field, Loading, MultiToggle, PageHeader, Select, StatCard } from '../../components/ui'
import { useApi } from '../../hooks/useApi'
import { Assessments, errorMessage } from '../../services/api'
import { QTYPE_LABELS, fmtDate, pct } from '../../utils/format'

const TYPE_OPTIONS = Object.entries(QTYPE_LABELS).map(([value, label]) => ({ value, label }))

function Setup() {
  const navigate = useNavigate()
  const [subjectId, setSubjectId] = useState('')
  const { data: subject } = useSubject(subjectId)
  const [topicIds, setTopicIds] = useState([])
  const [difficulty, setDifficulty] = useState('auto')
  const [perTopic, setPerTopic] = useState(4)
  const [types, setTypes] = useState(['mcq', 'conceptual', 'scenario', 'problem_solving'])
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const history = useApi(() => Assessments.history())

  useEffect(() => { setTopicIds(subject?.topics?.map((t) => t.id).slice(0, 3) || []) }, [subject])

  const start = async () => {
    setBusy(true)
    setErr('')
    try {
      const a = await Assessments.generate({ subject_id: subjectId, topic_ids: topicIds, difficulty, questions_per_topic: perTopic, question_types: types })
      navigate(`/student/assessment/${a.id}`, { state: { assessment: a } })
    } catch (e) { setErr(errorMessage(e)) } finally { setBusy(false) }
  }

  if (busy) return <Card><AiWorking label="Assignment Generation Agent is writing your diagnostic from the course material…" /></Card>
  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <Card className="lg:col-span-2">
        <CardHeader title="New diagnostic assessment" subtitle="Measures theoretical, conceptual and practical understanding per topic" icon={ClipboardCheck} />
        <CardBody className="space-y-4">
          <Alert>{err}</Alert>
          <Field label="Subject"><SubjectPicker value={subjectId} onChange={setSubjectId} /></Field>
          {subject && (
            <Field label="Topics to assess" hint="Up to 8 topics.">
              <MultiToggle options={subject.topics.map((t) => ({ value: t.id, label: t.name }))} value={topicIds} onChange={(v) => setTopicIds(v.slice(0, 8))} />
            </Field>
          )}
          <Field label="Question types"><MultiToggle options={TYPE_OPTIONS} value={types} onChange={setTypes} /></Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Difficulty" hint="Adaptive picks per-topic difficulty from your measured mastery (beginner if unknown).">
              <Select value={difficulty} onChange={(e) => setDifficulty(e.target.value)}>
                <option value="auto">Adaptive (recommended)</option><option value="beginner">Beginner</option>
                <option value="intermediate">Intermediate</option><option value="advanced">Advanced</option>
              </Select>
            </Field>
            <Field label="Questions per topic">
              <Select value={perTopic} onChange={(e) => setPerTopic(+e.target.value)}>{[2, 3, 4, 5, 6].map((n) => <option key={n}>{n}</option>)}</Select>
            </Field>
          </div>
          <Alert tone="info">Rate your confidence after each answer. Confidence is used to detect misconceptions — it never counts as knowledge.</Alert>
          <Button icon={Sparkles} variant="ai" disabled={!subjectId || !topicIds.length || !types.length} onClick={start}>Generate assessment</Button>
        </CardBody>
      </Card>
      <Card>
        <CardHeader title="History" icon={History} />
        <CardBody className="space-y-1">
          {history.data?.length === 0 && <p className="text-sm text-slate-500">No assessments yet.</p>}
          {history.data?.map((a) => (
            <Link key={a.id} to={`/student/assessment/${a.id}`} className="flex items-center justify-between gap-2 rounded-lg px-2 py-1.5 hover:bg-slate-50">
              <div className="min-w-0"><p className="text-sm truncate">{a.title}</p><p className="text-xs text-slate-400">{fmtDate(a.created_at)}</p></div>
              {a.status === 'completed' ? <span className="text-sm font-semibold">{pct(a.result?.overall_score)}</span> : <Badge tone="amber">In progress</Badge>}
            </Link>
          ))}
        </CardBody>
      </Card>
    </div>
  )
}

function Take({ assessment, onDone }) {
  const [answers, setAnswers] = useState({})
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [started] = useState(Date.now())
  const answered = assessment.questions.filter((q) => answers[q.id]?.answer !== undefined && answers[q.id]?.answer !== '').length
  const submit = async () => {
    if (answered < assessment.questions.length && !window.confirm(`${assessment.questions.length - answered} question(s) unanswered. Submit anyway?`)) return
    setBusy(true)
    setErr('')
    try {
      onDone(await Assessments.submit({ assessment_id: assessment.id, answers: toAnswerPayload(assessment.questions, answers),
        time_spent_seconds: Math.round((Date.now() - started) / 1000) }))
    } catch (e) { setErr(errorMessage(e)) } finally { setBusy(false) }
  }
  if (busy) return <Card><AiWorking label="Evaluating answers, updating your profile and planning your roadmap…" /></Card>
  return (
    <div className="space-y-4">
      <Card className="p-4 flex flex-wrap items-center justify-between gap-3 sticky top-0 z-10">
        <div><p className="font-semibold">{assessment.title}</p><p className="text-xs text-slate-500">{answered}/{assessment.questions.length} answered</p></div>
        <Button icon={Send} onClick={submit}>Submit assessment</Button>
      </Card>
      <Alert>{err}</Alert>
      <QuestionForm questions={assessment.questions} answers={answers} onChange={setAnswers} />
      <Button icon={Send} onClick={submit} className="w-full">Submit assessment</Button>
    </div>
  )
}

function Report({ a }) {
  const r = a.result
  const topics = Object.entries(r.topic_scores).map(([id, t]) => ({ id, name: t.name, score: t.score }))
  return (
    <div className="space-y-5">
      {a.warnings?.length > 0 && <Alert tone="warning">{a.warnings.join(' ')}</Alert>}
      {a.roadmap_created && (
        <Alert tone="success">Your personalised learning roadmap has been generated and sent to your teacher for review. <Link to="/student/roadmap" className="font-semibold underline">View roadmap</Link></Alert>
      )}
      <div className="grid gap-4 grid-cols-2 lg:grid-cols-4">
        <StatCard label="Overall score" value={pct(r.overall_score)} icon={Target} />
        <StatCard label="Points" value={`${r.total_awarded}/${r.total_max}`} />
        <StatCard label="Answered" value={`${r.attempted}/${r.total}`} />
        <StatCard label="Completed" value={fmtDate(a.completed_at)} />
      </div>
      <div className="grid gap-5 lg:grid-cols-2">
        <Card><CardHeader title="Topic-wise scores" icon={Target} /><CardBody><TopicMasteryBars topics={topics} /></CardBody></Card>
        <EvaluationSummary summary={r.summary} comparison={r.comparison} />
      </div>
      <div className="flex flex-wrap gap-2">
        <Link to="/student/profile"><Button variant="secondary" icon={Target}>View knowledge profile</Button></Link>
        <Link to="/student/roadmap"><Button variant="secondary" icon={Map}>View roadmap</Button></Link>
      </div>
      <h3 className="font-semibold text-slate-900">Question-by-question results</h3>
      <QuestionResults items={r.items} questions={a.questions} />
      <WorkflowTrace trace={a.workflow_trace} />
    </div>
  )
}

export default function StudentAssessment() {
  const { id } = useParams()
  const [submitted, setSubmitted] = useState(null)
  const { data, loading, error } = useApi(() => (id ? Assessments.get(id) : Promise.resolve(null)), [id])
  useEffect(() => setSubmitted(null), [id])
  const a = submitted || data
  return (
    <>
      <PageHeader title="Diagnostic Assessment" subtitle="An adaptive assessment that measures what you actually know, topic by topic."
        actions={id && <Link to="/student/assessment"><Button variant="secondary" size="sm">New assessment</Button></Link>} />
      {!id ? <Setup /> : loading ? <Loading /> : error ? <Alert>{error}</Alert> :
        a.status === 'completed' ? <Report a={a} /> : <Take assessment={a} onDone={setSubmitted} />}
    </>
  )
}
