import { useQuery, useQueryClient } from '@tanstack/react-query'
import { createContext, useContext, useEffect, type ReactNode } from 'react'

import { api, ApiError, ensureCsrf } from '@/lib/api'
import type { User } from '@/lib/types'

interface AuthState {
  user: User | null
  loading: boolean
  login: (username: string, password: string) => Promise<void>
  logout: () => Promise<void>
}

const AuthCtx = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient()
  const me = useQuery({
    queryKey: ['me'],
    queryFn: async () => {
      await ensureCsrf()
      try {
        return await api<User>('/auth/me/')
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null
        throw e
      }
    },
    staleTime: 5 * 60_000,
    retry: false,
  })

  // Any 401/403 from the API (e.g. session expired) re-checks who is logged in.
  useEffect(() => {
    const recheck = () => qc.invalidateQueries({ queryKey: ['me'] })
    window.addEventListener('auth:check', recheck)
    return () => window.removeEventListener('auth:check', recheck)
  }, [qc])

  const value: AuthState = {
    user: me.data ?? null,
    loading: me.isLoading,
    login: async (username, password) => {
      await ensureCsrf()
      const user = await api<User>('/auth/login/', { method: 'POST', body: { username, password } })
      await ensureCsrf() // Django rotates the CSRF token on login
      qc.setQueryData(['me'], user)
    },
    logout: async () => {
      await api('/auth/logout/', { method: 'POST' })
      qc.clear()
      qc.setQueryData(['me'], null)
    },
  }
  return <AuthCtx.Provider value={value}>{children}</AuthCtx.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthCtx)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}
