import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowLeft } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'

import { PaidLine, RentActions } from '@/components/RentActions'
import { InboundBadge, OutboundBadge, RentBadge } from '@/components/StatusBadges'
import { useNotify } from '@/components/toast'
import { Badge, Card, Empty, ErrorNote, Field, PageHeader, Skeleton } from '@/components/ui'
import { api } from '@/lib/api'
import { date, dateTime, INTENT_LABEL, money, monthLabel, phone, RENT_STATUS, SOURCE_LABEL } from '@/lib/format'
import type { RentRecordDetail } from '@/lib/types'

type Action = 'remark'

export default function RentDetail() {
  const { id } = useParams()
  const notify = useNotify()
  const q = useQuery({ queryKey: ['rent', id], queryFn: () => api<RentRecordDetail>(`/rent/${id}/`) })
  const [remarks, setRemarks] = useState('')
  const [text, setText] = useState('')
  const [edit, setEdit] = useState({ amount: '', due_date: '' })

  useEffect(() => {
    if (q.data) {
      setRemarks(q.data.verification_remarks)
      setEdit({ amount: q.data.amount, due_date: q.data.due_date })
    }
  }, [q.data])

  const act = useMutation({
    mutationFn: (a: Action) => api<RentRecordDetail>(`/rent/${id}/${a}/`, { method: 'POST', body: { remarks } }),
    onSuccess: () => notify.ok('Remark saved.'),
    onError: notify.fail,
  })
  const send = useMutation({
    mutationFn: () => api(`/rent/${id}/message/`, { method: 'POST', body: { text } }),
    onSuccess: () => { setText(''); notify.ok('Message queued. It is sent when WhatsApp is connected.') },
    onError: notify.fail,
  })
  const save = useMutation({
    mutationFn: () => api(`/rent/${id}/`, { method: 'PATCH', body: edit }),
    onSuccess: () => notify.ok('Rent record updated.'),
    onError: notify.fail,
  })

  if (q.isLoading) return <Skeleton rows={10} />
  if (q.error) return <ErrorNote error={q.error} />
  const r = q.data!
  const paid = r.status === 'PAID'

  return (
    <>
      <div className="mb-3 flex flex-wrap gap-4">
        <Link to={`/rent?status=${r.status}`} className="cs-muted inline-flex items-center gap-1"><ArrowLeft size={15} /> Rent</Link>
        <Link to={`/tenants/${r.tenant.id}`} className="cs-muted">Tenant profile</Link>
      </div>
      <PageHeader title={<span className="flex flex-wrap items-center gap-3">{r.tenant.name} · {monthLabel(r.period)} <RentBadge status={r.status} /></span>}
        description={`${r.tenant.room_label} · ${phone(r.tenant.phone)}`} />

      <div className="mb-6 grid gap-6 lg:grid-cols-2">
        <Card title="Details">
          <dl className="grid grid-cols-[150px_1fr] gap-y-2">
            <dt className="cs-muted">Amount</dt><dd className="cs-num font-semibold">{money(r.amount)}</dd>
            <dt className="cs-muted">Due date</dt><dd className="cs-num">{date(r.due_date)}</dd>
            <dt className="cs-muted">Promised date</dt><dd className="cs-num">{date(r.promised_date)}</dd>
            <dt className="cs-muted">Tenant replied</dt><dd>{dateTime(r.tenant_responded_at)}</dd>
            <dt className="cs-muted">WhatsApp</dt>
            <dd>{r.tenant.whatsapp_consent ? <Badge tone="success">Consented</Badge> : <Badge tone="danger">No consent: no messages sent</Badge>}</dd>
            <dt className="cs-muted">Payment</dt><dd>{paid ? <PaidLine record={r} /> : '-'}</dd>
            <dt className="cs-muted">Recorded by</dt><dd>{r.verified_by ? `${r.verified_by}, ${dateTime(r.verified_at)}` : '-'}</dd>
          </dl>
          {!paid && (
            <form className="mt-5 grid grid-cols-[1fr_1fr_auto] items-end gap-3 border-t border-cs-border pt-4"
              onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
              <Field label="Amount (₹)" htmlFor="amt"><input id="amt" className="cs-input" type="number" min="0" step="1" value={edit.amount} onChange={(e) => setEdit({ ...edit, amount: e.target.value })} /></Field>
              <Field label="Due date" htmlFor="due"><input id="due" className="cs-input" type="date" value={edit.due_date} onChange={(e) => setEdit({ ...edit, due_date: e.target.value })} /></Field>
              <button className="cs-btn" disabled={save.isPending || (edit.amount === r.amount && edit.due_date === r.due_date)}>Save</button>
            </form>
          )}
        </Card>

        <Card title="Status">
          <div className="mb-4 flex flex-wrap items-center gap-3"><RentBadge status={r.status} />{paid && <PaidLine record={r} />}</div>
          {r.status === 'TENANT_CLAIMS_PAID' && <p className="cs-callout mb-4">The tenant says this rent is paid. Check the money arrived, then verify it.</p>}
          {r.status === 'PAYMENT_PROMISED' && <p className="cs-callout cs-callout-info mb-4">Promised to pay by {date(r.promised_date)}. Reminders follow that date.</p>}
          {paid && <p className="cs-callout cs-callout-info mb-4">Recorded as paid{r.verified_by ? ` by ${r.verified_by}` : ''}. Reminders for this month have stopped.</p>}
          <RentActions record={r} />
          <div className="mt-5 border-t border-cs-border pt-4">
            <Field label="Remarks" htmlFor="rem" help="Private note for you; the tenant never sees it.">
              <textarea id="rem" className="cs-input min-h-16" value={remarks} onChange={(e) => setRemarks(e.target.value)} />
            </Field>
            <button className="cs-btn mt-3" disabled={act.isPending || remarks === r.verification_remarks} onClick={() => act.mutate('remark')}>Save remark</button>
          </div>
        </Card>
      </div>

      <div className="mb-6 grid gap-6 lg:grid-cols-[1.6fr_1fr]">
        <Card title="Status history" flush>
          {!r.history.length ? <Empty title="No status changes yet" /> : (
            <ol className="px-5 py-4">
              {r.history.map((h) => (
                <li key={h.id} className="relative border-l-2 border-cs-border pb-4 pl-5 last:pb-0">
                  <span className="absolute top-1.5 -left-[5px] h-2 w-2 rounded-full bg-cs-accent" aria-hidden />
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold">{RENT_STATUS[h.to_status].label}</span>
                    <span className="cs-caption">{dateTime(h.created_at)} · {h.changed_by ?? SOURCE_LABEL[h.source]}</span>
                  </div>
                  <p className="cs-muted">{h.note}</p>
                  {h.reply_text && <p className="cs-caption">Reply: "{h.reply_text}"</p>}
                </li>
              ))}
            </ol>
          )}
        </Card>

        <Card title="Send a WhatsApp message">
          <form onSubmit={(e) => { e.preventDefault(); send.mutate() }}>
            <Field label="Message" htmlFor="msg"><textarea id="msg" className="cs-input" required value={text} onChange={(e) => setText(e.target.value)} /></Field>
            <button className="cs-btn mt-3" disabled={send.isPending || !text.trim() || !r.tenant.whatsapp_consent}>Queue message</button>
            {!r.tenant.whatsapp_consent && <p className="cs-help">This tenant hasn't consented to WhatsApp messages.</p>}
          </form>
        </Card>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Tenant replies">
          {!r.inbound.length ? <p className="cs-muted">No replies for this month.</p> : (
            <ul className="space-y-3">
              {r.inbound.map((m) => (
                <li key={m.id}>
                  <div className="cs-caption mb-1 flex flex-wrap items-center gap-2">{dateTime(m.received_at)} <InboundBadge status={m.processing_status} /> {INTENT_LABEL[m.intent] ?? m.intent}</div>
                  <pre className="cs-msg cs-chat">{m.text}</pre>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Messages sent">
          {!r.outbound.length ? <p className="cs-muted">Nothing sent for this month yet.</p> : (
            <ul className="space-y-3">
              {r.outbound.map((m) => (
                <li key={m.id}>
                  <div className="cs-caption mb-1 flex flex-wrap items-center gap-2">{dateTime(m.created_at)} · {m.type_label} <OutboundBadge status={m.status} /></div>
                  <pre className="cs-msg cs-chat">{m.body || '(written when sent)'}</pre>
                  {m.failure_reason && <p className="cs-caption mt-1">{m.failure_reason}</p>}
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

    </>
  )
}
