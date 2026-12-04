import { UserPlus } from 'lucide-react'
import { useState } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import { Alert, Button, Field, Input, cx } from '../../components/ui'
import { homeFor, useAuth } from '../../context/AuthContext'
import { errorMessage } from '../../services/api'
import AuthShell from './AuthShell'

export default function Register() {
  const { user, register } = useAuth()
  const navigate = useNavigate()
  const [form, setForm] = useState({ full_name: '', email: '', password: '', role: 'student', department: '' })
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  if (user) return <Navigate to={homeFor(user.role)} replace />

  const submit = async (e) => {
    e.preventDefault()
    setLoading(true)
    setError('')
    try {
      const body = { ...form, department: form.role === 'teacher' ? form.department || null : null }
      const u = await register(body)
      navigate(u.role === 'student' ? '/student/subjects' : homeFor(u.role))
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }

  return (
    <AuthShell title="Create your account" subtitle="Students and teachers can sign up. Admin accounts are created by the system administrator.">
      <form onSubmit={submit} className="space-y-4">
        <Alert>{error}</Alert>
        <div className="grid grid-cols-2 gap-2">
          {['student', 'teacher'].map((r) => (
            <button type="button" key={r} onClick={() => setForm({ ...form, role: r })}
              className={cx('rounded-lg border px-3 py-2 text-sm font-medium capitalize', form.role === r ? 'border-navy-700 bg-navy-50 text-navy-700' : 'border-slate-300 text-slate-600')}>
              I am a {r}
            </button>
          ))}
        </div>
        <Field label="Full name"><Input required minLength={2} value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></Field>
        <Field label="Email"><Input type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
        {form.role === 'teacher' && (
          <Field label="Department (optional)"><Input value={form.department} onChange={(e) => setForm({ ...form, department: e.target.value })} /></Field>
        )}
        <Field label="Password" hint="At least 8 characters with letters and numbers.">
          <Input type="password" required minLength={8} maxLength={72} autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
        </Field>
        <Button type="submit" className="w-full" loading={loading} icon={UserPlus}>Create account</Button>
      </form>
      <p className="mt-6 text-sm text-slate-500 text-center">Already registered? <Link to="/login" className="font-medium text-navy-700 hover:underline">Log in</Link></p>
    </AuthShell>
  )
}
