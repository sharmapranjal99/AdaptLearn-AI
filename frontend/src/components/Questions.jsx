import { CheckCircle2, Lightbulb, XCircle } from 'lucide-react'
import { useState } from 'react'
import { QTYPE_LABELS } from '../utils/format'
import { Badge, Textarea, cx } from './ui'

const CONF = ['Guessing', 'Unsure', 'Somewhat sure', 'Confident', 'Certain']

/** Answer form for a list of public questions. answers: {[qid]: {answer, confidence}} */
export function QuestionForm({ questions, answers, onChange, askConfidence = true }) {
  const set = (qid, patch) => onChange({ ...answers, [qid]: { ...(answers[qid] || {}), ...patch } })
  return (
    <div className="space-y-4">
      {questions.map((q, i) => (
        <QuestionInput key={q.id} index={i} q={q} value={answers[q.id] || {}} onChange={(p) => set(q.id, p)} askConfidence={askConfidence} />
      ))}
    </div>
  )
}

function QuestionInput({ q, index, value, onChange, askConfidence }) {
  const [showHint, setShowHint] = useState(false)
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-center gap-2 mb-2">
        <span className="text-xs font-semibold text-slate-400">Q{index + 1}</span>
        <Badge tone="navy">{QTYPE_LABELS[q.type] || q.type}</Badge>
        <Badge tone="slate">{q.difficulty}</Badge>
        {q.topic_name && <Badge tone="sky">{q.topic_name}</Badge>}
        <span className="ml-auto text-xs text-slate-400">{q.max_points} pt{q.max_points === 1 ? '' : 's'}</span>
      </div>
      <p className="text-sm text-slate-800 whitespace-pre-wrap mb-3">{q.prompt}</p>
      {q.type === 'mcq' ? (
        <div className="space-y-2">
          {(q.options || []).map((opt, oi) => (
            <label key={oi} className={cx('flex items-start gap-2.5 rounded-lg border px-3 py-2 text-sm cursor-pointer transition-colors',
              value.answer === oi ? 'border-navy-600 bg-navy-50' : 'border-slate-200 hover:bg-slate-50')}>
              <input type="radio" className="mt-0.5" checked={value.answer === oi} onChange={() => onChange({ answer: oi })} />
              <span><span className="font-semibold mr-1">{String.fromCharCode(65 + oi)}.</span>{opt}</span>
            </label>
          ))}
        </div>
      ) : (
        <Textarea
          rows={q.type === 'coding' ? 8 : 4}
          className={q.type === 'coding' ? 'font-mono text-xs' : ''}
          placeholder={q.type === 'coding' ? '# Write your code here' : 'Write your answer…'}
          value={value.answer || ''}
          onChange={(e) => onChange({ answer: e.target.value })}
        />
      )}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        {askConfidence && (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-xs text-slate-500">Confidence:</span>
            {CONF.map((c, ci) => (
              <button type="button" key={c} onClick={() => onChange({ confidence: ci + 1 })} title={c}
                className={cx('rounded-md border px-2 py-0.5 text-xs transition-colors',
                  value.confidence === ci + 1 ? 'border-violet-500 bg-violet-50 text-violet-700' : 'border-slate-200 text-slate-500 hover:bg-slate-50')}>
                {ci + 1}
              </button>
            ))}
            {value.confidence && <span className="text-xs text-violet-600">{CONF[value.confidence - 1]}</span>}
          </div>
        )}
        {q.hint && (
          <button type="button" onClick={() => setShowHint(!showHint)} className="ml-auto inline-flex items-center gap-1 text-xs text-amber-600 hover:underline">
            <Lightbulb size={13} /> {showHint ? 'Hide hint' : 'Show hint'}
          </button>
        )}
      </div>
      {showHint && <p className="mt-2 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">{q.hint}</p>}
    </div>
  )
}

export function toAnswerPayload(questions, answers) {
  return questions.map((q) => ({ question_id: q.id, answer: answers[q.id]?.answer ?? null, confidence: answers[q.id]?.confidence ?? null }))
}

/** Graded results: items from the evaluation + revealed questions (answer keys). */
export function QuestionResults({ items, questions }) {
  const byId = Object.fromEntries((questions || []).map((q) => [q.id, q]))
  return (
    <div className="space-y-3">
      {items.map((it, i) => {
        const q = byId[it.question_id] || {}
        const full = it.awarded_points >= it.max_points
        const zero = it.awarded_points === 0
        return (
          <div key={it.question_id} className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex flex-wrap items-center gap-2 mb-2">
              {full ? <CheckCircle2 size={16} className="text-emerald-500" /> : <XCircle size={16} className={zero ? 'text-rose-500' : 'text-amber-500'} />}
              <span className="text-xs font-semibold text-slate-400">Q{i + 1}</span>
              <Badge tone="navy">{QTYPE_LABELS[it.type] || it.type}</Badge>
              {it.topic_name && <Badge tone="sky">{it.topic_name}</Badge>}
              <Badge tone={it.graded_by === 'llm_rubric' ? 'violet' : 'slate'}>{it.graded_by === 'llm_rubric' ? 'AI rubric graded' : 'Auto graded'}</Badge>
              <span className={cx('ml-auto text-sm font-semibold', full ? 'text-emerald-600' : zero ? 'text-rose-600' : 'text-amber-600')}>
                {it.awarded_points}/{it.max_points}
              </span>
            </div>
            <p className="text-sm text-slate-800 whitespace-pre-wrap">{q.prompt}</p>
            {q.type === 'mcq' && q.options && (
              <ul className="mt-2 space-y-1 text-sm">
                {q.options.map((o, oi) => (
                  <li key={oi} className={cx('rounded px-2 py-1',
                    oi === q.answer_key?.correct_option ? 'bg-emerald-50 text-emerald-800 font-medium' : oi === it.answer ? 'bg-rose-50 text-rose-800' : 'text-slate-600')}>
                    {String.fromCharCode(65 + oi)}. {o}
                    {oi === it.answer && <span className="ml-2 text-xs">(your answer)</span>}
                  </li>
                ))}
              </ul>
            )}
            {q.type !== 'mcq' && (
              <div className="mt-2 grid gap-2 md:grid-cols-2">
                <div className="rounded-lg bg-slate-50 p-2.5">
                  <p className="text-xs font-semibold text-slate-500 mb-1">Your answer</p>
                  <p className="text-xs text-slate-700 whitespace-pre-wrap">{it.answer || <em>Not answered</em>}</p>
                </div>
                {q.answer_key?.model_answer && (
                  <div className="rounded-lg bg-emerald-50 p-2.5">
                    <p className="text-xs font-semibold text-emerald-700 mb-1">Model answer</p>
                    <p className="text-xs text-emerald-900 whitespace-pre-wrap">{q.answer_key.model_answer}</p>
                  </div>
                )}
              </div>
            )}
            <p className="mt-2 text-sm text-slate-600"><span className="font-medium">Feedback:</span> {it.feedback}</p>
            {it.misconception && <p className="mt-1 text-xs text-rose-700"><span className="font-semibold">Possible misconception:</span> {it.misconception}</p>}
            {q.explanation && <p className="mt-1 text-xs text-slate-500"><span className="font-semibold">Explanation:</span> {q.explanation}</p>}
            {it.confidence && <p className="mt-1 text-xs text-violet-600">Your confidence: {it.confidence}/5</p>}
          </div>
        )
      })}
    </div>
  )
}
