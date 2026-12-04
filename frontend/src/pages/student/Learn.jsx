import { BookOpen, MessageSquare, Send, Sparkles } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { SubjectPicker, WorkflowTrace, useSubject } from '../../components/Domain'
import Markdown from '../../components/Markdown'
import { AiWorking, Alert, Badge, Button, Card, CardBody, CardHeader, EmptyState, Field, Input, PageHeader, Select, cx } from '../../components/ui'
import { AI, Conversation, errorMessage } from '../../services/api'
import { ChatTranscript } from './Conversation'

function SourceList({ sources }) {
  if (!sources?.length) return null
  return (
    <div className="mt-2 space-y-1">
      {sources.map((s, i) => (
        <p key={i} className="text-[11px] text-slate-500"><BookOpen size={11} className="inline mr-1" />[{s.ref}] <b>{s.document_title}</b>, p.{s.page}</p>
      ))}
    </div>
  )
}

/** "Explain it back": a 1-2 question conversational check that becomes measured evidence (asking the tutor does not). */
function UnderstandingCheck({ subjectId, topicId, topicName }) {
  const [session, setSession] = useState(null)
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  useEffect(() => setSession(null), [subjectId, topicId])
  const start = async () => {
    setBusy(true); setErr('')
    try { setSession(await Conversation.start({ subject_id: subjectId, topic_ids: [topicId], mode: 'learning_check' })) }
    catch (e) { setErr(errorMessage(e)) } finally { setBusy(false) }
  }
  const send = async (e) => {
    e.preventDefault()
    if (!msg.trim()) return
    setBusy(true); setErr('')
    try { setSession(await Conversation.reply(session.id, { message: msg.trim() })); setMsg('') }
    catch (e2) { setErr(errorMessage(e2)) } finally { setBusy(false) }
  }
  return (
    <Card className="border-emerald-200">
      <CardHeader title="Check my understanding" subtitle={`Explain ${topicName || 'this topic'} in your own words - this updates your knowledge profile`} icon={Sparkles} />
      <CardBody className="space-y-3">
        <Alert>{err}</Alert>
        {!session ? (
          <Button size="sm" variant="success" loading={busy} disabled={!topicId} onClick={start}>Start a quick check</Button>
        ) : (
          <>
            <ChatTranscript session={session} />
            {session.status === 'active' ? (
              <form onSubmit={send} className="flex gap-2">
                <Input placeholder="Your explanation…" value={msg} onChange={(e) => setMsg(e.target.value)} disabled={busy} maxLength={4000} />
                <Button type="submit" icon={Send} loading={busy} disabled={!msg.trim()} />
              </form>
            ) : (
              <Alert tone="success">
                {session.summary?.summary} {Object.values(session.topic_results || {}).map((r) => `${r.name}: ${Math.round(r.score)}%`).join(' · ')}
              </Alert>
            )}
          </>
        )}
      </CardBody>
    </Card>
  )
}

export default function StudentLearn() {
  const [subjectId, setSubjectId] = useState('')
  const { data: subject } = useSubject(subjectId)
  const [topicId, setTopicId] = useState('')
  const [level, setLevel] = useState('auto')
  const [focus, setFocus] = useState('')
  const [exp, setExp] = useState(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [chat, setChat] = useState([])
  const [question, setQuestion] = useState('')
  const [asking, setAsking] = useState(false)
  const [sessionId, setSessionId] = useState(null)
  const endRef = useRef(null)

  useEffect(() => { setTopicId(subject?.topics?.[0]?.id || ''); setExp(null); setChat([]); setSessionId(null) }, [subject])
  useEffect(() => endRef.current?.scrollIntoView({ behavior: 'smooth' }), [chat])

  const explain = async () => {
    setBusy(true)
    setErr('')
    try { setExp(await AI.explain({ subject_id: subjectId, topic_id: topicId, level, focus: focus || null })) }
    catch (e) { setErr(errorMessage(e)) } finally { setBusy(false) }
  }
  const ask = async (e) => {
    e.preventDefault()
    if (!question.trim()) return
    const q = question.trim()
    setChat((c) => [...c, { role: 'user', text: q }])
    setQuestion('')
    setAsking(true)
    try {
      const r = await AI.ask({ subject_id: subjectId, question: q, topic_id: topicId || null, session_id: sessionId })
      setSessionId(r.session_id)
      setChat((c) => [...c, { role: 'ai', text: r.answer, grounded: r.answered_from_material, sources: r.sources }])
    } catch (e2) {
      setChat((c) => [...c, { role: 'error', text: errorMessage(e2) }])
    } finally { setAsking(false) }
  }

  return (
    <>
      <PageHeader title="AI Tutor" subtitle="Explanations and answers grounded in your course materials, with source references." />
      <div className="grid gap-5 lg:grid-cols-5">
        <div className="lg:col-span-3 space-y-5">
          <Card>
            <CardHeader title="Explain a topic" subtitle="Explanation Generation Agent + hybrid RAG retrieval" icon={Sparkles} accent="ai" />
            <CardBody className="space-y-3">
              <div className="grid gap-3 sm:grid-cols-3">
                <Field label="Subject"><SubjectPicker value={subjectId} onChange={setSubjectId} /></Field>
                <Field label="Topic"><Select value={topicId} onChange={(e) => setTopicId(e.target.value)}>{subject?.topics?.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</Select></Field>
                <Field label="Level"><Select value={level} onChange={(e) => setLevel(e.target.value)}>
                  <option value="auto">Auto (from mastery)</option><option value="beginner">Beginner</option><option value="intermediate">Intermediate</option><option value="advanced">Advanced</option>
                </Select></Field>
              </div>
              <Field label="Focus (optional)"><Input placeholder="e.g. intuition behind the learning rate" value={focus} onChange={(e) => setFocus(e.target.value)} /></Field>
              <Button variant="ai" icon={Sparkles} loading={busy} disabled={!topicId} onClick={explain}>Explain</Button>
              <Alert>{err}</Alert>
            </CardBody>
          </Card>
          {busy && <Card><AiWorking label="Retrieving course material and writing your explanation…" /></Card>}
          {exp && !busy && (
            <Card>
              <CardHeader title={exp.title} subtitle={`${exp.topic_name} · ${exp.level}`} icon={BookOpen}
                action={<Badge tone={exp.grounded ? 'emerald' : 'amber'}>{exp.grounded ? `Grounded (${exp.material_coverage})` : 'Not from course material'}</Badge>} />
              <CardBody>
                {exp.coverage_note && <Alert tone={exp.grounded ? 'info' : 'warning'} className="mb-3">{exp.coverage_note}</Alert>}
                <Markdown>{exp.explanation}</Markdown>
                {exp.key_points?.length > 0 && <><h4 className="mt-4 text-sm font-semibold">Key points</h4><ul className="list-disc pl-5 text-sm">{exp.key_points.map((k) => <li key={k}>{k}</li>)}</ul></>}
                {exp.examples?.length > 0 && <><h4 className="mt-3 text-sm font-semibold">Examples</h4><ul className="list-disc pl-5 text-sm">{exp.examples.map((k) => <li key={k}><Markdown>{k}</Markdown></li>)}</ul></>}
                {exp.practical_illustration && <><h4 className="mt-3 text-sm font-semibold">Practical illustration</h4><Markdown>{exp.practical_illustration}</Markdown></>}
                {exp.sources?.length > 0 && (
                  <div className="mt-4 border-t border-slate-100 pt-3">
                    <p className="text-xs font-semibold text-slate-500 mb-1">Sources</p>
                    {exp.sources.map((s) => <p key={s.ref} className="text-xs text-slate-600">[{s.ref}] <b>{s.document_title}</b>, page {s.page} — <span className="text-slate-400">{s.excerpt.slice(0, 140)}…</span></p>)}
                  </div>
                )}
                <div className="mt-3"><WorkflowTrace trace={exp.workflow_trace} /></div>
              </CardBody>
            </Card>
          )}
          {subjectId && topicId && (
            <UnderstandingCheck subjectId={subjectId} topicId={topicId} topicName={subject?.topics?.find((t) => t.id === topicId)?.name} />
          )}
        </div>

        <Card className="lg:col-span-2 flex flex-col h-[640px]">
          <CardHeader title="Ask a follow-up question" subtitle="Answers only from uploaded material — it will say when the notes don't cover it" icon={MessageSquare} accent="ai" />
          <div className="flex-1 overflow-y-auto p-4 space-y-3">
            {chat.length === 0 && <EmptyState icon={MessageSquare} title="Ask anything about this subject" message="e.g. “Why do we scale features before gradient descent?”" />}
            {chat.map((m, i) => (
              <div key={i} className={cx('max-w-[90%] rounded-xl px-3 py-2 text-sm', m.role === 'user' ? 'ml-auto bg-navy-700 text-white'
                : m.role === 'error' ? 'bg-rose-50 text-rose-800' : 'bg-slate-100 text-slate-800')}>
                {m.role === 'ai' ? <>
                  <Markdown>{m.text}</Markdown>
                  {!m.grounded && <Badge tone="amber" className="mt-1">Not covered by course material</Badge>}
                  <SourceList sources={m.sources} />
                </> : m.text}
              </div>
            ))}
            {asking && <div className="rounded-xl bg-slate-100 px-3 py-2 text-sm text-slate-500 w-fit">Searching your notes…</div>}
            <div ref={endRef} />
          </div>
          <form onSubmit={ask} className="border-t border-slate-100 p-3 flex gap-2">
            <Input placeholder="Type your question…" value={question} onChange={(e) => setQuestion(e.target.value)} disabled={!subjectId || asking} maxLength={1000} />
            <Button type="submit" icon={Send} disabled={!subjectId || asking || !question.trim()} />
          </form>
        </Card>
      </div>
    </>
  )
}
