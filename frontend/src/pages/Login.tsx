import { useState, type FormEvent } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'

import { useAuth } from '@/auth/AuthProvider'
import { Field } from '@/components/ui'

export default function Login() {
  const { user, login } = useAuth()
  const navigate = useNavigate()
  const from = (useLocation().state as { from?: string } | null)?.from ?? '/'
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  if (user) return <Navigate to={from} replace />

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await login(username, password)
      navigate(from, { replace: true })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Login failed.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid min-h-full place-items-center px-4">
      <form onSubmit={submit} className="cs-card cs-card-body w-full max-w-sm space-y-4">
        <div>
          <span className="mb-4 grid h-10 w-10 place-items-center rounded-cs bg-cs-accent text-lg font-bold text-cs-on-accent" aria-hidden>P</span>
          <h1 className="cs-h1">Sign in</h1>
          <p className="cs-muted mt-1">PG Rent admin</p>
        </div>
        {error && <div className="cs-callout cs-tone-danger" role="alert">{error}</div>}
        <Field label="Username" htmlFor="u">
          <input id="u" className="cs-input" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required autoFocus />
        </Field>
        <Field label="Password" htmlFor="p">
          <input id="p" type="password" className="cs-input" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        </Field>
        <button className="cs-btn cs-btn-primary w-full" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
      </form>
    </div>
  )
}
