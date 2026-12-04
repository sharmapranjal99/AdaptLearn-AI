import { Cpu } from 'lucide-react'
import { Alert, Badge, Card, CardBody, CardHeader, Loading, PageHeader, StatCard } from '../../components/ui'
import { useApi } from '../../hooks/useApi'
import { Admin } from '../../services/api'
import { fmtDate, pct } from '../../utils/format'

export default function AdminAIUsage() {
  const { data, loading, error } = useApi(() => Admin.aiUsage())
  if (loading) return <Loading />
  if (error) return <Alert>{error}</Alert>
  const s = data.stats
  return (
    <>
      <PageHeader title="AI Usage" subtitle="Every Groq call made by the agents is logged with latency, tokens and outcome." />
      <div className="grid gap-4 grid-cols-2 lg:grid-cols-4 mb-6">
        <StatCard label="Total calls" value={s.total_calls} icon={Cpu} tone="violet" />
        <StatCard label="Failures" value={s.failures} tone="rose" />
        <StatCard label="Success rate" value={pct(s.success_rate, 1)} tone="emerald" />
        <StatCard label="Tokens" value={s.total_tokens.toLocaleString()} />
      </div>
      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader title="By agent" icon={Cpu} accent="ai" />
          <CardBody className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="text-left text-xs text-slate-500"><th className="py-1">Agent</th><th>Calls</th><th>Failures</th><th>Avg latency</th><th>Tokens</th></tr></thead>
              <tbody>{s.by_agent.map((a) => (
                <tr key={a.agent} className="border-t border-slate-100"><td className="py-1.5">{a.agent}</td><td>{a.calls}</td><td>{a.failures}</td><td>{a.avg_latency_ms} ms</td><td>{a.tokens.toLocaleString()}</td></tr>
              ))}</tbody>
            </table>
            {s.by_agent.length === 0 && <p className="text-sm text-slate-500">No calls yet.</p>}
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Recent calls" />
          <CardBody className="max-h-[480px] overflow-y-auto space-y-1">
            {data.recent.map((r) => (
              <div key={r.id} className="flex items-start justify-between gap-2 border-b border-slate-50 py-1.5 text-xs">
                <div><p className="font-medium text-slate-700">{r.agent}</p><p className="text-slate-400">{fmtDate(r.created_at, true)} · {r.model}</p>{r.error && <p className="text-rose-600">{r.error}</p>}</div>
                <div className="text-right"><Badge tone={r.success ? 'emerald' : 'rose'}>{r.success ? 'ok' : 'failed'}</Badge><p className="text-slate-400 mt-0.5">{r.latency_ms} ms · {r.total_tokens ?? '—'} tok</p></div>
              </div>
            ))}
            {data.recent.length === 0 && <p className="text-sm text-slate-500">No calls yet.</p>}
          </CardBody>
        </Card>
      </div>
    </>
  )
}
