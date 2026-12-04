import { ArrowRight, Bot, CheckCircle2, Flag, History, MessageCircle, Send, SkipForward, Sparkles, User } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { SubjectPicker, useSubject } from '../../components/Domain'
import { AiWorking, Alert, Badge, Button, Card, CardBody, CardHeader, Field, Loading, MultiToggle, PageHeader, ProgressBar, Textarea, cx } from '../../components/ui'
import { useApi } from '../../hooks/useApi'
import { Conversation as ConvApi, Curriculum, errorMessage } from '../../services/api'
import { DIMENSION_LABELS, fmtDate, pct } from '../../utils/format'

const CONF = ['Guessing', 'Unsure', 'Somewhat sure', 'Confident', 'Certain']

function Setup() {
  const navigate = useNavigate()
  const [subjectId, setSubjectId] = useState('')
  const { data: subject } = useSubject(subjectId)
  const [topicIds, setTopicIds] = useState([])
  const [difficulties, setDifficulties] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const history = useApi(() => ConvApi.list())
  useEffect(() => setTopicIds([]), [subjectId])
  const start = async () => {
    setBusy(true)
    setErr('')
    try {
      const s = await ConvApi.start({ subject_id: subjectId, topic_ids: topicIds, difficulties, mode: 'assessment' })
      navigate(`/student/conversation/${s.id}`)
    } catch (e) { setErr(errorMessage(e)) } finally { setBusy(false) }
  }
  if (busy) return <Card><AiWorking label="Your AI teacher is getting ready…" /></Card>
  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <Card className="lg:col-span-2 border-violet-200">
        <CardHeader title="Chat with an AI teacher" subtitle="A friendly conversation, not an exam - it adapts to your answers and stops when it has learned enough" icon={MessageCircle} accent="ai" />
        <CardBody className="space-y-4">
          <Alert>{err}</Alert>
          <Field label="Which subject do you want to learn?"><SubjectPicker value={subjectId} onChange={setSubjectId} /></Field>
          {subject && (
            <Field label="Topics to talk about (optional, up to 4)" hint="Leave empty and the teacher starts with the topics we know least about.">
              <MultiToggle options={subject.topics.map((t) => ({ value: t.id, label: t.name }))} value={topicIds} onChange={(v) => setTopicIds(v.slice(0, 4))} />
            </Field>
          )}
          <Field label="What do you find difficult? (optional)">
            <Textarea placeholder="e.g. I follow the lectures but get lost when the maths starts…" value={difficulties} onChange={(e) => setDifficulties(e.target.value)} maxLength={1000} />
          </Field>
          <Alert tone="ai">Answer in your own words - short answers and "I'm not sure" are completely fine. Asking for clarification is never marked.</Alert>
          <Button variant="ai" icon={Sparkles} disabled={!subjectId} onClick={start}>Start conversation</Button>
        </CardBody>
      </Card>
      <Card>
        <CardHeader title="Previous conversations" icon={History} />
        <CardBody className="space-y-1">
          {history.data?.length === 0 && <p className="text-sm text-slate-500">None yet.</p>}
          {history.data?.filter((h) => h.mode === 'assessment').map((h) => (
            <Link key={h.id} to={`/student/conversation/${h.id}`} className="flex items-center justify-between gap-2 rounded-lg px-2 py-1.5 hover:bg-slate-50">
              <div className="min-w-0"><p className="text-sm truncate">{h.subject_name}</p><p className="text-xs text-slate-400">{fmtDate(h.created_at, true)}</p></div>
              <Badge tone={h.status === 'completed' ? 'emerald' : h.status === 'active' ? 'violet' : 'slate'}>{h.status}</Badge>
            </Link>
          ))}
        </CardBody>
      </Card>
    </div>
  )
}

export function ChatTranscript({ session }) {
  const endRef = useRef(null)
  useEffect(() => endRef.current?.scrollIntoView({ behavior: 'smooth' }), [session.turns.length])
  return (
    <div className="space-y-3">
      {session.turns.map((t, i) => t.role === 'ai' ? (
        <div key={i} className="flex gap-2.5 max-w-[92%]">
          <div className="h-7 w-7 shrink-0 rounded-full bg-gradient-to-br from-violet-500 to-indigo-600 flex items-center justify-center"><Bot size={15} className="text-white" /></div>
          <div className="rounded-xl rounded-tl-none bg-slate-100 px-3.5 py-2.5 text-sm text-slate-800 space-y-2">
            {t.evaluation && (
              <p className="text-[11px]">
                {t.evaluation.counted
                  ? <span className="text-emerald-700">✓ Answer recorded{t.evaluation.ratio !== undefined && ` · ${Math.round(t.evaluation.ratio * 100)}%`}</span>
                  : <span className="text-slate-500">Not marked - clarification</span>}
              </p>
            )}
            <p className="whitespace-pre-wrap">{t.text}</p>
            {t.question && (
              <div className="rounded-lg border border-violet-200 bg-white px-3 py-2">
                <p className="font-medium text-slate-900 whitespace-pre-wrap">{t.question.question}</p>
                <p className="mt-1 text-[11px] text-slate-400">{DIMENSION_LABELS[t.question.dimension]} · {t.question.difficulty}{t.question.is_follow_up ? ' · follow-up' : ''}</p>
              </div>
            )}
          </div>
        </div>
      ) : (
        <div key={i} className="flex gap-2.5 max-w-[92%] ml-auto flex-row-reverse">
          <div className="h-7 w-7 shrink-0 rounded-full bg-navy-700 flex items-center justify-center"><User size={15} className="text-white" /></div>
          <div className="rounded-xl rounded-tr-none bg-navy-700 px-3.5 py-2.5 text-sm text-white whitespace-pre-wrap">
            {t.text}{t.confidence && <span className="block text-[11px] text-blue-200 mt-1">Confidence: {CONF[t.confidence - 1]}</span>}
          </div>
        </div>
      ))}
      <div ref={endRef} />
    </div>
  )
}

function Summary({ session }) {
  const navigate = useNavigate()
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const s = session.summary || {}
  const results = Object.entries(session.topic_results || {})
  const cont = async () => {
    setBusy(true)
    setErr('')
    try {
      const cur = await Curriculum.current(session.subject_id)
      if (!cur.roadmap) await Curriculum.generate({ subject_id: session.subject_id })
      navigate('/student/roadmap')
    } catch (e) { setErr(errorMessage(e)) } finally { setBusy(false) }
  }
  const List = ({ title, items, tone }) => items?.length ? (
    <div><p className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-1.5">{title}</p>
      <div className="flex flex-wrap gap-1.5">{items.map((x) => <Badge key={x} tone={tone}>{x}</Badge>)}</div></div>) : null
  return (
    <div className="space-y-5">
      <Card className="border-emerald-200">
        <CardHeader title={session.status === 'abandoned' ? 'Conversation ended early' : 'Your knowledge summary'}
          subtitle={s.generated_by === 'llm' ? 'Written by the Conversational Assessment Agent from your graded answers' : 'Computed from your graded answers'}
          icon={CheckCircle2} />
        <CardBody className="space-y-4">
          <Alert>{err}</Alert>
          <p className="text-sm text-slate-700">{s.summary}</p>
          <div className="grid gap-4 md:grid-cols-2">
            <List title="Strengths" items={s.strengths} tone="emerald" />
            <List title="Knowledge gaps" items={s.knowledge_gaps} tone="rose" />
            <List title="Misconceptions to fix" items={s.misconceptions} tone="amber" />
            <List title="Weak prerequisites" items={s.weak_prerequisites} tone="amber" />
          </div>
          {s.recommended_next_steps?.length > 0 && (
            <ul className="list-disc pl-5 text-sm text-slate-700">{s.recommended_next_steps.map((x) => <li key={x}>{x}</li>)}</ul>
          )}
          {results.length > 0 && (
            <table className="w-full text-sm">
              <thead><tr className="text-left text-xs text-slate-500"><th className="py-1">Topic</th><th>Score</th><th>Answers</th><th>By dimension</th></tr></thead>
              <tbody>{results.map(([tid, r]) => (
                <tr key={tid} className="border-t border-slate-100">
                  <td className="py-1.5">{r.name}</td><td className="font-semibold">{pct(r.score)}</td><td>{r.answers}</td>
                  <td className="text-xs text-slate-500">{Object.entries(r.dimensions).map(([d, v]) => `${DIMENSION_LABELS[d]}: ${pct(v)}`).join(' · ')}</td>
                </tr>))}</tbody>
            </table>
          )}
          <p className="text-xs text-slate-500">These are measured results from this conversation and are now part of your knowledge profile.</p>
          <div className="flex flex-wrap gap-2">
            <Button variant="ai" icon={ArrowRight} loading={busy} onClick={cont}>Continue to personalised learning</Button>
            <Link to="/student/activities"><Button variant="secondary">Get my next activity</Button></Link>
            <Link to="/student/profile"><Button variant="ghost">View knowledge profile</Button></Link>
          </div>
        </CardBody>
      </Card>
      <Card><CardHeader title="Conversation" icon={MessageCircle} /><CardBody><ChatTranscript session={session} /></CardBody></Card>
    </div>
  )
}

function Chat({ id }) {
  const { data: session, loading, error, setData } = useApi(() => ConvApi.get(id), [id])
  const [msg, setMsg] = useState('')
  const [conf, setConf] = useState(null)
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  if (loading) return <Loading />
  if (error) return <Alert>{error}</Alert>
  if (session.status !== 'active') return <Summary session={session} />

  const send = async (e) => {
    e.preventDefault()
    if (!msg.trim()) return
    setBusy('reply')
    setErr('')
    try {
      setData(await ConvApi.reply(id, { message: msg.trim(), confidence: conf }))
      setMsg('')
      setConf(null)
    } catch (e2) { setErr(errorMessage(e2)) } finally { setBusy('') }
  }
  const end = async (abandon) => {
    if (abandon && !window.confirm('Skip the rest of this conversation? Answers already given are kept as evidence.')) return
    setBusy(abandon ? 'skip' : 'finish')
    setErr('')
    try { setData(await ConvApi.finish(id, abandon)) } catch (e) { setErr(errorMessage(e)) } finally { setBusy('') }
  }
  const p = session.progress || {}
  return (
    <Card className="flex flex-col h-[calc(100vh-13rem)] min-h-[520px]">
      <div className="flex flex-wrap items-center gap-3 border-b border-slate-100 px-5 py-3">
        <div className="min-w-0 flex-1">
          <p className="font-semibold text-slate-900">{session.subject_name}</p>
          <div className="flex items-center gap-2 mt-1"><ProgressBar value={p.percent} tone="violet" className="w-48" />
            <span className="text-xs text-slate-500">{p.evaluated}/{p.target} answers</span></div>
        </div>
        <Button size="sm" variant="secondary" icon={Flag} loading={busy === 'finish'} disabled={!!busy || !p.evaluated} onClick={() => end(false)}>Finish now</Button>
        <Button size="sm" variant="ghost" icon={SkipForward} loading={busy === 'skip'} disabled={!!busy} onClick={() => end(true)}>Skip</Button>
      </div>
      <div className="flex-1 overflow-y-auto p-5"><ChatTranscript session={session} />
        {busy === 'reply' && <p className="mt-3 text-sm text-slate-500 animate-pulse">Your teacher is thinking…</p>}
        {busy === 'finish' && <p className="mt-3 text-sm text-slate-500 animate-pulse">Writing your summary…</p>}
      </div>
      <form onSubmit={send} className="border-t border-slate-100 p-3 space-y-2">
        <Alert>{err}</Alert>
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <span className="text-slate-500">How sure are you? (optional)</span>
          {CONF.map((c, i) => (
            <button type="button" key={c} onClick={() => setConf(conf === i + 1 ? null : i + 1)}
              className={cx('rounded-md border px-2 py-0.5', conf === i + 1 ? 'border-violet-500 bg-violet-50 text-violet-700' : 'border-slate-200 text-slate-500')}>{c}</button>
          ))}
        </div>
        <div className="flex gap-2">
          <Textarea className="min-h-[44px]" rows={2} placeholder="Answer in your own words, or ask the teacher to clarify…" value={msg}
            onChange={(e) => setMsg(e.target.value)} disabled={!!busy} maxLength={4000}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) send(e) }} />
          <Button type="submit" icon={Send} disabled={!!busy || !msg.trim()} loading={busy === 'reply'} />
        </div>
      </form>
    </Card>
  )
}

export default function Conversation() {
  const { id } = useParams()
  return (
    <>
      <PageHeader title="AI Conversational Assessment" subtitle="Show what you understand by talking it through - no multiple choice."
        actions={id && <Link to="/student/conversation"><Button variant="secondary" size="sm">New conversation</Button></Link>} />
      {id ? <Chat id={id} /> : <Setup />}
    </>
  )
}

