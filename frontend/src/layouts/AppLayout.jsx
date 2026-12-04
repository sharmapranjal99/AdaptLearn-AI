import {
  Activity, BarChart3, Bell, BookOpen, BrainCircuit, ClipboardCheck, ClipboardList, FileText, GraduationCap, LayoutDashboard,
  Library, LogOut, Map, Menu, MessageCircle, MessageSquare, Rocket, Settings2, Sparkles, Target, Users, X,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { cx } from '../components/ui'
import { useAuth } from '../context/AuthContext'
import { Notifications } from '../services/api'
import { timeAgo } from '../utils/format'

const NAV = {
  student: [
    { to: '/student', label: 'Dashboard', icon: LayoutDashboard, end: true },
    { to: '/student/subjects', label: 'My Subjects', icon: Library },
    { to: '/student/start', label: 'Get Started', icon: Rocket },
    { to: '/student/conversation', label: 'AI Conversation Check', icon: MessageCircle, ai: true },
    { to: '/student/assessment', label: 'Diagnostic Assessment', icon: ClipboardCheck },
    { to: '/student/profile', label: 'Knowledge Profile', icon: Target },
    { to: '/student/roadmap', label: 'Learning Roadmap', icon: Map },
    { to: '/student/activities', label: 'Next Activity (RL)', icon: BrainCircuit, ai: true },
    { to: '/student/learn', label: 'AI Tutor', icon: Sparkles, ai: true },
    { to: '/student/assignments', label: 'Assignments', icon: ClipboardList },
    { to: '/student/progress', label: 'Progress', icon: BarChart3 },
    { to: '/student/feedback', label: 'Teacher Feedback', icon: MessageSquare },
  ],
  teacher: [
    { to: '/teacher', label: 'Dashboard', icon: LayoutDashboard, end: true },
    { to: '/teacher/subjects', label: 'Subjects', icon: BookOpen },
    { to: '/teacher/documents', label: 'Course Materials', icon: FileText },
    { to: '/teacher/students', label: 'Students', icon: Users },
    { to: '/teacher/assignments', label: 'Assignments', icon: ClipboardList },
    { to: '/teacher/rl', label: 'RL Insights', icon: BrainCircuit, ai: true },
    { to: '/teacher/feedback', label: 'Sent Feedback', icon: MessageSquare },
  ],
  admin: [
    { to: '/admin', label: 'Dashboard', icon: LayoutDashboard, end: true },
    { to: '/admin/users', label: 'Users & Roles', icon: Users },
    { to: '/admin/subjects', label: 'Subjects', icon: BookOpen },
    { to: '/admin/documents', label: 'Documents', icon: FileText },
    { to: '/admin/ai-usage', label: 'AI Usage', icon: Activity, ai: true },
    { to: '/admin/rl', label: 'RL Policy', icon: BrainCircuit, ai: true },
  ],
}

function NotificationBell() {
  const [open, setOpen] = useState(false)
  const [data, setData] = useState({ items: [], unread: 0 })
  const navigate = useNavigate()
  const ref = useRef(null)
  const load = () => Notifications.list().then(setData).catch(() => {})
  useEffect(() => { load(); const t = setInterval(load, 60000); return () => clearInterval(t) }, [])
  useEffect(() => {
    const h = (e) => ref.current && !ref.current.contains(e.target) && setOpen(false)
    document.addEventListener('mousedown', h)
    return () => document.removeEventListener('mousedown', h)
  }, [])
  const click = async (n) => {
    if (!n.read) await Notifications.read(n.id).catch(() => {})
    setOpen(false)
    load()
    if (n.link) navigate(n.link)
  }
  return (
    <div className="relative" ref={ref}>
      <button onClick={() => { setOpen(!open); if (!open) load() }} className="relative rounded-lg p-2 text-slate-500 hover:bg-slate-100" aria-label="Notifications">
        <Bell size={19} />
        {data.unread > 0 && <span className="absolute -top-0.5 -right-0.5 min-w-[18px] rounded-full bg-rose-500 px-1 text-center text-[10px] font-bold text-white">{data.unread}</span>}
      </button>
      {open && (
        <div className="absolute right-0 mt-2 w-80 max-w-[calc(100vw-2rem)] rounded-xl border border-slate-200 bg-white shadow-xl z-40">
          <div className="flex items-center justify-between border-b border-slate-100 px-4 py-2.5">
            <p className="text-sm font-semibold">Notifications</p>
            {data.unread > 0 && <button className="text-xs text-navy-600 hover:underline" onClick={() => Notifications.readAll().then(load)}>Mark all read</button>}
          </div>
          <div className="max-h-96 overflow-y-auto">
            {data.items.length === 0 && <p className="px-4 py-6 text-center text-sm text-slate-500">No notifications yet</p>}
            {data.items.map((n) => (
              <button key={n.id} onClick={() => click(n)} className={cx('block w-full text-left px-4 py-2.5 border-b border-slate-50 hover:bg-slate-50', !n.read && 'bg-blue-50/50')}>
                <p className="text-sm font-medium text-slate-800">{n.title}</p>
                <p className="text-xs text-slate-500 line-clamp-2">{n.message}</p>
                <p className="text-[11px] text-slate-400 mt-0.5">{timeAgo(n.created_at)}</p>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

export default function AppLayout() {
  const { user, logout } = useAuth()
  const [mobileOpen, setMobileOpen] = useState(false)
  const location = useLocation()
  useEffect(() => setMobileOpen(false), [location.pathname])
  const nav = NAV[user.role] || []

  const sidebar = (
    <div className="flex h-full flex-col bg-navy-900 text-slate-300">
      <div className="flex items-center gap-2.5 px-5 py-5">
        <div className="rounded-lg bg-gradient-to-br from-violet-500 to-blue-600 p-1.5"><GraduationCap size={20} className="text-white" /></div>
        <div>
          <p className="font-bold text-white leading-tight">AdaptLearn AI</p>
          <p className="text-[11px] text-slate-400">Adaptive curriculum platform</p>
        </div>
      </div>
      <nav className="flex-1 overflow-y-auto px-3 space-y-0.5">
        {nav.map((n) => (
          <NavLink key={n.to} to={n.to} end={n.end}
            className={({ isActive }) => cx('flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors',
              isActive ? 'bg-white/10 text-white font-medium' : 'hover:bg-white/5 hover:text-white')}>
            <n.icon size={17} className={n.ai ? 'text-violet-300' : ''} />
            <span className="flex-1">{n.label}</span>
            {n.ai && <span className="rounded bg-violet-500/20 px-1.5 text-[10px] font-semibold text-violet-200">AI</span>}
          </NavLink>
        ))}
      </nav>
      <div className="border-t border-white/10 p-3">
        <div className="flex items-center gap-3 px-2 py-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-full bg-blue-600 text-sm font-semibold text-white">
            {user.full_name?.[0]?.toUpperCase()}
          </div>
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium text-white">{user.full_name}</p>
            <p className="text-[11px] capitalize text-slate-400">{user.role}</p>
          </div>
          <button onClick={logout} title="Log out" className="rounded-lg p-1.5 text-slate-400 hover:bg-white/10 hover:text-white"><LogOut size={16} /></button>
        </div>
      </div>
    </div>
  )

  return (
    <div className="flex h-full">
      <aside className="hidden lg:block w-64 shrink-0">{sidebar}</aside>
      {mobileOpen && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-slate-900/50" onClick={() => setMobileOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-64">{sidebar}</aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between gap-3 border-b border-slate-200 bg-white px-4 py-2.5 lg:px-8">
          <button className="lg:hidden rounded-lg p-2 text-slate-600 hover:bg-slate-100" onClick={() => setMobileOpen(!mobileOpen)}>
            {mobileOpen ? <X size={20} /> : <Menu size={20} />}
          </button>
          <div className="hidden lg:flex items-center gap-2 text-xs text-slate-500"><Settings2 size={14} /> Signed in as <b className="text-slate-700">{user.email}</b></div>
          <NotificationBell />
        </header>
        <main className="flex-1 overflow-y-auto">
          <div className="mx-auto max-w-7xl px-4 py-6 lg:px-8 lg:py-8"><Outlet /></div>
        </main>
      </div>
    </div>
  )
}
