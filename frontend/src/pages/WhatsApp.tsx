import { useMutation, useQuery } from '@tanstack/react-query'
import { PlugZap, Power, RefreshCw, Unlink } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'

import { ConnectionBadge } from '@/components/StatusBadges'
import { useNotify } from '@/components/toast'
import { Badge, Card, ConfirmDialog, ErrorNote, Field, PageHeader, Skeleton } from '@/components/ui'
import { api } from '@/lib/api'
import { dateTime, phone } from '@/lib/format'
import type { WhatsAppStatus } from '@/lib/types'

type Command = 'connect' | 'disconnect' | 'reconnect' | 'logout'

const PROVIDER_LABEL: Record<string, string> = { waha: 'WAHA (Docker)', neonize: 'Neonize', meta: 'Meta Cloud API' }
type AutomationAction = 'enable' | 'disable' | 'pause' | 'resume'

export default function WhatsApp() {
  const notify = useNotify()
  const q = useQuery({ queryKey: ['wa-status'], queryFn: () => api<WhatsAppStatus>('/whatsapp/status/'), refetchInterval: 3000 })
  const [confirmLogout, setConfirmLogout] = useState(false)
  const [test, setTest] = useState({ phone: '', text: 'Test message from PG Rent Automation.' })

  const command = useMutation({
    mutationFn: (c: Command) => api('/whatsapp/control/', { method: 'POST', body: { command: c } }),
    onSuccess: (_, c) => { setConfirmLogout(false); notify.ok(`${c[0].toUpperCase() + c.slice(1)} sent to the WhatsApp worker.`) },
    onError: notify.fail,
  })
  const automation = useMutation({
    mutationFn: (a: AutomationAction) => api('/whatsapp/automation/', { method: 'POST', body: { action: a } }),
    onSuccess: (_, a) => notify.ok(`Automation ${{ enable: 'enabled', disable: 'turned off', pause: 'paused', resume: 'resumed' }[a]}.`),
    onError: notify.fail,
  })
  const sendTest = useMutation({
    mutationFn: () => api<{ id: number }>('/whatsapp/test-message/', { method: 'POST', body: test }),
    onSuccess: (r) => notify.ok(`Test message #${r.id} queued. Track it in Messages.`),
    onError: notify.fail,
  })

  if (q.isLoading) return <Skeleton rows={8} />
  if (q.error) return <ErrorNote error={q.error} />
  const s = q.data!
  const connected = s.status === 'CONNECTED'
  const busy = command.isPending

  return (
    <>
      <PageHeader title="WhatsApp" description="Connection, automation and test messages." />

      {s.provider !== 'meta' && (
        <p className="cs-callout mb-6">
          <strong>Unofficial integration.</strong> {PROVIDER_LABEL[s.provider] ?? s.provider} links to WhatsApp the way WhatsApp Web does. WhatsApp can restrict or ban numbers
          that use unofficial clients for automated messages. Use a dedicated number, message only tenants who agreed to it, and keep
          volumes low. Move to the official Meta Cloud API for production.
        </p>
      )}
      {!s.worker_online && s.provider !== 'meta' && (
        <p className="cs-callout cs-tone-danger mb-6">
          The WhatsApp worker isn't running. Start it with <code>python manage.py run_whatsapp_worker</code>. Queued messages wait until it runs.
        </p>
      )}
      {s.worker_online && s.provider === 'waha' && s.last_error.startsWith('WAHA not reachable') && (
        <p className="cs-callout cs-tone-danger mb-6">
          The WAHA container isn't running. Start it with <code>docker compose up -d waha</code>. Queued messages wait until it's back.
        </p>
      )}

      <div className="mb-6 grid gap-6 lg:grid-cols-2">
        <Card title="Connection" actions={<ConnectionBadge status={s.status} label={s.status_label} />}>
          <dl className="grid grid-cols-[150px_1fr] gap-y-2">
            <dt className="cs-muted">Provider</dt><dd>{PROVIDER_LABEL[s.provider] ?? s.provider}</dd>
            <dt className="cs-muted">Linked number</dt><dd className="cs-num">{s.phone_number ? phone(s.phone_number) : '-'}{s.push_name && <span className="cs-caption"> · {s.push_name}</span>}</dd>
            <dt className="cs-muted">Last connected</dt><dd>{dateTime(s.last_connected_at)}</dd>
            <dt className="cs-muted">Last disconnected</dt><dd>{dateTime(s.last_disconnected_at)}</dd>
            <dt className="cs-muted">Last incoming</dt><dd>{dateTime(s.last_incoming_at)}</dd>
            <dt className="cs-muted">Last outgoing</dt><dd>{dateTime(s.last_outgoing_at)}</dd>
          </dl>
          {s.last_error && <p className="cs-error mt-3">{s.last_error}</p>}
          <div className="mt-5 flex flex-wrap gap-2 border-t border-cs-border pt-4">
            {!connected && <button className="cs-btn cs-btn-primary" disabled={busy || !s.worker_online} onClick={() => command.mutate('connect')}><PlugZap size={16} /> Connect</button>}
            <button className="cs-btn" disabled={busy || !s.worker_online} onClick={() => command.mutate('reconnect')}><RefreshCw size={16} /> Reconnect</button>
            {connected && <button className="cs-btn" disabled={busy} onClick={() => command.mutate('disconnect')}><Power size={16} /> Disconnect</button>}
            {s.has_session && <button className="cs-btn cs-btn-danger" disabled={busy} onClick={() => setConfirmLogout(true)}><Unlink size={16} /> Unlink device</button>}
          </div>
        </Card>

        <Card title="Link a phone">
          <div className="flex flex-col gap-5 sm:flex-row sm:items-start">
            <div className="cs-qr shrink-0">
              {connected ? <Badge tone="success" dot>Linked</Badge>
                : s.qr_available ? <img src={`/api/whatsapp/qr.svg?t=${q.dataUpdatedAt}`} alt="WhatsApp pairing QR code" width={240} height={240} />
                : <span className="cs-caption px-6 text-center">{s.status === 'AWAITING_QR' || s.status === 'CONNECTING' ? 'Waiting for a QR code…' : 'Press Connect to show a QR code.'}</span>}
            </div>
            <ol className="cs-muted list-decimal space-y-2 pl-4">
              <li>Press <strong>Connect</strong>. A QR code appears here in a few seconds.</li>
              <li>On the PG's phone open WhatsApp → <strong>Settings → Linked devices → Link a device</strong>.</li>
              <li>Scan the code. The session is saved, so restarts reconnect without scanning.</li>
              <li>Open WhatsApp on that phone at least every 14 days, or linked devices get logged out.</li>
            </ol>
          </div>
        </Card>
      </div>

      <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-5">
        {[['Sent', s.sent], ['Received', s.received], ['Queued', s.pending], ['Failed', s.failed], ['Needs review', s.uncertain]].map(([label, v]) => (
          <div key={label} className="cs-card cs-card-body"><p className="cs-caption">{label}</p><p className="cs-kpi mt-1">{v}</p></div>
        ))}
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Automation" actions={!s.automation_enabled ? <Badge>Off</Badge> : s.automation_paused ? <Badge tone="warning">Paused</Badge> : <Badge tone="success">On</Badge>}>
          <p className="cs-muted">
            <strong>Off:</strong> no reminders are created. <strong>Paused:</strong> queued reminders wait and are checked again when
            you resume. Old ones are skipped, never sent as a backlog.
          </p>
          <div className="mt-4 flex flex-wrap gap-2">
            {!s.automation_enabled ? (
              <button className="cs-btn cs-btn-primary" disabled={automation.isPending} onClick={() => automation.mutate('enable')}>Enable automation</button>
            ) : (<>
              {s.automation_paused
                ? <button className="cs-btn cs-btn-primary" disabled={automation.isPending} onClick={() => automation.mutate('resume')}>Resume</button>
                : <button className="cs-btn" disabled={automation.isPending} onClick={() => automation.mutate('pause')}>Pause</button>}
              <button className="cs-btn cs-btn-danger" disabled={automation.isPending} onClick={() => automation.mutate('disable')}>Turn off</button>
            </>)}
          </div>
          <p className="cs-caption mt-4">Schedule and message text: <Link to="/settings">Settings</Link></p>
        </Card>

        <Card title="Send a test message">
          <form className="space-y-4" onSubmit={(e: FormEvent) => { e.preventDefault(); sendTest.mutate() }}>
            <Field label="Phone number" htmlFor="tp" help="10 digits for India, or with country code.">
              <input id="tp" type="tel" className="cs-input" required value={test.phone} onChange={(e) => setTest({ ...test, phone: e.target.value })} />
            </Field>
            <Field label="Message" htmlFor="tt"><textarea id="tt" className="cs-input" value={test.text} onChange={(e) => setTest({ ...test, text: e.target.value })} /></Field>
            <button className="cs-btn" disabled={sendTest.isPending}>Send test</button>
          </form>
        </Card>
      </div>

      <ConfirmDialog open={confirmLogout} onClose={() => setConfirmLogout(false)} danger busy={busy}
        title="Unlink this device?" confirmLabel="Unlink" onConfirm={() => command.mutate('logout')}
        message="WhatsApp is logged out on this server and the saved session is deleted. You'll need to scan a new QR code to reconnect." />
    </>
  )
}
