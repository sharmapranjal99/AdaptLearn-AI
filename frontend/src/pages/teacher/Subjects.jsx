import { Archive, BookOpen, Pencil, Plus, Trash2, UserMinus, UserPlus, Users } from 'lucide-react'
import { useState } from 'react'
import { Alert, Badge, Button, Card, EmptyState, Field, Input, Loading, Modal, PageHeader, Textarea } from '../../components/ui'
import { useAuth } from '../../context/AuthContext'
import { useApi } from '../../hooks/useApi'
import { Admin, Subjects, errorMessage } from '../../services/api'

/** Teacher-managed enrolment: add an existing student account by email, or remove one. */
function Roster({ subject, onChange }) {
  const [open, setOpen] = useState(false)
  const { data, loading, reload } = useApi(() => (open ? Subjects.roster(subject.id) : Promise.resolve(null)), [open, subject.id])
  const [email, setEmail] = useState('')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)
  const add = async (e) => {
    e.preventDefault()
    setBusy(true); setMsg(null)
    try {
      const r = await Subjects.enrollStudent(subject.id, email.trim())
      setMsg({ tone: 'success', text: r.already_enrolled ? `${r.student.full_name} is already enrolled.` : `Enrolled ${r.student.full_name}.` })
      setEmail(''); reload(); onChange?.()
    } catch (e2) { setMsg({ tone: 'error', text: errorMessage(e2) }) } finally { setBusy(false) }
  }
  const remove = async (st) => {
    if (!window.confirm(`Remove ${st.full_name} from ${subject.name}?`)) return
    try { await Subjects.removeStudent(subject.id, st.id); reload(); onChange?.() } catch (e) { setMsg({ tone: 'error', text: errorMessage(e) }) }
  }
  return (
    <div className="mt-3 border-t border-slate-100 pt-3">
      <button type="button" onClick={() => setOpen(!open)} className="inline-flex items-center gap-1.5 text-sm font-medium text-navy-700 hover:underline">
        <Users size={15} /> {open ? 'Hide students' : 'Manage students'}
      </button>
      {open && (
        <div className="mt-3 space-y-3">
          {msg && <Alert tone={msg.tone} onClose={() => setMsg(null)}>{msg.text}</Alert>}
          <form onSubmit={add} className="flex gap-2">
            <Input type="email" required placeholder="student@college.edu" value={email} onChange={(e) => setEmail(e.target.value)} />
            <Button type="submit" size="sm" icon={UserPlus} loading={busy}>Enrol</Button>
          </form>
          <p className="text-xs text-slate-500">Students must register first. They can also enrol themselves from their Subjects page.</p>
          {loading ? <Loading /> : !data?.length ? <p className="text-sm text-slate-500">No students enrolled yet.</p> : (
            <ul className="divide-y divide-slate-100 text-sm">
              {data.map((st) => (
                <li key={st.id} className="flex items-center justify-between gap-2 py-1.5">
                  <span>{st.full_name} <span className="text-xs text-slate-400">{st.email}</span></span>
                  <Button size="sm" variant="ghost" icon={UserMinus} onClick={() => remove(st)} />
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}

const blank = { name: '', code: '', description: '', topics: [{ name: '', description: '', has_practical: true }] }

function SubjectForm({ initial, onSaved, isAdmin }) {
  const [f, setF] = useState(initial ? { ...initial, teacher_ids: initial.teacher_ids || [] } : blank)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const teachers = useApi(() => (isAdmin ? Admin.users({ role: 'teacher' }) : Promise.resolve([])), [isAdmin])
  const setTopic = (i, patch) => setF({ ...f, topics: f.topics.map((t, j) => (j === i ? { ...t, ...patch } : t)) })
  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    setErr('')
    const topics = f.topics.filter((t) => t.name.trim()).map((t) => ({ id: t.id, name: t.name, description: t.description || '', has_practical: t.has_practical !== false }))
    try {
      if (initial) {
        const body = { name: f.name, description: f.description, topics }
        if (isAdmin) body.teacher_ids = f.teacher_ids
        await Subjects.update(initial.id, body)
      } else {
        await Subjects.create({ name: f.name, code: f.code, description: f.description, topics })
      }
      onSaved()
    } catch (e2) { setErr(errorMessage(e2)) } finally { setBusy(false) }
  }
  return (
    <form onSubmit={save} className="space-y-4">
      <Alert>{err}</Alert>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Name" className="sm:col-span-2"><Input required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
        <Field label="Code"><Input required disabled={!!initial} pattern="[A-Za-z0-9\-_]+" value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} /></Field>
      </div>
      <Field label="Description"><Textarea value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></Field>
      <div>
        <p className="text-sm font-medium text-slate-700 mb-2">Topics (in recommended learning order)</p>
        <div className="space-y-2">
          {f.topics.map((t, i) => (
            <div key={i} className="rounded-lg border border-slate-200 p-3 space-y-2">
              <div className="flex gap-2">
                <Input placeholder={`Topic ${i + 1} name`} value={t.name} onChange={(e) => setTopic(i, { name: e.target.value })} />
                <Button type="button" variant="ghost" icon={Trash2} onClick={() => setF({ ...f, topics: f.topics.filter((_, j) => j !== i) })} disabled={f.topics.length === 1} />
              </div>
              <Input placeholder="Short description (helps AI agents and retrieval)" value={t.description} onChange={(e) => setTopic(i, { description: e.target.value })} />
              <label className="flex items-center gap-2 text-xs text-slate-600">
                <input type="checkbox" checked={t.has_practical !== false} onChange={(e) => setTopic(i, { has_practical: e.target.checked })} />
                Has practical/coding component
              </label>
            </div>
          ))}
        </div>
        <Button type="button" variant="secondary" size="sm" icon={Plus} className="mt-2" onClick={() => setF({ ...f, topics: [...f.topics, { name: '', description: '', has_practical: true }] })}>Add topic</Button>
      </div>
      {isAdmin && initial && (
        <Field label="Assigned teachers">
          <div className="flex flex-wrap gap-2">
            {(teachers.data || []).map((t) => (
              <label key={t.id} className="flex items-center gap-1.5 text-sm">
                <input type="checkbox" checked={f.teacher_ids.includes(t.id)}
                  onChange={(e) => setF({ ...f, teacher_ids: e.target.checked ? [...f.teacher_ids, t.id] : f.teacher_ids.filter((x) => x !== t.id) })} />
                {t.full_name}
              </label>
            ))}
          </div>
        </Field>
      )}
      <Button type="submit" loading={busy}>{initial ? 'Save changes' : 'Create subject'}</Button>
    </form>
  )
}

export default function TeacherSubjects() {
  const { user } = useAuth()
  const isAdmin = user.role === 'admin'
  const { data, loading, error, reload } = useApi(() => Subjects.list(isAdmin ? 'all' : 'mine'))
  const [modal, setModal] = useState(null)
  const [err, setErr] = useState('')
  const archive = async (s) => {
    if (!window.confirm(`Archive ${s.name}? Students will no longer see it.`)) return
    try { await Subjects.archive(s.id); reload() } catch (e) { setErr(errorMessage(e)) }
  }
  return (
    <>
      <PageHeader title="Subjects" subtitle={isAdmin ? 'All subjects on the platform.' : 'Subjects you teach. Topics drive assessments, roadmaps and RL recommendations.'}
        actions={<Button icon={Plus} onClick={() => setModal('new')}>New subject</Button>} />
      <Alert className="mb-4">{error || err}</Alert>
      {loading ? <Loading /> : !data?.length ? <Card><EmptyState icon={BookOpen} title="No subjects yet" action={<Button icon={Plus} onClick={() => setModal('new')}>Create subject</Button>} /></Card> : (
        <div className="grid gap-4 md:grid-cols-2">
          {data.map((s) => (
            <Card key={s.id} className="p-5">
              <div className="flex items-start justify-between gap-2">
                <div><p className="text-xs font-semibold text-navy-600">{s.code}</p><h3 className="font-semibold text-slate-900">{s.name}</h3></div>
                <div className="flex items-center gap-1">
                  {!s.is_active && <Badge tone="slate">Archived</Badge>}
                  {s.can_manage && <Button size="sm" variant="ghost" icon={Pencil} onClick={() => setModal(s)} />}
                  {s.can_manage && s.is_active && <Button size="sm" variant="ghost" icon={Archive} onClick={() => archive(s)} />}
                </div>
              </div>
              <p className="text-sm text-slate-600 mt-1">{s.description}</p>
              <ol className="mt-3 space-y-1 text-sm list-decimal pl-5">
                {s.topics.map((t) => <li key={t.id}>{t.name}{!t.has_practical && <span className="text-xs text-slate-400"> (theory only)</span>}</li>)}
              </ol>
              <p className="text-xs text-slate-500 mt-3">{s.student_count} students · {s.document_count} indexed documents · teachers: {s.teachers.map((t) => t.full_name).join(', ') || 'none'}</p>
              {s.can_manage && s.is_active && <Roster subject={s} onChange={reload} />}
            </Card>
          ))}
        </div>
      )}
      <Modal open={!!modal} onClose={() => setModal(null)} title={modal === 'new' ? 'New subject' : `Edit ${modal?.name}`} wide>
        {modal && <SubjectForm initial={modal === 'new' ? null : modal} isAdmin={isAdmin} onSaved={() => { setModal(null); reload() }} />}
      </Modal>
    </>
  )
}
