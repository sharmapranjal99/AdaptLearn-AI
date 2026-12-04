import { AlertTriangle, CheckCircle2, Info, Loader2, X } from 'lucide-react'

const cx = (...c) => c.filter(Boolean).join(' ')
export { cx }

export function Card({ className = '', children, ...rest }) {
  return <div className={cx('bg-white rounded-xl border border-slate-200 shadow-sm', className)} {...rest}>{children}</div>
}

export function CardHeader({ title, subtitle, icon: Icon, action, accent }) {
  return (
    <div className="flex items-start justify-between gap-3 px-5 pt-4 pb-3 border-b border-slate-100">
      <div className="flex items-start gap-2.5 min-w-0">
        {Icon && (
          <span className={cx('mt-0.5 rounded-lg p-1.5', accent === 'ai' ? 'bg-violet-50 text-violet-600' : 'bg-navy-50 text-navy-700')}>
            <Icon size={16} />
          </span>
        )}
        <div className="min-w-0">
          <h3 className="font-semibold text-slate-900 leading-tight">{title}</h3>
          {subtitle && <p className="text-xs text-slate-500 mt-0.5">{subtitle}</p>}
        </div>
      </div>
      {action}
    </div>
  )
}

export function CardBody({ className = '', children }) {
  return <div className={cx('p-5', className)}>{children}</div>
}

const TONES = {
  slate: 'bg-slate-100 text-slate-700', blue: 'bg-blue-50 text-blue-700', navy: 'bg-navy-50 text-navy-700',
  violet: 'bg-violet-50 text-violet-700', emerald: 'bg-emerald-50 text-emerald-700', amber: 'bg-amber-50 text-amber-700',
  rose: 'bg-rose-50 text-rose-700', sky: 'bg-sky-50 text-sky-700',
}

export function Badge({ tone = 'slate', children, className = '' }) {
  return <span className={cx('inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium', TONES[tone], className)}>{children}</span>
}

const BTN = {
  primary: 'bg-navy-700 text-white hover:bg-navy-800 disabled:bg-navy-700/50',
  ai: 'bg-gradient-to-r from-violet-600 to-indigo-600 text-white hover:from-violet-700 hover:to-indigo-700 disabled:opacity-60',
  secondary: 'bg-white text-slate-700 border border-slate-300 hover:bg-slate-50 disabled:opacity-60',
  danger: 'bg-rose-600 text-white hover:bg-rose-700 disabled:opacity-60',
  ghost: 'text-slate-600 hover:bg-slate-100 disabled:opacity-60',
  success: 'bg-emerald-600 text-white hover:bg-emerald-700 disabled:opacity-60',
}

export function Button({ variant = 'primary', size = 'md', loading, icon: Icon, children, className = '', ...rest }) {
  const sizes = { sm: 'px-2.5 py-1.5 text-xs', md: 'px-4 py-2 text-sm', lg: 'px-5 py-2.5 text-sm' }
  return (
    <button
      className={cx('inline-flex items-center justify-center gap-2 rounded-lg font-medium transition-colors disabled:cursor-not-allowed',
        BTN[variant], sizes[size], className)}
      disabled={loading || rest.disabled}
      {...rest}
    >
      {loading ? <Loader2 size={16} className="animate-spin" /> : Icon ? <Icon size={16} /> : null}
      {children}
    </button>
  )
}

export function Spinner({ size = 20, className = '' }) {
  return <Loader2 size={size} className={cx('animate-spin text-navy-600', className)} />
}

export function Loading({ label = 'Loading…' }) {
  return (
    <div className="flex items-center justify-center gap-3 py-16 text-slate-500">
      <Spinner /> <span className="text-sm">{label}</span>
    </div>
  )
}

export function AiWorking({ label }) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 py-14 text-center">
      <div className="relative">
        <div className="h-12 w-12 rounded-full bg-gradient-to-br from-violet-500 to-indigo-600 animate-pulse" />
        <Loader2 size={22} className="animate-spin text-white absolute inset-0 m-auto" />
      </div>
      <p className="text-sm font-medium text-slate-700">{label}</p>
      <p className="text-xs text-slate-500">AI agents are working — this can take 10–40 seconds.</p>
    </div>
  )
}

export function EmptyState({ icon: Icon = Info, title, message, action }) {
  return (
    <div className="flex flex-col items-center justify-center text-center py-12 px-6">
      <div className="rounded-full bg-slate-100 p-3 text-slate-400 mb-3"><Icon size={24} /></div>
      <p className="font-medium text-slate-800">{title}</p>
      {message && <p className="text-sm text-slate-500 mt-1 max-w-md">{message}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}

export function Alert({ tone = 'error', children, onClose, className = '' }) {
  const map = {
    error: ['bg-rose-50 border-rose-200 text-rose-800', AlertTriangle],
    warning: ['bg-amber-50 border-amber-200 text-amber-800', AlertTriangle],
    success: ['bg-emerald-50 border-emerald-200 text-emerald-800', CheckCircle2],
    info: ['bg-blue-50 border-blue-200 text-blue-800', Info],
    ai: ['bg-violet-50 border-violet-200 text-violet-800', Info],
  }
  const [cls, Icon] = map[tone]
  if (!children) return null
  return (
    <div className={cx('flex items-start gap-2.5 rounded-lg border px-3.5 py-2.5 text-sm', cls, className)}>
      <Icon size={16} className="mt-0.5 shrink-0" />
      <div className="flex-1">{children}</div>
      {onClose && <button onClick={onClose} className="opacity-60 hover:opacity-100"><X size={14} /></button>}
    </div>
  )
}

export function PageHeader({ title, subtitle, actions }) {
  return (
    <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-3 mb-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900 tracking-tight">{title}</h1>
        {subtitle && <p className="text-sm text-slate-500 mt-1">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  )
}

export function StatCard({ label, value, hint, icon: Icon, tone = 'navy' }) {
  const tones = {
    navy: 'bg-navy-50 text-navy-700', violet: 'bg-violet-50 text-violet-600', emerald: 'bg-emerald-50 text-emerald-600',
    amber: 'bg-amber-50 text-amber-600', rose: 'bg-rose-50 text-rose-600', sky: 'bg-sky-50 text-sky-600',
  }
  return (
    <Card className="p-4">
      <div className="flex items-center justify-between">
        <p className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</p>
        {Icon && <span className={cx('rounded-lg p-1.5', tones[tone])}><Icon size={16} /></span>}
      </div>
      <p className="mt-2 text-2xl font-bold text-slate-900">{value}</p>
      {hint && <p className="text-xs text-slate-500 mt-1">{hint}</p>}
    </Card>
  )
}

export function ProgressBar({ value, tone = 'navy', className = '', showLabel }) {
  const bars = { navy: 'bg-navy-600', emerald: 'bg-emerald-500', amber: 'bg-amber-500', rose: 'bg-rose-500', violet: 'bg-violet-500', slate: 'bg-slate-300' }
  const v = value === null || value === undefined ? 0 : Math.max(0, Math.min(100, value))
  return (
    <div className={cx('flex items-center gap-2', className)}>
      <div className="h-2 flex-1 rounded-full bg-slate-100 overflow-hidden">
        <div className={cx('h-full rounded-full transition-all', bars[tone])} style={{ width: `${v}%` }} />
      </div>
      {showLabel && <span className="text-xs font-medium text-slate-600 w-10 text-right">{value === null || value === undefined ? '—' : `${Math.round(v)}%`}</span>}
    </div>
  )
}

export function Field({ label, hint, children, className = '' }) {
  return (
    <label className={cx('block', className)}>
      {label && <span className="block text-sm font-medium text-slate-700 mb-1">{label}</span>}
      {children}
      {hint && <span className="block text-xs text-slate-500 mt-1">{hint}</span>}
    </label>
  )
}

const inputCls = 'w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-navy-600/30 focus:border-navy-600 disabled:bg-slate-50'
export const Input = (p) => <input {...p} className={cx(inputCls, p.className)} />
export const Textarea = (p) => <textarea {...p} className={cx(inputCls, 'min-h-[90px]', p.className)} />
export const Select = ({ children, ...p }) => <select {...p} className={cx(inputCls, p.className)}>{children}</select>

export function Tabs({ tabs, value, onChange }) {
  return (
    <div className="flex gap-1 border-b border-slate-200 mb-4 overflow-x-auto">
      {tabs.map((t) => (
        <button key={t.value} onClick={() => onChange(t.value)}
          className={cx('px-3.5 py-2 text-sm font-medium border-b-2 -mb-px whitespace-nowrap transition-colors',
            value === t.value ? 'border-navy-700 text-navy-700' : 'border-transparent text-slate-500 hover:text-slate-800')}>
          {t.label}
        </button>
      ))}
    </div>
  )
}

export function Modal({ open, onClose, title, children, wide }) {
  if (!open) return null
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" onClick={onClose}>
      <div className={cx('w-full rounded-xl bg-white shadow-xl max-h-[90vh] overflow-y-auto', wide ? 'max-w-3xl' : 'max-w-lg')}
        onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between border-b border-slate-100 px-5 py-3">
          <h3 className="font-semibold text-slate-900">{title}</h3>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-700"><X size={18} /></button>
        </div>
        <div className="p-5">{children}</div>
      </div>
    </div>
  )
}

export function MultiToggle({ options, value, onChange }) {
  const toggle = (v) => onChange(value.includes(v) ? value.filter((x) => x !== v) : [...value, v])
  return (
    <div className="flex flex-wrap gap-2">
      {options.map((o) => (
        <button type="button" key={o.value} onClick={() => toggle(o.value)}
          className={cx('rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors',
            value.includes(o.value) ? 'border-navy-700 bg-navy-50 text-navy-700' : 'border-slate-300 bg-white text-slate-600 hover:bg-slate-50')}>
          {o.label}
        </button>
      ))}
    </div>
  )
}
