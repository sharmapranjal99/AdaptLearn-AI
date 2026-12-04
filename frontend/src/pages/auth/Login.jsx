import { LogIn } from 'lucide-react'
import { useState } from 'react'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { Alert, Button, Field, Input } from '../../components/ui'
import { homeFor, useAuth } from '../../context/AuthContext'
import { errorMessage } from '../../services/api'
import AuthShell from './AuthShell'

export default function Login() {
  const { user, login } = useAuth()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const [form, setForm] = useState({ email: '', password: '' })
  const [error, setError] = useState(params.get('expired') ? 'Your session expired. Please log in again.' : '')
  const [loading, setLoading] = useState(false)
  if (user) return <Navigate to={homeFor(user.role)} replace />

  const submit = async (e) => {
    e.preventDefault()
    setLoading(true)
    setError('')
    try {
      const u = await login(form.email, form.password)
      navigate(homeFor(u.role))
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }

  return (
    <AuthShell title="Welcome back" subtitle="Log in to continue your learning journey.">
      <form onSubmit={submit} className="space-y-4">
        <Alert tone={params.get('expired') && !loading ? 'warning' : 'error'}>{error}</Alert>
        <Field label="Email"><Input type="email" required autoComplete="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
        <Field label="Password"><Input type="password" required autoComplete="current-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></Field>
        <Button type="submit" className="w-full" loading={loading} icon={LogIn}>Log in</Button>
      </form>
      <p className="mt-6 text-sm text-slate-500 text-center">New here? <Link to="/register" className="font-medium text-navy-700 hover:underline">Create an account</Link></p>
    </AuthShell>
  )
}
