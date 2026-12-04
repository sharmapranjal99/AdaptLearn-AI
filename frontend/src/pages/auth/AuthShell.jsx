import { BrainCircuit, GraduationCap, Network, Sparkles } from 'lucide-react'

export default function AuthShell({ title, subtitle, children }) {
  return (
    <div className="min-h-full grid lg:grid-cols-2">
      <div className="hidden lg:flex flex-col justify-between bg-gradient-to-br from-navy-900 via-navy-800 to-indigo-900 p-12 text-white">
        <div className="flex items-center gap-2.5">
          <div className="rounded-lg bg-gradient-to-br from-violet-500 to-blue-600 p-2"><GraduationCap size={22} /></div>
          <span className="text-lg font-bold">AdaptLearn AI</span>
        </div>
        <div>
          <h2 className="text-3xl font-bold leading-tight">Learning that adapts<br />to every student.</h2>
          <p className="mt-3 text-slate-300 max-w-md">
            Coordinated AI agents profile what each student actually knows, plan a personalised roadmap, and use
            reinforcement learning to discover which activities produce real learning gains.
          </p>
          <div className="mt-8 space-y-4">
            {[
              [Network, 'Six cooperating agents', 'Profiling, curriculum, explanation, assignment, evaluation & adaptation'],
              [Sparkles, 'Grounded in your course material', 'Hybrid RAG with source citations from uploaded notes'],
              [BrainCircuit, 'Reinforcement learning', 'A contextual bandit that improves recommendations from real outcomes'],
            ].map(([Icon, t, d]) => (
              <div key={t} className="flex gap-3">
                <div className="rounded-lg bg-white/10 p-2 h-fit"><Icon size={18} className="text-violet-300" /></div>
                <div><p className="font-semibold">{t}</p><p className="text-sm text-slate-400">{d}</p></div>
              </div>
            ))}
          </div>
        </div>
        <p className="text-xs text-slate-500">Agentic AI · RAG · Contextual Bandits · Groq</p>
      </div>
      <div className="flex items-center justify-center p-6 sm:p-12 bg-white">
        <div className="w-full max-w-sm">
          <div className="lg:hidden flex items-center gap-2 mb-8">
            <div className="rounded-lg bg-navy-700 p-1.5"><GraduationCap size={20} className="text-white" /></div>
            <span className="font-bold text-navy-900">AdaptLearn AI</span>
          </div>
          <h1 className="text-2xl font-bold text-slate-900">{title}</h1>
          <p className="text-sm text-slate-500 mt-1 mb-6">{subtitle}</p>
          {children}
        </div>
      </div>
    </div>
  )
}
