/* Chart components (Recharts). Conventions: recessive grid/axes, 2px lines, rounded bar
   ends, hover tooltips on every chart, legends whenever there are >= 2 series, single-hue
   bars for single-measure magnitude. Text uses slate inks, never series colors. */
import {
  Bar, BarChart, CartesianGrid, Cell, LabelList, Legend, Line, LineChart, PolarAngleAxis, PolarGrid, PolarRadiusAxis,
  Radar, RadarChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { DIMENSION_COLORS, DIMENSION_LABELS, SINGLE_HUE, fmtDate } from '../utils/format'

const AXIS = { fontSize: 11, fill: '#64748b' }
const GRID = '#eef2f7'

function TooltipBox({ active, payload, label, valueSuffix = '%', labelFormatter }) {
  if (!active || !payload?.length) return null
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 shadow-md text-xs">
      <p className="font-semibold text-slate-800 mb-1">{labelFormatter ? labelFormatter(label) : label}</p>
      {payload.filter((p) => p.value !== null && p.value !== undefined).map((p) => (
        <p key={p.dataKey} className="flex items-center gap-1.5 text-slate-600">
          <span className="inline-block h-2 w-2 rounded-full" style={{ background: p.color || p.payload?.fill }} />
          {p.name}: <span className="font-semibold text-slate-900">{typeof p.value === 'number' ? p.value.toFixed(1) : p.value}{valueSuffix}</span>
        </p>
      ))}
    </div>
  )
}

/** Profile dimensions as a radar. Unknown dimensions are omitted, not drawn as zero. */
export function DimensionRadar({ dimensions }) {
  const data = Object.entries(DIMENSION_LABELS)
    .filter(([k]) => dimensions?.[k] !== null && dimensions?.[k] !== undefined)
    .map(([k, label]) => ({ dim: label, value: dimensions[k] }))
  if (data.length < 3) return <DimensionBars dimensions={dimensions} />
  return (
    <ResponsiveContainer width="100%" height={240}>
      <RadarChart data={data} outerRadius="72%">
        <PolarGrid stroke="#e2e8f0" />
        <PolarAngleAxis dataKey="dim" tick={{ ...AXIS, fontSize: 10 }} />
        <PolarRadiusAxis domain={[0, 100]} tick={false} axisLine={false} />
        <Radar name="Score" dataKey="value" stroke={SINGLE_HUE} strokeWidth={2} fill={SINGLE_HUE} fillOpacity={0.15} dot={{ r: 4, fill: SINGLE_HUE }} />
        <Tooltip content={<TooltipBox />} />
      </RadarChart>
    </ResponsiveContainer>
  )
}

function DimensionBars({ dimensions }) {
  return (
    <div className="space-y-3 py-2">
      {Object.entries(DIMENSION_LABELS).map(([k, label]) => {
        const v = dimensions?.[k]
        return (
          <div key={k}>
            <div className="flex justify-between text-xs mb-1">
              <span className="text-slate-600">{label}</span>
              <span className="font-semibold text-slate-800">{v === null || v === undefined ? 'Unknown' : `${Math.round(v)}%`}</span>
            </div>
            <div className="h-2 rounded-full bg-slate-100 overflow-hidden">
              {v !== null && v !== undefined && <div className="h-full rounded-full" style={{ width: `${v}%`, background: SINGLE_HUE }} />}
            </div>
          </div>
        )
      })}
    </div>
  )
}

/** Horizontal single-hue bars of topic mastery; unknown topics are listed but not plotted as 0. */
export function TopicMasteryBars({ topics, height }) {
  const known = (topics || []).filter((t) => t.score !== null && t.score !== undefined)
  const unknown = (topics || []).filter((t) => t.score === null || t.score === undefined)
  return (
    <div>
      {known.length > 0 && (
        <ResponsiveContainer width="100%" height={height || Math.max(120, known.length * 38)}>
          <BarChart data={known} layout="vertical" margin={{ left: 8, right: 40, top: 4, bottom: 4 }} barCategoryGap={8}>
            <CartesianGrid horizontal={false} stroke={GRID} />
            <XAxis type="number" domain={[0, 100]} tick={AXIS} tickLine={false} axisLine={false} />
            <YAxis type="category" dataKey="name" width={130} tick={AXIS} tickLine={false} axisLine={false} />
            <Tooltip content={<TooltipBox />} cursor={{ fill: '#f1f5f9' }} />
            <Bar dataKey="score" name="Mastery" fill={SINGLE_HUE} radius={[0, 4, 4, 0]} maxBarSize={18}>
              <LabelList dataKey="score" position="right" formatter={(v) => `${Math.round(v)}%`} style={{ fontSize: 11, fill: '#334155' }} />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      )}
      {unknown.length > 0 && (
        <p className="text-xs text-slate-500 mt-2">No evidence yet: {unknown.map((t) => t.name).join(', ')}</p>
      )}
    </div>
  )
}

/** Mastery & dimensions over time (one axis, 0-100). */
export function MasteryTimeline({ points }) {
  const data = (points || []).map((p) => ({ ...p, label: fmtDate(p.at) }))
  const keys = ['overall_mastery', 'theoretical_knowledge', 'conceptual_understanding', 'practical_skills']
  const names = { overall_mastery: 'Overall mastery', ...DIMENSION_LABELS }
  return (
    <ResponsiveContainer width="100%" height={260}>
      <LineChart data={data} margin={{ left: -10, right: 12, top: 8 }}>
        <CartesianGrid vertical={false} stroke={GRID} />
        <XAxis dataKey="label" tick={AXIS} tickLine={false} axisLine={{ stroke: '#e2e8f0' }} minTickGap={24} />
        <YAxis domain={[0, 100]} tick={AXIS} tickLine={false} axisLine={false} />
        <Tooltip content={<TooltipBox />} />
        <Legend wrapperStyle={{ fontSize: 11, color: '#475569' }} iconType="circle" iconSize={8} />
        {keys.map((k) => (
          <Line key={k} type="monotone" dataKey={k} name={names[k]} stroke={DIMENSION_COLORS[k]} strokeWidth={2}
            dot={{ r: 4 }} activeDot={{ r: 5 }} connectNulls />
        ))}
      </LineChart>
    </ResponsiveContainer>
  )
}

/** Single-series score timeline (assessments, submissions). */
export function ScoreTimeline({ data, name = 'Score' }) {
  const rows = (data || []).filter((d) => d.score !== null && d.score !== undefined).map((d) => ({ ...d, label: fmtDate(d.at) }))
  return (
    <ResponsiveContainer width="100%" height={220}>
      <LineChart data={rows} margin={{ left: -10, right: 12, top: 8 }}>
        <CartesianGrid vertical={false} stroke={GRID} />
        <XAxis dataKey="label" tick={AXIS} tickLine={false} axisLine={{ stroke: '#e2e8f0' }} minTickGap={24} />
        <YAxis domain={[0, 100]} tick={AXIS} tickLine={false} axisLine={false} />
        <Tooltip content={<TooltipBox labelFormatter={(l) => l} />} />
        <Line type="monotone" dataKey="score" name={name} stroke={SINGLE_HUE} strokeWidth={2} dot={{ r: 4 }} activeDot={{ r: 5 }} />
      </LineChart>
    </ResponsiveContainer>
  )
}

/** RL activity effectiveness: average observed reward per activity (single measure -> single hue). */
export function ActivityRewardBars({ actions }) {
  const data = (actions || []).map((a) => ({ name: a.label, reward: a.avg_reward === null ? null : +(a.avg_reward * 100).toFixed(1), n: a.observed }))
  return (
    <ResponsiveContainer width="100%" height={Math.max(180, data.length * 36)}>
      <BarChart data={data} layout="vertical" margin={{ left: 8, right: 70, top: 4, bottom: 4 }} barCategoryGap={8}>
        <CartesianGrid horizontal={false} stroke={GRID} />
        <XAxis type="number" domain={[0, 100]} tick={AXIS} tickLine={false} axisLine={false} tickFormatter={(v) => (v / 100).toFixed(1)} />
        <YAxis type="category" dataKey="name" width={160} tick={AXIS} tickLine={false} axisLine={false} />
        <Tooltip cursor={{ fill: '#f1f5f9' }} content={({ active, payload, label }) => active && payload?.length ? (
          <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 shadow-md text-xs">
            <p className="font-semibold text-slate-800">{label}</p>
            <p className="text-slate-600">Avg reward: <b className="text-slate-900">{payload[0].payload.reward === null ? 'no data' : (payload[0].payload.reward / 100).toFixed(2)}</b></p>
            <p className="text-slate-600">Observed outcomes: <b className="text-slate-900">{payload[0].payload.n}</b></p>
          </div>) : null} />
        <Bar dataKey="reward" name="Avg reward" fill={SINGLE_HUE} radius={[0, 4, 4, 0]} maxBarSize={18}>
          <LabelList dataKey="n" position="right" formatter={(n) => `n=${n}`} style={{ fontSize: 11, fill: '#64748b' }} />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  )
}

/** Pre vs post scores per completed RL activity (two series, legend + tooltip). */
export function PrePostBars({ rows }) {
  const data = (rows || []).slice(-10).map((r, i) => ({ name: `${i + 1}. ${r.topic || ''}`.slice(0, 22), pre: r.pre, post: r.post }))
  return (
    <ResponsiveContainer width="100%" height={240}>
      <BarChart data={data} margin={{ left: -10, right: 8, top: 8 }} barGap={2}>
        <CartesianGrid vertical={false} stroke={GRID} />
        <XAxis dataKey="name" tick={{ ...AXIS, fontSize: 10 }} tickLine={false} axisLine={{ stroke: '#e2e8f0' }} interval={0} />
        <YAxis domain={[0, 100]} tick={AXIS} tickLine={false} axisLine={false} />
        <Tooltip content={<TooltipBox />} cursor={{ fill: '#f1f5f9' }} />
        <Legend wrapperStyle={{ fontSize: 11 }} iconType="circle" iconSize={8} />
        <Bar dataKey="pre" name="Before (pre-score)" fill="#94a3b8" radius={[4, 4, 0, 0]} maxBarSize={22} />
        <Bar dataKey="post" name="After (activity score)" fill={SINGLE_HUE} radius={[4, 4, 0, 0]} maxBarSize={22} />
      </BarChart>
    </ResponsiveContainer>
  )
}

/** Generic vertical single-hue bar chart (counts). */
export function SimpleBars({ data, xKey, yKey, name, suffix = '' }) {
  return (
    <ResponsiveContainer width="100%" height={220}>
      <BarChart data={data} margin={{ left: -10, right: 8, top: 16 }}>
        <CartesianGrid vertical={false} stroke={GRID} />
        <XAxis dataKey={xKey} tick={{ ...AXIS, fontSize: 10 }} tickLine={false} axisLine={{ stroke: '#e2e8f0' }} />
        <YAxis tick={AXIS} tickLine={false} axisLine={false} allowDecimals={false} />
        <Tooltip content={<TooltipBox valueSuffix={suffix} />} cursor={{ fill: '#f1f5f9' }} />
        <Bar dataKey={yKey} name={name} fill={SINGLE_HUE} radius={[4, 4, 0, 0]} maxBarSize={32}>
          {data.map((_, i) => <Cell key={i} />)}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  )
}

/** Graded answers per assessment method (single measure -> single hue, labelled). */
export function MethodBars({ methods }) {
  const data = (methods || []).map((m) => ({ name: m.label, answers: m.answers, avg: m.avg_score }))
  return (
    <ResponsiveContainer width="100%" height={Math.max(150, data.length * 40)}>
      <BarChart data={data} layout="vertical" margin={{ left: 8, right: 60, top: 4, bottom: 4 }} barCategoryGap={8}>
        <CartesianGrid horizontal={false} stroke={GRID} />
        <XAxis type="number" tick={AXIS} tickLine={false} axisLine={false} allowDecimals={false} />
        <YAxis type="category" dataKey="name" width={190} tick={AXIS} tickLine={false} axisLine={false} />
        <Tooltip cursor={{ fill: '#f1f5f9' }} content={({ active, payload, label }) => active && payload?.length ? (
          <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 shadow-md text-xs">
            <p className="font-semibold text-slate-800">{label}</p>
            <p className="text-slate-600">Graded answers: <b className="text-slate-900">{payload[0].payload.answers}</b></p>
            <p className="text-slate-600">Average score: <b className="text-slate-900">{payload[0].payload.avg}%</b></p>
          </div>) : null} />
        <Bar dataKey="answers" name="Graded answers" fill={SINGLE_HUE} radius={[0, 4, 4, 0]} maxBarSize={18}>
          <LabelList dataKey="answers" position="right" style={{ fontSize: 11, fill: '#334155' }} />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  )
}

/** Initial (first measured) vs current measured mastery per topic. */
export function InitialCurrentBars({ topics }) {
  const data = (topics || []).filter((t) => t.avg_current !== null && t.avg_current !== undefined)
    .map((t) => ({ name: t.topic_name.slice(0, 20), initial: t.avg_initial, current: t.avg_current }))
  return (
    <ResponsiveContainer width="100%" height={240}>
      <BarChart data={data} margin={{ left: -10, right: 8, top: 8 }} barGap={2}>
        <CartesianGrid vertical={false} stroke={GRID} />
        <XAxis dataKey="name" tick={{ ...AXIS, fontSize: 10 }} tickLine={false} axisLine={{ stroke: '#e2e8f0' }} interval={0} />
        <YAxis domain={[0, 100]} tick={AXIS} tickLine={false} axisLine={false} />
        <Tooltip content={<TooltipBox />} cursor={{ fill: '#f1f5f9' }} />
        <Legend wrapperStyle={{ fontSize: 11 }} iconType="circle" iconSize={8} />
        <Bar dataKey="initial" name="Initial (first measured)" fill="#94a3b8" radius={[4, 4, 0, 0]} maxBarSize={22} />
        <Bar dataKey="current" name="Current (measured)" fill={SINGLE_HUE} radius={[4, 4, 0, 0]} maxBarSize={22} />
      </BarChart>
    </ResponsiveContainer>
  )
}
