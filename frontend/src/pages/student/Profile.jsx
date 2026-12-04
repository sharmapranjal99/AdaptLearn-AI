import { Save, Sparkles, UserCog } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import AcademicRecords from '../../components/AcademicRecords'
import { ProfileView, SubjectPicker } from '../../components/Domain'
import { Alert, Button, Card, CardBody, CardHeader, EmptyState, Field, Input, Loading, MultiToggle, PageHeader, Textarea, cx } from '../../components/ui'
import { useApi } from '../../hooks/useApi'
import { AI, Students, errorMessage } from '../../services/api'
import { ACTIVITY_LABELS } from '../../utils/format'

function Scale({ value, onChange, low, high }) {
  return (
    <div className="flex items-center gap-1">
      <span className="text-[11px] text-slate-400 w-16 text-right">{low}</span>
      {[1, 2, 3, 4, 5].map((n) => (
        <button type="button" key={n} onClick={() => onChange(value === n ? null : n)}
          className={cx('h-7 w-7 rounded-md border text-xs font-medium', value === n ? 'border-navy-700 bg-navy-700 text-white' : 'border-slate-300 text-slate-600 hover:bg-slate-50')}>{n}</button>
      ))}
      <span className="text-[11px] text-slate-400 w-16">{high}</span>
    </div>
  )
}

function SelfAssessmentForm({ profile, onSaved }) {
  const [goals, setGoals] = useState('')
  const [minutes, setMinutes] = useState('')
  const [ratings, setRatings] = useState({})
  const [sr, setSr] = useState({})
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)
  useEffect(() => {
    setGoals((profile.learning_goals || []).join('\n'))
    setMinutes(profile.daily_study_minutes || '')
    setRatings(profile.self_assessment || {})
    const s = profile.self_report || {}
    setSr({ familiarity: s.familiarity ?? null, confidence: s.confidence ?? null, theory_experience: s.theory_experience ?? null,
      practical_experience: s.practical_experience ?? null, studied_topics: s.studied_topics || [], struggling_topics: s.struggling_topics || [],
      preferred_activities: s.preferred_activities || [], difficulties: s.difficulties || '' })
  }, [profile])
  const topicOpts = profile.topics.map((t) => ({ value: t.id, label: t.name }))

  const save = async () => {
    setBusy(true)
    setMsg(null)
    try {
      const body = { subject_id: profile.subject_id, learning_goals: goals.split('\n').map((g) => g.trim()).filter(Boolean),
        self_assessment: ratings, self_report: sr }
      if (minutes) body.daily_study_minutes = +minutes
      onSaved(await Students.updateProfile(body))
      setMsg({ tone: 'success', text: 'Saved. These are kept as self-reported starting estimates, separate from measured knowledge.' })
    } catch (e) { setMsg({ tone: 'error', text: errorMessage(e) }) } finally { setBusy(false) }
  }

  return (
    <Card id="self-assessment">
      <CardHeader title="Self-assessment" subtitle="Optional. Used only as a low-weight starting point - never as verified mastery." icon={UserCog} />
      <CardBody className="space-y-5">
        {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}
        <div className="grid gap-4 md:grid-cols-2">
          <Field label="How familiar are you with this subject?"><Scale value={sr.familiarity} onChange={(v) => setSr({ ...sr, familiarity: v })} low="new to it" high="very" /></Field>
          <Field label="How confident do you feel overall?"><Scale value={sr.confidence} onChange={(v) => setSr({ ...sr, confidence: v })} low="not at all" high="very" /></Field>
          <Field label="Theoretical experience"><Scale value={sr.theory_experience} onChange={(v) => setSr({ ...sr, theory_experience: v })} low="none" high="a lot" /></Field>
          <Field label="Practical / hands-on experience"><Scale value={sr.practical_experience} onChange={(v) => setSr({ ...sr, practical_experience: v })} low="none" high="a lot" /></Field>
        </div>
        <Field label="Topics you have studied before"><MultiToggle options={topicOpts} value={sr.studied_topics || []} onChange={(v) => setSr({ ...sr, studied_topics: v })} /></Field>
        <Field label="Topics you struggle with"><MultiToggle options={topicOpts} value={sr.struggling_topics || []} onChange={(v) => setSr({ ...sr, struggling_topics: v })} /></Field>
        <Field label="How do you prefer to learn?" hint="Used as a small initial preference; real outcomes take over as you learn.">
          <MultiToggle options={Object.entries(ACTIVITY_LABELS).map(([value, label]) => ({ value, label }))} value={sr.preferred_activities || []}
            onChange={(v) => setSr({ ...sr, preferred_activities: v })} />
        </Field>
        <Field label="What do you find difficult?"><Textarea value={sr.difficulties || ''} maxLength={1000} onChange={(e) => setSr({ ...sr, difficulties: e.target.value })} /></Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Learning goals" hint="One per line"><Textarea value={goals} onChange={(e) => setGoals(e.target.value)} /></Field>
          <Field label="Daily study time (minutes)"><Input type="number" min={10} max={600} value={minutes} onChange={(e) => setMinutes(e.target.value)} /></Field>
        </div>
        <div>
          <p className="text-sm font-medium text-slate-700 mb-2">Rate each topic (1 = no idea, 5 = very confident)</p>
          <div className="space-y-2">
            {profile.topics.map((t) => (
              <div key={t.id} className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-sm text-slate-700">{t.name}</span>
                <Scale value={ratings[t.id]} onChange={(v) => { const r = { ...ratings }; if (v) r[t.id] = v; else delete r[t.id]; setRatings(r) }} low="" high="" />
              </div>
            ))}
          </div>
        </div>
        <Button icon={Save} loading={busy} onClick={save}>Save self-assessment</Button>
      </CardBody>
    </Card>
  )
}

export default function StudentProfile() {
  const location = useLocation()
  const [subjectId, setSubjectId] = useState('')
  const { data: profile, loading, error, setData, reload } = useApi(() => (subjectId ? Students.profile(subjectId) : Promise.resolve(null)), [subjectId])
  const [analysing, setAnalysing] = useState(false)
  const [err, setErr] = useState('')
  useEffect(() => {
    if (profile && location.hash) setTimeout(() => document.querySelector(location.hash)?.scrollIntoView({ behavior: 'smooth' }), 100)
  }, [profile?.id, location.hash]) // eslint-disable-line react-hooks/exhaustive-deps
  const analyse = async () => {
    setAnalysing(true)
    setErr('')
    try {
      const analysis = await AI.profileAnalysis({ subject_id: subjectId })
      setData({ ...profile, analysis })
    } catch (e) { setErr(errorMessage(e)) } finally { setAnalysing(false) }
  }
  return (
    <>
      <PageHeader title="Knowledge Profile" subtitle="Built from evidence across every method: conversations, practical work, assignments, activities and diagnostics. Self-reports are kept separate."
        actions={<>
          <SubjectPicker value={subjectId} onChange={setSubjectId} className="w-64" />
          <Button variant="ai" icon={Sparkles} loading={analysing} disabled={!profile} onClick={analyse}>Run AI analysis</Button>
        </>} />
      <Alert className="mb-4">{error || err}</Alert>
      {loading ? <Loading /> : !profile ? (
        <Card><EmptyState title="No subject selected" message="Enrol in a subject first (My Subjects), then select it above." /></Card>
      ) : (
        <div className="space-y-5">
          <ProfileView profile={profile} />
          <SelfAssessmentForm profile={profile} onSaved={setData} />
          <AcademicRecords subject={{ id: profile.subject_id, topics: profile.topics }} onChange={reload} />
        </div>
      )}
    </>
  )
}
