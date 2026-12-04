import { GraduationCap, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { useApi } from '../hooks/useApi'
import { Academic, errorMessage } from '../services/api'
import { fmtDate } from '../utils/format'
import { Alert, Badge, Button, Card, CardBody, CardHeader, Field, Input, MultiToggle, Select } from './ui'

const KINDS = {
  subject_grade: 'Overall subject grade',
  topic_grade: 'Grade on specific topic(s)',
  assessment_result: 'Previous test / assessment result',
  completed_topic: 'Topic previously completed',
}

/** Previous academic performance. Students add self-reported records; teachers add verified ones. */
export default function AcademicRecords({ subject, studentId, role = 'student', onChange }) {
  const { data, loading, error, reload } = useApi(
    () => Academic.list({ subject_id: subject.id, ...(studentId ? { student_id: studentId } : {}) }), [subject.id, studentId])
  const blank = { kind: 'subject_grade', title: '', topic_ids: [], score_percent: '', term: '', notes: '' }
  const [f, setF] = useState(blank)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)
  const needsTopics = f.kind === 'topic_grade' || f.kind === 'completed_topic'
  const needsScore = f.kind !== 'completed_topic'

  const add = async (e) => {
    e.preventDefault()
    setBusy(true)
    setMsg(null)
    try {
      await Academic.create({ subject_id: subject.id, ...(studentId ? { student_id: studentId } : {}), kind: f.kind,
        title: f.title, topic_ids: f.topic_ids, score_percent: f.score_percent === '' ? null : +f.score_percent, term: f.term, notes: f.notes })
      setF(blank)
      setMsg({ tone: 'success', text: role === 'teacher' ? 'Verified record added.' : 'Record added (self-reported).' })
      reload()
      onChange?.()
    } catch (e2) { setMsg({ tone: 'error', text: errorMessage(e2) }) } finally { setBusy(false) }
  }
  const remove = async (r) => {
    if (!window.confirm(`Delete "${r.title}"?`)) return
    try { await Academic.remove(r.id); reload(); onChange?.() } catch (e) { setMsg({ tone: 'error', text: errorMessage(e) }) }
  }
  const topicName = (id) => subject.topics.find((t) => t.id === id)?.name || id

  return (
    <Card id="academic-records">
      <CardHeader title="Previous academic performance" icon={GraduationCap}
        subtitle={role === 'teacher' ? 'Records you add are marked as verified' : 'Self-reported unless added by your teacher. Used only as a low-weight starting estimate.'} />
      <CardBody className="space-y-4">
        <Alert>{error}</Alert>
        {msg && <Alert tone={msg.tone} onClose={() => setMsg(null)}>{msg.text}</Alert>}
        {!loading && !data?.length && <p className="text-sm text-slate-500">No records yet.</p>}
        {data?.map((r) => (
          <div key={r.id} className="flex flex-wrap items-start justify-between gap-2 rounded-lg border border-slate-200 px-3 py-2">
            <div className="min-w-0">
              <p className="text-sm font-medium">{r.title} {r.score_percent !== null && r.score_percent !== undefined && <span className="text-slate-600">· {r.score_percent}%</span>}</p>
              <p className="text-xs text-slate-500">{KINDS[r.kind]}{r.term && ` · ${r.term}`} · {r.topic_ids?.length ? r.topic_ids.map(topicName).join(', ') : 'whole subject'} · {fmtDate(r.created_at)}</p>
            </div>
            <div className="flex items-center gap-2">
              {r.verified ? <Badge tone="emerald">Verified by {r.recorded_by_name}</Badge> : <Badge tone="amber">Self-reported</Badge>}
              {(role === 'teacher' || !r.verified) && <Button size="sm" variant="ghost" icon={Trash2} onClick={() => remove(r)} />}
            </div>
          </div>
        ))}
        <form onSubmit={add} className="rounded-lg bg-slate-50 p-3 space-y-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Type"><Select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
              {Object.entries(KINDS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
            <Field label="Title"><Input required minLength={2} maxLength={150} placeholder="e.g. Semester 3 final exam" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
            {needsScore && <Field label="Score (%)"><Input type="number" required min={0} max={100} step="0.1" value={f.score_percent} onChange={(e) => setF({ ...f, score_percent: e.target.value })} /></Field>}
            <Field label="Term (optional)"><Input maxLength={60} value={f.term} onChange={(e) => setF({ ...f, term: e.target.value })} /></Field>
          </div>
          <Field label={needsTopics ? 'Topics this record covers (required)' : 'Topics this record covers (optional - empty means whole subject)'}>
            <MultiToggle options={subject.topics.map((t) => ({ value: t.id, label: t.name }))} value={f.topic_ids} onChange={(v) => setF({ ...f, topic_ids: v })} />
          </Field>
          <Button type="submit" size="sm" icon={Plus} loading={busy} disabled={needsTopics && !f.topic_ids.length}>Add record</Button>
        </form>
      </CardBody>
    </Card>
  )
}
