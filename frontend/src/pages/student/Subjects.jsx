import { BookOpen, CheckCircle2, FileText, Plus, Users } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Alert, Badge, Button, Card, EmptyState, Loading, PageHeader } from '../../components/ui'
import { useApi } from '../../hooks/useApi'
import { Subjects, errorMessage } from '../../services/api'

export default function StudentSubjects() {
  const { data, loading, error, reload } = useApi(() => Subjects.list('all'))
  const [busy, setBusy] = useState(null)
  const [err, setErr] = useState('')
  const toggle = async (s) => {
    setBusy(s.id)
    setErr('')
    try {
      await (s.enrolled ? Subjects.unenroll(s.id) : Subjects.enroll(s.id))
      await reload()
    } catch (e) { setErr(errorMessage(e)) } finally { setBusy(null) }
  }
  if (loading) return <Loading />
  return (
    <>
      <PageHeader title="Subjects" subtitle="Enrol in subjects to receive personalised assessments, roadmaps and activities." />
      <Alert className="mb-4">{error || err}</Alert>
      {!data?.length ? (
        <Card><EmptyState icon={BookOpen} title="No subjects available" message="Your teachers haven't created any subjects yet." /></Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {data.map((s) => (
            <Card key={s.id} className="flex flex-col p-5">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <p className="text-xs font-semibold text-navy-600">{s.code}</p>
                  <h3 className="font-semibold text-slate-900">{s.name}</h3>
                </div>
                {s.enrolled && <Badge tone="emerald"><CheckCircle2 size={12} /> Enrolled</Badge>}
              </div>
              <p className="text-sm text-slate-600 mt-2 line-clamp-3">{s.description}</p>
              <div className="mt-3 flex flex-wrap gap-1.5">{s.topics.slice(0, 6).map((t) => <Badge key={t.id} tone="sky">{t.name}</Badge>)}</div>
              <div className="mt-3 flex gap-4 text-xs text-slate-500">
                <span className="flex items-center gap-1"><Users size={13} />{s.student_count} students</span>
                <span className="flex items-center gap-1"><FileText size={13} />{s.document_count} materials</span>
              </div>
              <p className="text-xs text-slate-400 mt-1">Teachers: {s.teachers.map((t) => t.full_name).join(', ') || '—'}</p>
              <div className="mt-auto pt-4 flex gap-2">
                <Button size="sm" variant={s.enrolled ? 'secondary' : 'primary'} icon={s.enrolled ? undefined : Plus} loading={busy === s.id} onClick={() => toggle(s)}>
                  {s.enrolled ? 'Unenrol' : 'Enrol'}
                </Button>
                {s.enrolled && <Link to="/student/assessment"><Button size="sm" variant="ghost">Take diagnostic →</Button></Link>}
              </div>
            </Card>
          ))}
        </div>
      )}
    </>
  )
}
