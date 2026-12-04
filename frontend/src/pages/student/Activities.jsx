import { ArrowRight, BookOpen, BrainCircuit, History, Play, Send, Sparkles, Trophy } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ActivityRewardBars } from '../../components/Charts'
import { RLExplanation, SubjectPicker, WorkflowTrace, useSubject } from '../../components/Domain'
import Markdown from '../../components/Markdown'
import { QuestionForm, QuestionResults, toAnswerPayload } from '../../components/Questions'
import { AiWorking, Alert, Badge, Button, Card, CardBody, CardHeader, Field, Loading, PageHeader, Select } from '../../components/ui'
import { useApi } from '../../hooks/useApi'
import { Activities, RL, errorMessage } from '../../services/api'
import { fmtDate, num, pct } from '../../utils/format'

function Sources({ sources }) {
  if (!sources?.length) return null
  return (
    <div className="mt-3 border-t border-slate-100 pt-3">
      <p className="text-xs font-semibold text-slate-500 mb-1">Sources</p>
      <ul className="space-y-1">{sources.map((s, i) => (
        <li key={i} className="text-xs text-slate-600"><BookOpen size={12} className="inline mr-1" /><b>{s.document_title}</b>, page {s.page} — <span className="text-slate-400">{s.excerpt?.slice(0, 120)}…</span></li>
      ))}</ul>
    </div>
  )
}

function ActivityContent({ content }) {
  return (
    <div className="space-y-4">
      {content.explanation && (
        <Card>
          <CardHeader title={content.explanation.title} subtitle={`Level: ${content.explanation.level} · material coverage: ${content.explanation.material_coverage}`} icon={Sparkles} accent="ai" />
          <CardBody>
            {!content.explanation.grounded && <Alert tone="warning" className="mb-3">{content.explanation.coverage_note || 'This explanation is not grounded in uploaded course material.'}</Alert>}
            <Markdown>{content.explanation.explanation}</Markdown>
            {content.explanation.key_points?.length > 0 && <><p className="mt-3 text-sm font-semibold">Key points</p><ul className="list-disc pl-5 text-sm">{content.explanation.key_points.map((k) => <li key={k}>{k}</li>)}</ul></>}
            {content.explanation.examples?.length > 0 && <><p className="mt-3 text-sm font-semibold">Examples</p><ul className="list-disc pl-5 text-sm">{content.explanation.examples.map((k) => <li key={k}>{k}</li>)}</ul></>}
            {content.explanation.practical_illustration && <p className="mt-3 text-sm"><b>In practice:</b> {content.explanation.practical_illustration}</p>}
            <Sources sources={content.explanation.sources} />
          </CardBody>
        </Card>
      )}
      {content.guided && (
        <Card>
          <CardHeader title={content.guided.title} subtitle="Worked example" icon={Sparkles} accent="ai" />
          <CardBody>
            <Markdown>{content.guided.worked_example}</Markdown>
            {content.guided.steps?.length > 0 && <ol className="list-decimal pl-5 text-sm mt-2 space-y-1">{content.guided.steps.map((s) => <li key={s}>{s}</li>)}</ol>}
            {content.guided.tips?.length > 0 && <div className="mt-3 rounded-lg bg-amber-50 p-3 text-sm"><b>Tips:</b> {content.guided.tips.join(' · ')}</div>}
            <Sources sources={content.sources} />
          </CardBody>
        </Card>
      )}
      {content.revision && (
        <Card>
          <CardHeader title={content.revision.title} subtitle="Revision summary" icon={Sparkles} accent="ai" />
          <CardBody>
            <Markdown>{content.revision.summary}</Markdown>
            <div className="grid gap-4 md:grid-cols-2 mt-3 text-sm">
              <div><p className="font-semibold">Remember</p><ul className="list-disc pl-5">{content.revision.key_points.map((k) => <li key={k}>{k}</li>)}</ul></div>
              <div><p className="font-semibold">Common mistakes</p><ul className="list-disc pl-5">{content.revision.common_mistakes.map((k) => <li key={k}>{k}</li>)}</ul></div>
            </div>
            <Sources sources={content.sources} />
          </CardBody>
        </Card>
      )}
    </div>
  )
}

function Outcome({ out }) {
  const it = out.interaction
  const rc = it.reward_components || {}
  const w = it.reward_breakdown?.weights_used || {}
  return (
    <div className="space-y-5">
      {it.reward_valid === false && (
        <Alert tone="info">
          {it.invalid_reason === 'no_baseline'
            ? 'No starting point was measured for this topic, so learning gain could not be calculated. Your answers updated your knowledge profile, but this outcome was not used to tune recommendations (completion alone is not treated as learning).'
            : 'No items were attempted, so this was not counted as a learning outcome.'}
        </Alert>
      )}
      <Card className="border-emerald-200">
        <CardHeader title={it.reward_valid === false ? 'Outcome recorded' : 'Outcome recorded - RL policy updated'}
          subtitle="Reward = weighted learning gain, completion and (later) retention" icon={Trophy} />
        <CardBody className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5 text-sm">
          <div><p className="text-xs text-slate-500">Before</p><p className="text-xl font-bold">{pct(it.pre_score)}</p></div>
          <div><p className="text-xs text-slate-500">After</p><p className="text-xl font-bold">{pct(it.post_score)}</p></div>
          <div><p className="text-xs text-slate-500">Learning gain (normalised)</p>
            <p className={`text-xl font-bold ${rc.learning_gain > 0 ? 'text-emerald-600' : rc.learning_gain < 0 ? 'text-rose-600' : ''}`}>{rc.learning_gain === null || rc.learning_gain === undefined ? 'n/a' : `${(rc.learning_gain * 100).toFixed(0)}%`}</p></div>
          <div><p className="text-xs text-slate-500">Completion</p><p className="text-xl font-bold">{pct((rc.completion ?? 0) * 100)}</p></div>
          <div><p className="text-xs text-slate-500">Reward</p><p className="text-xl font-bold text-violet-700">{num(it.reward)}</p></div>
          <div className="sm:col-span-2 lg:col-span-5 text-xs text-slate-500">
            Weights used: {Object.entries(w).map(([k, v]) => `${k.replace('_', ' ')} ${v}`).join(' · ')}
            {it.reward_breakdown?.notes?.map((n) => <p key={n} className="mt-1">• {n}</p>)}
          </div>
        </CardBody>
      </Card>
      {out.curriculum_adjusted && <Alert tone="ai">The Feedback & Adaptation Agent adjusted your roadmap: {out.replan_reason}.</Alert>}
      {out.warnings?.length > 0 && <Alert tone="warning">{out.warnings.join(' ')}</Alert>}
      {out.next_recommendation && (
        <Card className="border-violet-200">
          <CardHeader title={`Next: ${out.next_recommendation.action_label} · ${out.next_recommendation.topic_name}`} icon={BrainCircuit} accent="ai"
            action={<Link to={`/student/activities/${out.next_recommendation.activity_id}`}><Button size="sm" variant="ai">Start <ArrowRight size={14} /></Button></Link>} />
          <CardBody><RLExplanation interaction={out.next_recommendation} compact /></CardBody>
        </Card>
      )}
      <QuestionResults items={out.result.items} questions={out.questions} />
      <WorkflowTrace trace={out.workflow_trace} />
    </div>
  )
}

/** Optional pre-activity check (2 short open questions) so learning gain can be measured. Never compulsory. */
function BaselineStep({ activity, onDone }) {
  const [qs, setQs] = useState(null)
  const [answers, setAnswers] = useState({})
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  const open = async () => {
    setBusy('open'); setErr('')
    try {
      const r = await Activities.baseline(activity.id)
      if (!r.needed) onDone({ baseline_status: 'measured', interaction: { pre_score: r.pre_score } })
      else setQs(r.questions)
    } catch (e) { setErr(errorMessage(e)) } finally { setBusy('') }
  }
  const submit = async () => {
    setBusy('submit'); setErr('')
    try {
      const r = await Activities.submitBaseline(activity.id, toAnswerPayload(qs, answers))
      onDone({ baseline_status: 'measured', interaction: { pre_score: r.pre_score } })
    } catch (e) { setErr(errorMessage(e)) } finally { setBusy('') }
  }
  const skip = async () => {
    setBusy('skip'); setErr('')
    try { await Activities.skipBaseline(activity.id); onDone({ baseline_status: 'skipped', interaction: {} }) }
    catch (e) { setErr(errorMessage(e)) } finally { setBusy('') }
  }
  return (
    <Card className="border-sky-200">
      <CardHeader title="Optional: a quick starting-point check" icon={Sparkles}
        subtitle="Two short questions in your own words, so we can measure how much this activity actually helps you. Skip any time." />
      <CardBody className="space-y-3">
        <Alert>{err}</Alert>
        {!qs ? (
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="secondary" loading={busy === 'open'} onClick={open}>Take the quick check</Button>
            <Button size="sm" variant="ghost" loading={busy === 'skip'} onClick={skip}>Skip - just start learning</Button>
            <p className="w-full text-xs text-slate-500">If you skip, your answers in the activity still update your profile, but this activity's learning gain can't be measured, so it won't be used to tune recommendations.</p>
          </div>
        ) : busy === 'submit' ? <AiWorking label="Checking your starting point…" /> : (
          <>
            <QuestionForm questions={qs} answers={answers} onChange={setAnswers} askConfidence={false} />
            <div className="flex gap-2">
              <Button size="sm" onClick={submit}>Submit check</Button>
              <Button size="sm" variant="ghost" loading={busy === 'skip'} onClick={skip}>Skip</Button>
            </div>
          </>
        )}
      </CardBody>
    </Card>
  )
}

function ActivityRunner({ activityId }) {
  const navigate = useNavigate()
  const { data: act, loading, error, setData } = useApi(() => Activities.get(activityId), [activityId])
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  const [answers, setAnswers] = useState({})
  const [outcome, setOutcome] = useState(null)
  const [started, setStarted] = useState(Date.now())
  useEffect(() => { setOutcome(null); setAnswers({}); setErr('') }, [activityId])

  const load = async () => {
    setBusy('content')
    setErr('')
    try {
      const a = await Activities.content(activityId)
      setData({ ...act, ...a })
      setStarted(Date.now())
    } catch (e) { setErr(errorMessage(e)) } finally { setBusy('') }
  }
  const submit = async () => {
    setBusy('submit')
    setErr('')
    try {
      setOutcome(await RL.feedback({ interaction_id: act.interaction_id, answers: toAnswerPayload(act.content.questions, answers),
        time_spent_seconds: Math.round((Date.now() - started) / 1000) }))
    } catch (e) { setErr(errorMessage(e)) } finally { setBusy('') }
  }

  if (loading) return <Loading />
  if (error) return <Alert>{error}</Alert>
  const interaction = act.interaction

  return (
    <div className="space-y-5">
      <Card className="border-violet-200">
        <CardHeader title={act.title} subtitle={`Recommended ${fmtDate(act.created_at, true)}`} icon={BrainCircuit} accent="ai"
          action={<Badge tone={act.status === 'completed' ? 'emerald' : 'amber'}>{act.status}</Badge>} />
        <CardBody>{interaction && <RLExplanation interaction={interaction} />}</CardBody>
      </Card>
      <Alert>{err}</Alert>

      {outcome ? <Outcome out={outcome} /> : busy === 'content' ? <Card><AiWorking label="Curriculum Agent is preparing your activity…" /></Card>
        : busy === 'submit' ? <Card><AiWorking label="Evaluating, computing reward and updating the RL policy…" /></Card>
        : act.status === 'pending' ? (
          <>
            {interaction?.pre_score === null && ['missing', 'offered'].includes(act.baseline_status) && (
              <BaselineStep activity={act} onDone={(patch) => setData({ ...act, ...patch, interaction: { ...interaction, ...patch.interaction } })} />
            )}
            <Card className="p-6 text-center">
              <p className="text-sm text-slate-600 mb-1">{interaction?.action_description}</p>
              {interaction?.pre_score !== null && interaction?.pre_score !== undefined && (
                <p className="text-xs text-slate-500 mb-3">Starting point (measured): {pct(interaction.pre_score)}</p>
              )}
              <Button variant="ai" icon={Play} onClick={load} className="mt-3">Start activity</Button>
            </Card>
          </>
        ) : act.status === 'ready' ? (
          <>
            <ActivityContent content={act.content} />
            <h3 className="font-semibold text-slate-900">Check your understanding</h3>
            <QuestionForm questions={act.content.questions} answers={answers} onChange={setAnswers} />
            <Button icon={Send} className="w-full" onClick={submit}>Submit &amp; record outcome</Button>
          </>
        ) : (
          <>
            {interaction && <Outcome out={{ interaction, result: act.result, questions: act.questions || [], workflow_trace: act.workflow_trace }} />}
            <Button variant="secondary" onClick={() => navigate('/student/activities')}>Back to activities</Button>
          </>
        )}
    </div>
  )
}

function Hub() {
  const navigate = useNavigate()
  const [subjectId, setSubjectId] = useState('')
  const { data: subject } = useSubject(subjectId)
  const [topicId, setTopicId] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const list = useApi(() => Activities.list())
  const stats = useApi(() => RL.stats())
  const recommend = async () => {
    setBusy(true)
    setErr('')
    try {
      const r = await RL.recommend({ subject_id: subjectId, ...(topicId ? { topic_id: topicId } : {}) })
      navigate(`/student/activities/${r.activity_id}`)
    } catch (e) { setErr(errorMessage(e)) } finally { setBusy(false) }
  }
  const mine = stats.data?.mine
  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <Card className="lg:col-span-2 border-violet-200">
        <CardHeader title="Get your next learning activity" subtitle="A contextual bandit (LinUCB) chooses among 6 activity types based on your current learning state" icon={BrainCircuit} accent="ai" />
        <CardBody className="space-y-4">
          <Alert>{err}</Alert>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Subject"><SubjectPicker value={subjectId} onChange={(v) => { setSubjectId(v); setTopicId('') }} /></Field>
            <Field label="Topic" hint="Auto = next roadmap item, else your weakest topic">
              <Select value={topicId} onChange={(e) => setTopicId(e.target.value)}>
                <option value="">Auto</option>{subject?.topics?.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </Select>
            </Field>
          </div>
          <Button variant="ai" icon={Sparkles} loading={busy} disabled={!subjectId} onClick={recommend}>Recommend activity</Button>
        </CardBody>
      </Card>
      <Card>
        <CardHeader title="Policy status" icon={Trophy} />
        <CardBody className="text-sm space-y-2">
          {stats.data && <>
            <p>{stats.data.global.learning_status}</p>
            <p className="text-xs text-slate-500">Strategy: {stats.data.global.strategy} · your completed activities: {mine?.actions.reduce((a, x) => a + x.observed, 0) || 0}</p>
          </>}
        </CardBody>
      </Card>
      {mine && mine.actions.some((a) => a.observed) && (
        <Card className="lg:col-span-2">
          <CardHeader title="What works for you" subtitle="Average observed reward per activity type (your outcomes only)" icon={Trophy} />
          <CardBody><ActivityRewardBars actions={mine.actions} /></CardBody>
        </Card>
      )}
      <Card className={mine && mine.actions.some((a) => a.observed) ? '' : 'lg:col-span-3'}>
        <CardHeader title="Activity history" icon={History} />
        <CardBody className="space-y-1">
          {list.loading && <Loading />}
          {list.data?.length === 0 && <p className="text-sm text-slate-500">No activities yet.</p>}
          {list.data?.map((a) => (
            <Link key={a.id} to={`/student/activities/${a.id}`} className="flex items-center justify-between gap-2 rounded-lg px-2 py-1.5 hover:bg-slate-50">
              <div className="min-w-0"><p className="text-sm truncate">{a.title}</p><p className="text-xs text-slate-400">{fmtDate(a.created_at, true)}</p></div>
              {a.status === 'completed' ? <Badge tone="emerald">reward {num(a.reward)}</Badge> : <Badge tone="amber">{a.status}</Badge>}
            </Link>
          ))}
        </CardBody>
      </Card>
    </div>
  )
}

export default function StudentActivities() {
  const { id } = useParams()
  return (
    <>
      <PageHeader title="Adaptive Learning Activities" subtitle="Recommended by reinforcement learning, delivered by AI agents, rewarded by your actual learning outcomes."
        actions={id && <Link to="/student/activities"><Button variant="secondary" size="sm">All activities</Button></Link>} />
      {id ? <ActivityRunner activityId={id} /> : <Hub />}
    </>
  )
}
