import { MessageSquare } from 'lucide-react'
import { Alert, Badge, Card, EmptyState, Loading, PageHeader } from '../../components/ui'
import { useApi } from '../../hooks/useApi'
import { Feedback } from '../../services/api'
import { fmtDate } from '../../utils/format'

export function FeedbackList({ items, showStudent }) {
  if (!items.length) return <Card><EmptyState icon={MessageSquare} title="No feedback yet" /></Card>
  return (
    <div className="space-y-3">
      {items.map((f) => (
        <Card key={f.id} className="p-4">
          <div className="flex flex-wrap items-center gap-2 mb-1">
            <p className="font-medium text-slate-800">{showStudent ? `To ${f.student_name}` : f.teacher_name}</p>
            {f.subject_name && <Badge tone="sky">{f.subject_name}</Badge>}
            <Badge tone="slate">{f.related_type}</Badge>
            <span className="ml-auto text-xs text-slate-400">{fmtDate(f.created_at, true)}</span>
          </div>
          <p className="text-sm text-slate-700 whitespace-pre-wrap">{f.message}</p>
        </Card>
      ))}
    </div>
  )
}

export default function StudentFeedback() {
  const { data, loading, error } = useApi(() => Feedback.list())
  return (
    <>
      <PageHeader title="Teacher Feedback" subtitle="Comments from your teachers on your progress, roadmap and work." />
      <Alert>{error}</Alert>
      {loading ? <Loading /> : <FeedbackList items={data || []} />}
    </>
  )
}
