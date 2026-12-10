import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowLeft, BellOff, BellRing, Pencil } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'

import { PaidLine, RentActions } from '@/components/RentActions'
import { OutboundBadge, RentBadge } from '@/components/StatusBadges'
import { TenantForm } from '@/components/TenantForm'
import { useNotify } from '@/components/toast'
import { Badge, Card, Empty, ErrorNote, Field, Modal, Skeleton, Tabs } from '@/components/ui'
import { api } from '@/lib/api'
import { date, dateTime, daysFrom, initials, INTENT_LABEL, money, monthLabel, phone, RENT_STATUS, SOURCE_LABEL } from '@/lib/format'
import type { ActivityItem, ConversationItem, Paginated, RentRecord, Tenant, TenantSummary } from '@/lib/types'

type Tab = 'overview' | 'rent' | 'whatsapp' | 'activity'

export default function TenantDetail() {
  const { id } = useParams()
  const [sp, setSp] = useSearchParams()
  const tab = (sp.get('tab') as Tab) || 'overview'
  const [editing, setEditing] = useState(false)

  const t = useQuery({ queryKey: ['tenant', id], queryFn: () => api<Tenant>(`/tenants/${id}/`) })
  const summary = useQuery({ queryKey: ['tenant', id, 'summary'], queryFn: () => api<TenantSummary>(`/tenants/${id}/summary/`) })
  const records = useQuery({
    queryKey: ['rent', 'tenant', id],
    queryFn: () => api<Paginated<RentRecord>>('/rent/', { params: { tenant: id, status: 'ALL', page_size: 500 } }),
  })

  if (t.isLoading) return <Skeleton rows={10} />
  if (t.error) return <ErrorNote error={t.error} />
  const tenant = t.data!
  const recs = records.data?.results ?? []
  const current = recs.find((r) => r.id === tenant.current_record)
  const s = summary.data

  return (
    <>
      <Link to="/tenants" className="cs-muted mb-3 inline-flex items-center gap-1"><ArrowLeft size={15} /> Tenants</Link>

      <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-center gap-4">
          <span className="cs-avatar cs-avatar-lg" aria-hidden>{initials(tenant.name)}</span>
          <div>
            <h1 className="cs-h1 flex flex-wrap items-center gap-2">
              {tenant.name}
              {tenant.is_active ? <Badge tone="success">Staying</Badge> : <Badge>Moved out</Badge>}
              {tenant.messages_stopped && <Badge tone="danger">Messages stopped</Badge>}
            </h1>
            <p className="cs-muted mt-1">{tenant.room_label} · <span className="cs-num">{phone(tenant.phone)}</span> · joined {date(tenant.joined_on)}</p>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <StopMessagesButton tenant={tenant} />
          <button className="cs-btn" onClick={() => setEditing(true)}><Pencil size={16} /> Edit tenant</button>
        </div>
      </div>

      <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4">
        <div className="cs-card cs-stat">
          <p className="cs-caption">This month</p>
          <div className="mt-1 flex items-center gap-2">{tenant.current_status ? <RentBadge status={tenant.current_status} /> : <span className="cs-muted">-</span>}</div>
          <p className="cs-caption mt-1">{current ? `${money(current.amount)} · due ${date(current.due_date)}` : ''}</p>
        </div>
        <div className="cs-card cs-stat">
          <p className="cs-caption">Outstanding</p>
          <p className={`cs-kpi mt-1 ${s && Number(s.outstanding) > 0 ? 'text-cs-danger' : ''}`}>{s ? money(s.outstanding) : '-'}</p>
          <p className="cs-caption">{s?.open_months ? `${s.open_months} month${s.open_months > 1 ? 's' : ''} unpaid` : 'Nothing due'}</p>
        </div>
        <div className="cs-card cs-stat">
          <p className="cs-caption">Total paid</p>
          <p className="cs-kpi mt-1">{s ? money(s.total_paid) : '-'}</p>
          <p className="cs-caption">{s ? `${s.months_paid} month${s.months_paid === 1 ? '' : 's'}` : ''}</p>
        </div>
        <div className="cs-card cs-stat">
          <p className="cs-caption">Pays on time</p>
          <p className="cs-kpi mt-1">{s?.on_time_rate == null ? '-' : `${s.on_time_rate}%`}</p>
          <p className="cs-caption">{s?.last_payment ? `Last paid ${date(s.last_payment.paid_on)}` : 'No payments yet'}</p>
        </div>
      </div>

      <div className="mb-6">
        <Tabs value={tab} onChange={(v) => setSp(v === 'overview' ? {} : { tab: v }, { replace: true })}
          items={[{ value: 'overview', label: 'Overview' }, { value: 'rent', label: `Rent history${recs.length ? ` (${recs.length})` : ''}` },
            { value: 'whatsapp', label: 'WhatsApp' }, { value: 'activity', label: 'Activity' }]} />
      </div>

      {tab === 'overview' && <OverviewTab tenant={tenant} current={current} records={recs} />}
      {tab === 'rent' && <RentTab records={recs} loading={records.isLoading} />}
      {tab === 'whatsapp' && <WhatsAppTab tenant={tenant} />}
      {tab === 'activity' && <ActivityTab tenantId={tenant.id} />}

      {editing && <TenantForm tenant={tenant} onClose={() => setEditing(false)} />}
    </>
  )
}

/* ------------------------------------------------------------------ overview */
function OverviewTab({ tenant, current, records }: { tenant: Tenant; current?: RentRecord; records: RentRecord[] }) {
  const older = records.filter((r) => r.id !== current?.id && r.status !== 'PAID')
  return (
    <div className="grid gap-6 lg:grid-cols-[1.4fr_1fr]">
      <div className="space-y-6">
        <Card title={current ? `Rent for ${monthLabel(current.period)}` : 'This month'}
          actions={current && <Link className="cs-caption" to={`/rent/${current.id}`}>Open record</Link>}>
          {!current ? (
            <p className="cs-muted">No rent record for this month{tenant.is_active ? ' yet. Records are created automatically on the 1st.' : '. This tenant has moved out.'}</p>
          ) : (
            <>
              <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-3"><RentBadge status={current.status} /><span className="cs-kpi">{money(current.amount)}</span></div>
                <DueText record={current} />
              </div>
              <StatusExplainer record={current} />
              <div className="mt-4 border-t border-cs-border pt-4"><RentActions record={current} /></div>
            </>
          )}
        </Card>

        {older.length > 0 && (
          <Card title="Earlier months still unpaid" flush>
            <table className="cs-table">
              <tbody>
                {older.map((r) => (
                  <tr key={r.id}>
                    <td><Link to={`/rent/${r.id}`} className="font-semibold">{monthLabel(r.period)}</Link><div className="cs-caption">due {date(r.due_date)}</div></td>
                    <td className="cs-num">{money(r.amount)}</td>
                    <td><RentBadge status={r.status} /></td>
                    <td><RentActions record={r} compact /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        )}
      </div>

      <Card title="Details">
        <dl className="cs-dl">
          <dt>Phone</dt><dd className="cs-num">{phone(tenant.phone)}</dd>
          <dt>Email</dt><dd>{tenant.email || '-'}</dd>
          <dt>Room</dt><dd>{tenant.room_label}</dd>
          <dt>Monthly rent</dt><dd className="cs-num">{money(tenant.monthly_rent)}</dd>
          <dt>Due every month on</dt><dd>day {tenant.due_day}</dd>
          <dt>Joined</dt><dd>{date(tenant.joined_on)}</dd>
          <dt>WhatsApp</dt>
          <dd>{tenant.whatsapp_consent ? <><Badge tone="success">Consented</Badge><div className="cs-caption">{dateTime(tenant.consent_recorded_at)}</div></> : <Badge tone="danger">No consent</Badge>}</dd>
          <dt>Reminders</dt>
          <dd>{tenant.messages_stopped ? <><Badge tone="danger">All messages stopped</Badge><div className="cs-caption">{dateTime(tenant.messages_stopped_at)}</div></>
            : tenant.excluded_from_reminders ? 'Excluded' : tenant.automation_enabled ? 'Automatic' : 'Off for this tenant'}</dd>
        </dl>
      </Card>
    </div>
  )
}

function DueText({ record }: { record: RentRecord }) {
  if (record.status === 'PAID') return <PaidLine record={record} />
  if (record.status === 'PAYMENT_PROMISED' && record.promised_date) {
    const p = daysFrom(record.promised_date)
    return <span className={p < 0 ? 'font-semibold text-cs-danger' : 'cs-muted'}>
      {p < 0 ? `Promise missed by ${-p} day${p === -1 ? '' : 's'}` : p === 0 ? 'Promised for today' : `Promised for ${date(record.promised_date)}, in ${p} day${p === 1 ? '' : 's'}`}
    </span>
  }
  const d = daysFrom(record.due_date)
  return <span className={d < 0 ? 'font-semibold text-cs-danger' : 'cs-muted'}>{d < 0 ? `${-d} day${d === -1 ? '' : 's'} overdue` : d === 0 ? 'Due today' : `Due in ${d} day${d === 1 ? '' : 's'}`}</span>
}

function StatusExplainer({ record }: { record: RentRecord }) {
  const text: Record<string, string> = {
    PENDING: 'Not paid yet. Reminders go out on the schedule.',
    NO_RESPONSE: "Reminders were sent but the tenant hasn't replied. Consider calling them.",
    TENANT_CLAIMS_PAID: `The tenant says it's paid (${dateTime(record.tenant_responded_at)}). Check your UPI or bank app, then verify.`,
    PAYMENT_PROMISED: `The tenant promised to pay by ${date(record.promised_date)}. Reminders follow that date.`,
    PAID: `Payment recorded${record.verified_by ? ` by ${record.verified_by}` : ''}.${record.verification_remarks ? ` ${record.verification_remarks}` : ''}`,
  }
  return <p className={record.status === 'TENANT_CLAIMS_PAID' ? 'cs-callout' : 'cs-callout cs-callout-info'}>{text[record.status]}</p>
}

/* ------------------------------------------------------------------ rent history */
function RentTab({ records, loading }: { records: RentRecord[]; loading: boolean }) {
  const navigate = useNavigate()
  if (loading) return <Skeleton />
  return (
    <Card flush>
      {!records.length ? <Empty title="No rent records yet" /> : (
        <table className="cs-table">
          <thead><tr><th>Month</th><th>Amount</th><th>Due</th><th>Status</th><th>Payment</th><th className="w-40" /></tr></thead>
          <tbody>
            {records.map((r) => (
              <tr key={r.id} className="cs-row-link" onClick={() => navigate(`/rent/${r.id}`)}>
                <td className="font-semibold">{monthLabel(r.period)}</td>
                <td className="cs-num">{money(r.amount)}</td>
                <td className="cs-num">{date(r.due_date)}</td>
                <td><RentBadge status={r.status} />{r.status === 'PAYMENT_PROMISED' && <div className="cs-caption mt-1">by {date(r.promised_date)}</div>}</td>
                <td>{r.status === 'PAID' ? <PaidLine record={r} /> : <span className="cs-caption">-</span>}</td>
                <td><RentActions record={r} compact /></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  )
}

/* ------------------------------------------------------------------ stop / resume messages */
function StopMessagesButton({ tenant }: { tenant: Tenant }) {
  const notify = useNotify()
  const [open, setOpen] = useState(false)
  const stopping = !tenant.messages_stopped
  const save = useMutation({
    mutationFn: () => api(`/tenants/${tenant.id}/`, { method: 'PATCH', body: { messages_stopped: stopping } }),
    onSuccess: () => {
      notify.ok(stopping ? `WhatsApp messages to ${tenant.name} are stopped.` : `WhatsApp messages to ${tenant.name} are back on.`)
      setOpen(false)
    },
    onError: notify.fail,
  })
  return (
    <>
      <button className={`cs-btn ${stopping ? '' : 'cs-btn-primary'}`} onClick={() => setOpen(true)}>
        {stopping ? <><BellOff size={16} /> Stop messages</> : <><BellRing size={16} /> Resume messages</>}
      </button>
      {open && (
        <Modal open onClose={() => setOpen(false)} title={stopping ? `Stop messages to ${tenant.name}?` : `Resume messages to ${tenant.name}?`} width={480}
          footer={<><button className="cs-btn" onClick={() => setOpen(false)}>Cancel</button>
            <button className={`cs-btn ${stopping ? 'cs-btn-danger' : 'cs-btn-primary'}`} disabled={save.isPending} onClick={() => save.mutate()}>
              {stopping ? 'Stop messages' : 'Resume messages'}</button></>}>
          <p className="cs-muted">
            {stopping
              ? 'No reminders, follow-ups or automatic replies will be sent to this tenant, including ones already queued. If they write to you, the message is saved and you get an alert, but the bot stays silent.'
              : 'Reminders and automatic replies start again from the next scheduled step. Messages skipped while stopped are not sent.'}
          </p>
        </Modal>
      )}
    </>
  )
}

/* ------------------------------------------------------------------ whatsapp */
function WhatsAppTab({ tenant }: { tenant: Tenant }) {
  const notify = useNotify()
  const canSend = tenant.whatsapp_consent && !tenant.messages_stopped
  const [text, setText] = useState('')
  const thread = useRef<HTMLDivElement>(null)
  const convo = useQuery({
    queryKey: ['tenant', tenant.id, 'conversation'],
    queryFn: () => api<ConversationItem[]>(`/tenants/${tenant.id}/conversation/`),
    refetchInterval: 10_000,
  })
  const send = useMutation({
    mutationFn: () => api(`/tenants/${tenant.id}/message/`, { method: 'POST', body: { text } }),
    onSuccess: () => { setText(''); notify.ok('Message queued. It goes out when WhatsApp is connected.') },
    onError: notify.fail,
  })
  // Keep the newest message in view by scrolling the chat box only, never the page.
  useEffect(() => { const el = thread.current; if (el) el.scrollTop = el.scrollHeight }, [convo.data?.length])

  return (
    <Card flush title="Chat" actions={<span className="cs-caption">Updates every 10 seconds</span>}>
      {convo.isLoading ? <Skeleton /> : !convo.data?.length ? <Empty title="No messages yet">Reminders and replies appear here.</Empty> : (
        <div ref={thread} className="cs-thread">
          {convo.data.map((m) => m.direction === 'out' ? (
            <div key={`o${m.id}`} className="cs-bubble cs-bubble-out">
              <div>{m.body || <span className="cs-muted">(written when sent)</span>}</div>
              <div className="cs-caption mt-1 flex flex-wrap items-center justify-end gap-2">{m.type_label} · {dateTime(m.at)} <OutboundBadge status={m.status} /></div>
            </div>
          ) : (
            <div key={`i${m.id}`} className="cs-bubble">
              <div>{m.text}</div>
              <div className="cs-caption mt-1">{dateTime(m.at)}{m.intent && ` · understood as: ${INTENT_LABEL[m.intent] ?? m.intent}`}</div>
            </div>
          ))}
        </div>
      )}
      <form className="flex items-end gap-3 border-t border-cs-border p-4" onSubmit={(e) => { e.preventDefault(); send.mutate() }}>
        <div className="flex-1">
          <Field label="Message" htmlFor="wa-msg" help={tenant.messages_stopped ? 'Messages to this tenant are stopped. Resume them to send.'
            : !tenant.whatsapp_consent ? "This tenant hasn't agreed to WhatsApp messages." : undefined}>
            <textarea id="wa-msg" className="cs-input min-h-16" value={text} disabled={!canSend} onChange={(e) => setText(e.target.value)} />
          </Field>
        </div>
        <button className="cs-btn cs-btn-primary" disabled={send.isPending || !text.trim() || !canSend}>Send</button>
      </form>
    </Card>
  )
}

/* ------------------------------------------------------------------ activity */
function ActivityTab({ tenantId }: { tenantId: number }) {
  const q = useQuery({ queryKey: ['tenant', tenantId, 'activity'], queryFn: () => api<ActivityItem[]>(`/tenants/${tenantId}/activity/`) })
  if (q.isLoading) return <Skeleton />
  if (q.error) return <ErrorNote error={q.error} />
  return (
    <Card flush>
      {!q.data?.length ? <Empty title="No activity yet" /> : (
        <ol className="px-5 py-4">
          {q.data.map((a) => (
            <li key={a.kind === 'status' ? `s${a.id}` : a.id} className="relative border-l-2 border-cs-border pb-5 pl-5 last:pb-0">
              <span className="absolute top-1.5 -left-[5px] h-2 w-2 rounded-full bg-cs-accent" aria-hidden />
              {a.kind === 'status' ? (
                <>
                  <div className="flex flex-wrap items-center gap-2">
                    <Link to={`/rent/${a.rent_record}`} className="font-semibold">{monthLabel(a.month)}</Link>
                    <span className="cs-muted">{a.from_status ? `${RENT_STATUS[a.from_status].label} →` : ''}</span>
                    <RentBadge status={a.to_status} />
                  </div>
                  <p className="cs-muted">{a.note}</p>
                  {a.reply_text && <p className="cs-caption">Reply: "{a.reply_text}"</p>}
                  <p className="cs-caption">{dateTime(a.at)} · {a.changed_by ?? SOURCE_LABEL[a.source]}</p>
                </>
              ) : (
                <>
                  <p className="font-semibold">{a.title}</p>
                  {a.note && <p className="cs-muted">{a.note}</p>}
                  <p className="cs-caption">{dateTime(a.at)} · {a.changed_by}</p>
                </>
              )}
            </li>
          ))}
        </ol>
      )}
    </Card>
  )
}
