import { BellRing, CheckCircle2, Eye, EyeOff, MessageSquareReply } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'

import { useAuth } from '@/auth/AuthProvider'
import { Field } from '@/components/ui'
import { BRAND } from '@/lib/brand'

const YEAR = new Date().getFullYear()

const POINTS = [
  { icon: <BellRing size={18} />, title: 'Reminders go out by themselves', text: 'Tenants get a WhatsApp message before and on the rent date.' },
  { icon: <MessageSquareReply size={18} />, title: 'Tenants reply with one tap', text: '"1" if they paid, "2" if they need more time.' },
  { icon: <CheckCircle2 size={18} />, title: 'You check and confirm', text: 'Mark it paid once the money reaches you. That is all.' },
]

export default function Login() {
  const { user, login } = useAuth()
  const navigate = useNavigate()
  const from = (useLocation().state as { from?: string } | null)?.from ?? '/'
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [show, setShow] = useState(false)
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
    <div className="grid min-h-full lg:grid-cols-[1fr_1fr]">
      {/* Brand side */}
      <section className="cs-auth-panel flex flex-col justify-between gap-10 px-6 py-8 sm:px-12 lg:py-12">
        <div className="flex items-center gap-3">
          <span className="cs-brand-mark" aria-hidden>{BRAND.short}</span>
          <span className="font-semibold">{BRAND.name}</span>
        </div>
        <div className="max-w-md">
          <h1 className="cs-auth-title">{BRAND.name}</h1>
          <p className="cs-muted mt-3">{BRAND.tagline}. Know who has paid, who hasn't, and let WhatsApp do the reminding.</p>
          <ul className="mt-8 hidden space-y-5 sm:block">
            {POINTS.map((p) => (
              <li key={p.title} className="flex gap-3">
                <span className="cs-brand-mark" aria-hidden>{p.icon}</span>
                <span>
                  <span className="block font-semibold">{p.title}</span>
                  <span className="cs-caption block">{p.text}</span>
                </span>
              </li>
            ))}
          </ul>
        </div>
        <p className="cs-caption hidden lg:block">© {YEAR} {BRAND.name}</p>
      </section>

      {/* Sign-in side */}
      <section className="flex items-center justify-center px-6 py-10 sm:px-12">
        <form onSubmit={submit} className="w-full max-w-sm space-y-5">
          <div>
            <h2 className="cs-h1">Welcome back</h2>
            <p className="cs-muted mt-1">Sign in to manage rent and tenants.</p>
          </div>
          {error && <div className="cs-callout cs-tone-danger" role="alert">{error}</div>}
          <Field label="Username" htmlFor="u">
            <input id="u" className="cs-input" autoComplete="username" placeholder="e.g. admin"
              value={username} onChange={(e) => setUsername(e.target.value)} required autoFocus />
          </Field>
          <Field label="Password" htmlFor="p">
            <div className="relative">
              <input id="p" type={show ? 'text' : 'password'} className="cs-input pr-12" autoComplete="current-password"
                value={password} onChange={(e) => setPassword(e.target.value)} required />
              <button type="button" className="cs-muted absolute top-0 right-0 grid h-full w-11 place-items-center"
                onClick={() => setShow((v) => !v)} aria-label={show ? 'Hide password' : 'Show password'} title={show ? 'Hide password' : 'Show password'}>
                {show ? <EyeOff size={18} /> : <Eye size={18} />}
              </button>
            </div>
          </Field>
          <button className="cs-btn cs-btn-primary w-full" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
          <p className="cs-caption text-center">Forgot the password? Ask the PG owner to reset it.</p>
        </form>
      </section>
    </div>
  )
}
