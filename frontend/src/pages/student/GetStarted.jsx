import { ArrowRight, BookOpenCheck, CheckCircle2, ClipboardCheck, GraduationCap, MessageCircle, Play, UserCog } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { SubjectPicker } from '../../components/Domain'
import { Alert, Badge, Button, Card, EmptyState, Loading, PageHeader, cx } from '../../components/ui'
import { useApi } from '../../hooks/useApi'
import { RL, Students, errorMessage } from '../../services/api'

/** Learning-first onboarding: every method is optional and they can be combined. */
export default function GetStarted() {
  const navigate = useNavigate()
  const [subjectId, setSubjectId] = useState('')
  const { data: dash, loading } = useApi(() => Students.dashboard())
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const sub = dash?.subjects?.find((s) => s.subject_id === subjectId)
  const ob = sub?.onboarding || {}
  const ks = sub?.knowledge_status || {}

  const startDirectly = async () => {
    setBusy(true)
    setErr('')
    try {
      const rec = await RL.recommend({ subject_id: subjectId })
      navigate(`/student/activities/${rec.activity_id}`)
    } catch (e) { setErr(errorMessage(e)) } finally { setBusy(false) }
  }

  const options = [
    { key: 'conversation', icon: MessageCircle, ai: true, title: 'Chat with an AI teacher',
      text: 'A relaxed conversation: tell it what you find hard, explain ideas in your own words. No grades, no multiple choice.',
      done: ob.conversational, doneLabel: (n) => `${n} conversation${n === 1 ? '' : 's'}`, to: '/student/conversation', cta: 'Start conversation' },
    { key: 'self', icon: UserCog, title: 'Tell us about yourself',
      text: 'Familiarity, topics you have studied or struggle with, goals, study time and preferred ways to learn. Used only as a gentle starting estimate.',
      done: ob.self_assessment ? 1 : 0, doneLabel: () => 'Completed', to: '/student/profile#self-assessment', cta: 'Self-assessment' },
    { key: 'records', icon: GraduationCap, title: 'Add previous results',
      text: 'Earlier grades, test results or completed topics. Your teacher can also add verified records.',
      done: ob.academic_records, doneLabel: (n) => `${n} record${n === 1 ? '' : 's'}`, to: '/student/profile#academic-records', cta: 'Add records' },
    { key: 'diagnostic', icon: ClipboardCheck, title: 'Take a diagnostic',
      text: 'A short mixed set of questions. You choose the types - descriptive, scenario, problem-solving, coding or MCQ.',
      done: ob.diagnostic, doneLabel: (n) => `${n} completed`, to: '/student/assessment', cta: 'Diagnostic' },
  ]

  if (loading) return <Loading />
  if (!dash?.subjects?.length) {
    return (
      <>
        <PageHeader title="Get started" />
        <Card><EmptyState icon={BookOpenCheck} title="Enrol in a subject first" action={<Link to="/student/subjects"><Button>Browse subjects</Button></Link>} /></Card>
      </>
    )
  }

  return (
    <>
      <PageHeader title="How would you like to start?"
        subtitle="Pick any of these or combine them. None is compulsory - you can also start learning straight away and the system learns about you as you go."
        actions={<SubjectPicker value={subjectId} onChange={setSubjectId} className="w-64" />} />
      <Alert className="mb-4">{err}</Alert>
      {sub && (
        <Card className="p-4 mb-5 flex flex-wrap items-center gap-3 text-sm">
          <span className="font-medium text-slate-700">What we know about your {sub.subject_name} topics:</span>
          <Badge tone="emerald">{ks.measured || 0} measured</Badge>
          <Badge tone="amber">{ks.estimated || 0} estimated</Badge>
          <Badge tone="slate">{ks.unknown || 0} unknown</Badge>
          <span className="text-xs text-slate-500">Unknown is fine - we never guess a score without evidence.</span>
        </Card>
      )}
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {options.map((o) => (
          <Card key={o.key} className={cx('flex flex-col p-5', o.ai && 'border-violet-200')}>
            <div className="flex items-start justify-between gap-2">
              <span className={cx('rounded-lg p-2', o.ai ? 'bg-violet-50 text-violet-600' : 'bg-navy-50 text-navy-700')}><o.icon size={20} /></span>
              {o.done > 0 && <Badge tone="emerald"><CheckCircle2 size={12} /> {o.doneLabel(o.done)}</Badge>}
            </div>
            <h3 className="mt-3 font-semibold text-slate-900">{o.title}</h3>
            <p className="mt-1 text-sm text-slate-600 flex-1">{o.text}</p>
            <Link to={o.to} className="mt-4"><Button variant={o.ai ? 'ai' : 'secondary'} size="sm">{o.cta} <ArrowRight size={14} /></Button></Link>
          </Card>
        ))}
        <Card className="flex flex-col p-5 border-emerald-200 bg-emerald-50/30">
          <span className="rounded-lg p-2 bg-emerald-50 text-emerald-600 w-fit"><Play size={20} /></span>
          <h3 className="mt-3 font-semibold text-slate-900">Start learning directly</h3>
          <p className="mt-1 text-sm text-slate-600 flex-1">
            Skip all assessments. The adaptive engine picks a first activity and gathers evidence from how you learn.
            {ob.activities > 0 && ` You've completed ${ob.activities} activit${ob.activities === 1 ? 'y' : 'ies'}.`}
          </p>
          <Button className="mt-4 w-fit" size="sm" variant="success" icon={Play} loading={busy} disabled={!subjectId} onClick={startDirectly}>Start learning</Button>
        </Card>
      </div>
    </>
  )
}
