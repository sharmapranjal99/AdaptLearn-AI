import { Search } from 'lucide-react'
import { useState } from 'react'
import { Alert, Badge, Button, Card, Input, Loading, PageHeader, Select } from '../../components/ui'
import { useAuth } from '../../context/AuthContext'
import { useApi } from '../../hooks/useApi'
import { Admin, errorMessage } from '../../services/api'
import { fmtDate } from '../../utils/format'

export default function AdminUsers() {
  const { user: me } = useAuth()
  const [role, setRole] = useState('')
  const [q, setQ] = useState('')
  const [search, setSearch] = useState('')
  const { data, loading, error, reload } = useApi(() => Admin.users({ ...(role ? { role } : {}), ...(search ? { q: search } : {}) }), [role, search])
  const [busy, setBusy] = useState(null)
  const [err, setErr] = useState('')
  const update = async (u, body) => {
    setBusy(u.id)
    setErr('')
    try { await Admin.updateUser(u.id, body); await reload() } catch (e) { setErr(errorMessage(e)) } finally { setBusy(null) }
  }
  return (
    <>
      <PageHeader title="Users & Roles" subtitle="Manage accounts, roles and access."
        actions={<>
          <form onSubmit={(e) => { e.preventDefault(); setSearch(q) }} className="relative"><Search size={15} className="absolute left-3 top-2.5 text-slate-400" />
            <Input className="pl-8 w-56" placeholder="Search name or email" value={q} onChange={(e) => setQ(e.target.value)} /></form>
          <Select value={role} onChange={(e) => setRole(e.target.value)} className="w-40">
            <option value="">All roles</option><option value="student">Students</option><option value="teacher">Teachers</option><option value="admin">Admins</option>
          </Select>
        </>} />
      <Alert className="mb-4">{error || err}</Alert>
      {loading ? <Loading /> : (
        <Card className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs text-slate-500"><tr><th className="px-4 py-2.5">User</th><th>Role</th><th>Status</th><th>Joined</th><th>Last login</th><th>Actions</th></tr></thead>
            <tbody>{data.map((u) => (
              <tr key={u.id} className="border-t border-slate-100">
                <td className="px-4 py-2.5"><p className="font-medium">{u.full_name}</p><p className="text-xs text-slate-400">{u.email}</p></td>
                <td>
                  <Select className="w-32 text-xs" value={u.role} disabled={busy === u.id || u.id === me.id} onChange={(e) => update(u, { role: e.target.value })}>
                    <option value="student">student</option><option value="teacher">teacher</option><option value="admin">admin</option>
                  </Select>
                </td>
                <td><Badge tone={u.is_active ? 'emerald' : 'rose'}>{u.is_active ? 'active' : 'deactivated'}</Badge></td>
                <td className="text-xs">{fmtDate(u.created_at)}</td>
                <td className="text-xs">{fmtDate(u.last_login_at, true)}</td>
                <td>{u.id !== me.id && (
                  <Button size="sm" variant={u.is_active ? 'secondary' : 'success'} loading={busy === u.id} onClick={() => update(u, { is_active: !u.is_active })}>
                    {u.is_active ? 'Deactivate' : 'Activate'}
                  </Button>)}</td>
              </tr>))}</tbody>
          </table>
        </Card>
      )}
    </>
  )
}
