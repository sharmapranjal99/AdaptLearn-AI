import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { Auth, tokenStore } from '../services/api'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(true)

  const refresh = useCallback(async () => {
    if (!tokenStore.get()) { setUser(null); setLoading(false); return }
    try { setUser(await Auth.me()) } catch { tokenStore.clear(); setUser(null) } finally { setLoading(false) }
  }, [])

  useEffect(() => { refresh() }, [refresh])

  const login = async (email, password) => {
    const res = await Auth.login({ email, password })
    tokenStore.set(res.access_token)
    setUser(res.user)
    return res.user
  }
  const register = async (body) => {
    const res = await Auth.register(body)
    tokenStore.set(res.access_token)
    setUser(res.user)
    return res.user
  }
  const logout = () => { tokenStore.clear(); setUser(null) }

  return <AuthContext.Provider value={{ user, loading, login, register, logout, refresh }}>{children}</AuthContext.Provider>
}

export const useAuth = () => useContext(AuthContext)

export const homeFor = (role) => ({ student: '/student', teacher: '/teacher', admin: '/admin' }[role] || '/login')
