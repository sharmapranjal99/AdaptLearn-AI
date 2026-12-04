import { BrainCircuit, CheckCircle2, MessageCircle, MessageSquare, Send, Sparkles, XCircle } from 'lucide-react'
import AcademicRecords from '../../components/AcademicRecords'
import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { MasteryBadge, ProfileView, RoadmapView, useSubject } from '../../components/Domain'
import { Alert, Badge, Button, Card, CardBody, CardHeader, Field, Loading, PageHeader, Select, Tabs, Textarea } from '../../components/ui'
import { useApi } from '../../hooks/useApi'
import { AI, Conversation, Teacher, errorMessage } from '../../services/api'
import { fmtDate, num, pct } from '../../utils/format'
import { FeedbackList } from '../student/Feedback'

function SubjectRecords({ subjectId, studentId, onChange }) {
  const { data: subject } = useSubject(subjectId)
  if (!subject) return <Loading />
  return <div className="mb-6"><p className="font-semibold mb-2">{subject.name}</p>
    <AcademicRecords subject={subject} studentId={studentId} role="teacher" onChange={onChange} /></div>
}

function EvidenceTab({ studentId }) {
  const convs = useApi(() => Conversation.list({ student_id: studentId }), [studentId])
  return (
    <div className="grid gap-5">
      <Card>
        <CardHeader title="Conversational assessments" icon={MessageCircle} accent="ai" />
        <CardBody className="space-y-2">
          {convs.error && <Alert>{convs.error}</Alert>}
          {convs.data?.length === 0 && <p className="text-sm text-slate-500">None yet.</p>}
          {convs.data?.map((c) => (
            <div key={c.id} className="rounded-lg border border-slate-200 px-3 py-2 text-sm">
              <div className="flex justify-between gap-2"><span>{c.subject_name} · {c.mode === 'learning_check' ? 'understanding check' : 'assessment'}</span>
                <Badge tone={c.status === 'completed' ? 'emerald' : 'slate'}>{c.status}</Badge></div>
              <p className="text-xs text-slate-500">{fmtDate(c.created_at, true)}</p>
              {c.topic_results && <p className="text-xs mt-1">{Object.values(c.topic_results).map((r) => `${r.name}: ${pct(r.score)} (${r.answers} answers)`).join(' · ')}</p>}
              {c.summary?.knowledge_gaps?.length > 0 && <p className="text-xs text-rose-700 mt-1">Gaps: {c.summary.knowledge_gaps.join('; ')}</p>}
            </div>
          ))}
        </CardBody>
      </Card>
    </div>
  )
}

function RoadmapReview({ roadmap, studentId, onDone }) {
  const [comment, setComment] = useState('')
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  const decide = async (decision) => {
    setBusy(decision)
    setErr('')
    try { await Teacher.approveRoadmap(studentId, { subject_id: roadmap.subject_id, decision, comment }); onDone() }
    catch (e) { setErr(errorMessage(e)) } finally { setBusy('') }
  }
  return (
    <div className="space-y-4">
      {roadmap.status !== 'approved' && (
        <Card className="p-4 border-amber-200 bg-amber-50/40 space-y-3">
          <p className="text-sm font-medium">Review this learning plan</p>
          <Alert>{err}</Alert>
          <Textarea placeholder="Comment for the student (optional)" value={comment} onChange={(e) => setComment(e.target.value)} />
          <div className="flex gap-2">
            <Button variant="success" icon={CheckCircle2} loading={busy === 'approve'} onClick={() => decide('approve')}>Approve</Button>
            <Button variant="secondary" icon={XCircle} loading={busy === 'request_changes'} onClick={() => decide('request_changes')}>Request changes</Button>
          </div>
        </Card>
      )}
      <RoadmapView roadmap={roadmap} />
    </div>
  )
}

export default function TeacherStudentDetail() {
  const { id } = useParams()
  const { data, loading, error, reload } = useApi(() => Teacher.student(id), [id])
  const [tab, setTab] = useState('profile')
  const [fb, setFb] = useState({ subject_id: '', message: '', related_type: 'general' })
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)
  const [analysing, setAnalysing] = useState('')
  if (loading) return <Loading />
  if (error) return <Alert>{error}</Alert>
  const subjects = data.overview.subjects

  const sendFeedback = async () => {
    setBusy(true)
    setMsg(null)
    try {
      await Teacher.feedback({ student_id: id, subject_id: fb.subject_id || null, message: fb.message, related_type: fb.related_type })
      setFb({ ...fb, message: '' })
      setMsg({ tone: 'success', text: 'Feedback sent and the student was notified.' })
      reload()
    } catch (e) { setMsg({ tone: 'error', text: errorMessage(e) }) } finally { setBusy(false) }
  }
  const analyse = async (subjectId) => {
    setAnalysing(subjectId)
    try { await AI.profileAnalysis({ subject_id: subjectId, student_id: id }); await reload() }
    catch (e) { setMsg({ tone: 'error', text: errorMessage(e) }) } finally { setAnalysing('') }
  }

  return (
    <>
      <PageHeader title={data.student.full_name} subtitle={data.student.email}
        actions={<MasteryBadge value={data.overview.overall_mastery} />} />
      <Tabs value={tab} onChange={setTab} tabs={[
        { value: 'profile', label: 'Knowledge profile' }, { value: 'roadmap', label: 'Roadmaps' },
        { value: 'activity', label: 'Assessments & RL activity' }, { value: 'evidence', label: 'Conversations' },
        { value: 'records', label: 'Academic records' }, { value: 'feedback', label: 'Feedback' },
      ]} />
      {msg && <Alert tone={msg.tone} className="mb-4" onClose={() => setMsg(null)}>{msg.text}</Alert>}

      {tab === 'profile' && (
        data.profiles.length === 0 ? <Card className="p-6 text-sm text-slate-500">This student has no profile data in your subjects yet.</Card> :
          data.profiles.map((p) => {
            const s = subjects.find((x) => x.subject_id === p.subject_id)
            return (
              <div key={p.id} className="mb-8">
                <div className="flex items-center justify-between mb-3">
                  <h2 className="text-lg font-semibold">{s?.subject_name}</h2>
                  <Button size="sm" variant="ai" icon={Sparkles} loading={analysing === p.subject_id} onClick={() => analyse(p.subject_id)}>Refresh AI analysis</Button>
                </div>
                <ProfileView profile={p} />
              </div>
            )
          })
      )}

      {tab === 'roadmap' && (
        data.roadmaps.length === 0 ? <Card className="p-6 text-sm text-slate-500">No roadmap generated yet.</Card> :
          data.roadmaps.map((r) => <div key={r.id} className="mb-8"><RoadmapReview roadmap={r} studentId={id} onDone={reload} /></div>)
      )}

      {tab === 'activity' && (
        <div className="grid gap-5 lg:grid-cols-2">
          <Card>
            <CardHeader title="Recent assessments" />
            <CardBody className="space-y-1">
              {data.overview.recent_assessments.length === 0 && <p className="text-sm text-slate-500">None yet.</p>}
              {data.overview.recent_assessments.map((a) => (
                <div key={a.id} className="flex justify-between text-sm py-1"><span>{a.title}<span className="text-xs text-slate-400 ml-2">{fmtDate(a.completed_at)}</span></span><b>{pct(a.result?.overall_score)}</b></div>
              ))}
            </CardBody>
          </Card>
          <Card>
            <CardHeader title="RL recommendation history" icon={BrainCircuit} accent="ai" />
            <CardBody className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead><tr className="text-left text-xs text-slate-500"><th className="py-1">Date</th><th>Topic</th><th>Activity</th><th>Pre → Post</th><th>Reward</th></tr></thead>
                <tbody>{data.rl_history.map((r) => (
                  <tr key={r.id} className="border-t border-slate-100">
                    <td className="py-1.5 text-xs">{fmtDate(r.created_at)}</td><td>{r.topic_name}</td><td>{r.action.replaceAll('_', ' ')}</td>
                    <td>{pct(r.pre_score)} → {pct(r.post_score)}</td>
                    <td>{r.status === 'completed' ? num(r.reward) : <Badge tone="amber">{r.status}</Badge>}</td>
                  </tr>))}</tbody>
              </table>
              {data.rl_history.length === 0 && <p className="text-sm text-slate-500">No activities yet.</p>}
            </CardBody>
          </Card>
        </div>
      )}

      {tab === 'evidence' && <EvidenceTab studentId={id} />}

      {tab === 'records' && (
        subjects.length === 0 ? <Card className="p-6 text-sm text-slate-500">The student is not enrolled in any of your subjects.</Card> :
          subjects.map((s) => <SubjectRecords key={s.subject_id} subjectId={s.subject_id} studentId={id} onChange={reload} />)
      )}

      {tab === 'feedback' && (
        <div className="grid gap-5 lg:grid-cols-2">
          <Card>
            <CardHeader title="Send feedback" icon={MessageSquare} />
            <CardBody className="space-y-3">
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Subject"><Select value={fb.subject_id} onChange={(e) => setFb({ ...fb, subject_id: e.target.value })}>
                  <option value="">General</option>{subjects.map((s) => <option key={s.subject_id} value={s.subject_id}>{s.subject_name}</option>)}
                </Select></Field>
                <Field label="Regarding"><Select value={fb.related_type} onChange={(e) => setFb({ ...fb, related_type: e.target.value })}>
                  {['general', 'roadmap', 'assignment', 'assessment'].map((t) => <option key={t}>{t}</option>)}
                </Select></Field>
              </div>
              <Textarea placeholder="Write constructive feedback…" value={fb.message} onChange={(e) => setFb({ ...fb, message: e.target.value })} />
              <Button icon={Send} loading={busy} disabled={fb.message.trim().length < 2} onClick={sendFeedback}>Send feedback</Button>
            </CardBody>
          </Card>
          <div><FeedbackList items={data.feedback.map((f) => ({ ...f, student_name: data.student.full_name }))} /></div>
        </div>
      )}
    </>
  )
}
