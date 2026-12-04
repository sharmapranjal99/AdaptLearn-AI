import { Search, Users } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { MasteryBadge, SubjectPicker } from '../../components/Domain'
import { Alert, Badge, Card, EmptyState, Input, Loading, PageHeader } from '../../components/ui'
import { useApi } from '../../hooks/useApi'
import { Teacher } from '../../services/api'
import { timeAgo } from '../../utils/format'

export default function TeacherStudents() {
  const [subjectId, setSubjectId] = useState('')
  const [q, setQ] = useState('')
  const { data, loading, error } = useApi(() => Teacher.students(subjectId || undefined), [subjectId])
  const rows = (data || []).filter((s) => !q || `${s.full_name} ${s.email}`.toLowerCase().includes(q.toLowerCase()))
  return (
    <>
      <PageHeader title="Students" subtitle="Students enrolled in the subjects you teach."
        actions={<>
          <div className="relative"><Search size={15} className="absolute left-3 top-2.5 text-slate-400" /><Input className="pl-8 w-56" placeholder="Search" value={q} onChange={(e) => setQ(e.target.value)} /></div>
          <SubjectPicker value={subjectId} onChange={setSubjectId} allowEmpty className="w-56" />
        </>} />
      <Alert>{error}</Alert>
      {loading ? <Loading /> : !rows.length ? <Card><EmptyState icon={Users} title="No students found" message="Students appear here once they enrol in your subjects." /></Card> : (
        <Card className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs text-slate-500">
              <tr><th className="px-4 py-2.5">Student</th><th>Subjects</th><th>Mastery</th><th>Weak areas</th><th>Evidence</th><th>Last active</th></tr>
            </thead>
            <tbody>
              {rows.map((s) => (
                <tr key={s.id} className="border-t border-slate-100 hover:bg-slate-50">
                  <td className="px-4 py-2.5"><Link to={`/teacher/students/${s.id}`} className="font-medium text-navy-700 hover:underline">{s.full_name}</Link><p className="text-xs text-slate-400">{s.email}</p></td>
                  <td className="text-xs">{s.subjects.join(', ')}</td>
                  <td><MasteryBadge value={s.avg_mastery} /></td>
                  <td><div className="flex flex-wrap gap-1 max-w-64">{s.weaknesses.slice(0, 3).map((w) => <Badge key={w} tone="rose">{w}</Badge>)}{s.weaknesses.length > 3 && <Badge>+{s.weaknesses.length - 3}</Badge>}</div></td>
                  <td>{s.evidence_count} answers</td>
                  <td className="text-xs text-slate-500">{s.last_active ? timeAgo(s.last_active) : 'never'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </>
  )
}
