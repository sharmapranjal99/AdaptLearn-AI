import { Archive, ClipboardList, Eye, Send, Sparkles, Undo2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { SubjectPicker, useSubject } from '../../components/Domain'
import { AiWorking, Alert, Badge, Button, Card, CardBody, CardHeader, EmptyState, Field, Input, Loading, MultiToggle, PageHeader, Select, Tabs } from '../../components/ui'
import { useApi } from '../../hooks/useApi'
import { Assignments, errorMessage } from '../../services/api'
import { QTYPE_LABELS, fmtDate, pct } from '../../utils/format'

const TYPE_OPTIONS = Object.entries(QTYPE_LABELS).map(([value, label]) => ({ value, label }))
const STATUS_TONE = { draft: 'amber', published: 'emerald', archived: 'slate' }

function Generator({ onCreated }) {
  const [subjectId, setSubjectId] = useState('')
  const { data: subject } = useSubject(subjectId)
  const [f, setF] = useState({ title: '', topic_ids: [], difficulty: 'intermediate', question_count: 6, question_types: ['mcq', 'conceptual', 'scenario'], time_limit_minutes: 45 })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  useEffect(() => setF((x) => ({ ...x, topic_ids: subject?.topics?.slice(0, 1).map((t) => t.id) || [] })), [subject])
  const go = async () => {
    setBusy(true)
    setErr('')
    try { onCreated(await Assignments.generate({ subject_id: subjectId, ...f, title: f.title || null })) } catch (e) { setErr(errorMessage(e)) } finally { setBusy(false) }
  }
  if (busy) return <Card><AiWorking label="Generating questions, answer keys and rubrics from your course material…" /></Card>
  return (
    <Card>
      <CardHeader title="Generate assignment" subtitle="Created as a draft for your review before students see it" icon={Sparkles} accent="ai" />
      <CardBody className="space-y-3">
        <Alert>{err}</Alert>
        <Field label="Subject"><SubjectPicker value={subjectId} onChange={setSubjectId} /></Field>
        <Field label="Title (optional)"><Input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
        {subject && <Field label="Topics"><MultiToggle options={subject.topics.map((t) => ({ value: t.id, label: t.name }))} value={f.topic_ids} onChange={(v) => setF({ ...f, topic_ids: v.slice(0, 6) })} /></Field>}
        <Field label="Question types"><MultiToggle options={TYPE_OPTIONS} value={f.question_types} onChange={(v) => setF({ ...f, question_types: v })} /></Field>
        <div className="grid grid-cols-3 gap-2">
          <Field label="Difficulty"><Select value={f.difficulty} onChange={(e) => setF({ ...f, difficulty: e.target.value })}>
            <option value="beginner">Beginner</option><option value="intermediate">Intermediate</option><option value="advanced">Advanced</option></Select></Field>
          <Field label="Questions"><Select value={f.question_count} onChange={(e) => setF({ ...f, question_count: +e.target.value })}>{[3, 5, 6, 8, 10, 15, 20].map((n) => <option key={n}>{n}</option>)}</Select></Field>
          <Field label="Minutes"><Select value={f.time_limit_minutes} onChange={(e) => setF({ ...f, time_limit_minutes: +e.target.value })}>{[15, 30, 45, 60, 90, 120].map((n) => <option key={n}>{n}</option>)}</Select></Field>
        </div>
        <Button variant="ai" icon={Sparkles} disabled={!subjectId || !f.topic_ids.length || !f.question_types.length} onClick={go}>Generate draft</Button>
      </CardBody>
    </Card>
  )
}

function Review({ id }) {
  const { data: a, loading, error, setData } = useApi(() => Assignments.get(id), [id])
  const subs = useApi(() => Assignments.submissions(id), [id])
  const [tab, setTab] = useState('questions')
  const [comment, setComment] = useState('')
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  const act = async (action) => {
    setBusy(action)
    setErr('')
    try { setData(await Assignments.review(id, { action, comment })) } catch (e) { setErr(errorMessage(e)) } finally { setBusy('') }
  }
  if (loading) return <Loading />
  if (error) return <Alert>{error}</Alert>
  return (
    <div className="space-y-4">
      <Card className="p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold">{a.title}</h2>
            <p className="text-xs text-slate-500">{a.subject_name} · {a.topic_names.join(', ')} · {a.difficulty} · {a.question_count} questions · {a.time_limit_minutes} min</p>
          </div>
          <Badge tone={STATUS_TONE[a.status]}>{a.status}</Badge>
        </div>
        <Alert className="mt-3">{err}</Alert>
        <div className="mt-3 flex flex-wrap items-end gap-2">
          <Input className="flex-1 min-w-48" placeholder="Review comment (optional)" value={comment} onChange={(e) => setComment(e.target.value)} />
          {a.status !== 'published' && <Button variant="success" icon={Send} loading={busy === 'publish'} onClick={() => act('publish')}>Approve & publish</Button>}
          {a.status === 'published' && <Button variant="secondary" icon={Undo2} loading={busy === 'return_to_draft'} onClick={() => act('return_to_draft')}>Unpublish</Button>}
          {a.status !== 'archived' && <Button variant="ghost" icon={Archive} loading={busy === 'archive'} onClick={() => act('archive')}>Archive</Button>}
        </div>
      </Card>
      <Tabs value={tab} onChange={setTab} tabs={[{ value: 'questions', label: 'Questions & answer keys' }, { value: 'subs', label: `Submissions (${subs.data?.length ?? 0})` }]} />
      {tab === 'questions' && a.questions.map((q, i) => (
        <Card key={q.id} className="p-4">
          <div className="flex flex-wrap gap-2 mb-2"><span className="text-xs font-semibold text-slate-400">Q{i + 1}</span><Badge tone="navy">{QTYPE_LABELS[q.type]}</Badge><Badge tone="sky">{q.topic_name}</Badge><Badge>{q.difficulty}</Badge><span className="ml-auto text-xs text-slate-400">{q.max_points} pts</span></div>
          <p className="text-sm whitespace-pre-wrap">{q.prompt}</p>
          {q.options && <ol className="mt-2 text-sm space-y-0.5">{q.options.map((o, oi) => <li key={oi} className={oi === q.answer_key?.correct_option ? 'text-emerald-700 font-medium' : 'text-slate-600'}>{String.fromCharCode(65 + oi)}. {o}{oi === q.answer_key?.correct_option && ' ✓'}</li>)}</ol>}
          {q.answer_key?.model_answer && <p className="mt-2 text-sm rounded-lg bg-emerald-50 p-2"><b>Model answer:</b> {q.answer_key.model_answer}</p>}
          {q.rubric?.length > 0 && <ul className="mt-2 text-xs text-slate-600">{q.rubric.map((r) => <li key={r.criterion}>• {r.criterion} ({r.points} pts)</li>)}</ul>}
          {q.explanation && <p className="mt-1 text-xs text-slate-500">{q.explanation}</p>}
          {q.source_refs?.length > 0 && <p className="mt-1 text-[11px] text-slate-400">Source: {q.source_refs.map((s) => `${s.document_title} p.${s.page}`).join('; ')}</p>}
        </Card>
      ))}
      {tab === 'subs' && (
        <Card className="overflow-x-auto">
          {!subs.data?.length ? <EmptyState title="No submissions yet" /> : (
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-left text-xs text-slate-500"><tr><th className="px-4 py-2">Student</th><th>Score</th><th>Answered</th><th>Time</th><th>Submitted</th></tr></thead>
              <tbody>{subs.data.map((s) => (
                <tr key={s.id} className="border-t border-slate-100">
                  <td className="px-4 py-2"><Link to={`/teacher/students/${s.student_id}`} className="text-navy-700 hover:underline">{s.student_name}</Link></td>
                  <td className="font-semibold">{pct(s.result.overall_score)}</td><td>{s.result.attempted}/{s.result.total}</td>
                  <td>{s.time_spent_seconds ? `${Math.round(s.time_spent_seconds / 60)} min` : '—'}{s.late && <Badge tone="rose" className="ml-1">late</Badge>}</td>
                  <td className="text-xs">{fmtDate(s.created_at, true)}</td>
                </tr>))}</tbody>
            </table>
          )}
        </Card>
      )}
    </div>
  )
}

export default function TeacherAssignments() {
  const { id } = useParams()
  const navigate = useNavigate()
  const { data, loading, error } = useApi(() => Assignments.list(), [id])
  return (
    <>
      <PageHeader title="Assignments" subtitle="Generate, review and publish AI-generated assignments."
        actions={id && <Link to="/teacher/assignments"><Button variant="secondary" size="sm">All assignments</Button></Link>} />
      {id ? <Review id={id} /> : (
        <div className="grid gap-5 lg:grid-cols-5">
          <div className="lg:col-span-2"><Generator onCreated={(a) => navigate(`/teacher/assignments/${a.id}`)} /></div>
          <Card className="lg:col-span-3">
            <CardHeader title="All assignments" icon={ClipboardList} />
            <CardBody>
              <Alert>{error}</Alert>
              {loading ? <Loading /> : !data?.length ? <EmptyState icon={ClipboardList} title="No assignments yet" /> : (
                <div className="divide-y divide-slate-100">
                  {data.map((a) => (
                    <Link key={a.id} to={`/teacher/assignments/${a.id}`} className="flex flex-wrap items-center justify-between gap-2 py-3 px-2 rounded-lg hover:bg-slate-50">
                      <div className="min-w-0"><p className="text-sm font-medium">{a.title}</p><p className="text-xs text-slate-500">{a.subject_name} · {a.question_count} q · {fmtDate(a.created_at)}</p></div>
                      <div className="flex items-center gap-2 text-xs">
                        <span className="text-slate-500">{a.submission_count} submitted · avg {pct(a.average_score)}</span>
                        <Badge tone={STATUS_TONE[a.status]}>{a.status}</Badge><Eye size={14} className="text-slate-400" />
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
