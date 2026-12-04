import { Alert, Loading, PageHeader } from '../../components/ui'
import { useApi } from '../../hooks/useApi'
import { Feedback } from '../../services/api'
import { FeedbackList } from '../student/Feedback'

export default function TeacherFeedback() {
  const { data, loading, error } = useApi(() => Feedback.list())
  return (
    <>
      <PageHeader title="Sent Feedback" subtitle="Feedback you've given students. Send new feedback from a student's page." />
      <Alert>{error}</Alert>
      {loading ? <Loading /> : <FeedbackList items={data || []} showStudent />}
    </>
  )
}
