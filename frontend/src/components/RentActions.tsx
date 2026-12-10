import { useMutation } from '@tanstack/react-query'
import { CalendarClock, CheckCircle2, RotateCcw } from 'lucide-react'
import { useState, type FormEvent } from 'react'

import { useAuth } from '@/auth/AuthProvider'
import { useNotify } from '@/components/toast'
import { Field, Modal } from '@/components/ui'
import { api } from '@/lib/api'
import { addDays, date, money, monthLabel, PAYMENT_METHOD, today } from '@/lib/format'
import type { PaymentMethod, RentRecord } from '@/lib/types'

type Dialog = 'pay' | 'promise' | 'pending' | null

/**
 * Every way an admin changes a rent status. Used on the rent list, rent record, tenant profile and overview,
 * so the rules (and wording) are the same everywhere.
 */
export function RentActions({ record, compact }: { record: RentRecord; compact?: boolean }) {
  const { user } = useAuth()
  const [open, setOpen] = useState<Dialog>(null)
  const s = record.status
  const paid = s === 'PAID'
  const stop = (e: React.MouseEvent) => e.stopPropagation()

  return (
    <div className="flex flex-wrap gap-2" onClick={stop}>
      {!paid && (
        <button className={`cs-btn cs-btn-primary ${compact ? 'cs-btn-sm' : ''}`} onClick={() => setOpen('pay')}>
          <CheckCircle2 size={compact ? 14 : 16} /> {s === 'TENANT_CLAIMS_PAID' ? 'Verify payment' : 'Record payment'}
        </button>
      )}
      {!compact && !paid && (
        <button className="cs-btn" onClick={() => setOpen('promise')}><CalendarClock size={16} /> {s === 'PAYMENT_PROMISED' ? 'Change promised date' : 'Promised date'}</button>
      )}
      {!compact && (s === 'TENANT_CLAIMS_PAID' || s === 'PAYMENT_PROMISED' || s === 'NO_RESPONSE') && (
        <button className="cs-btn" onClick={() => setOpen('pending')}><RotateCcw size={16} /> {s === 'TENANT_CLAIMS_PAID' ? 'Not received' : 'Back to pending'}</button>
      )}
      {!compact && paid && user?.is_superuser && (
        <button className="cs-btn cs-btn-danger" onClick={() => setOpen('pending')}><RotateCcw size={16} /> Reopen</button>
      )}
      {open === 'pay' && <RecordPaymentDialog record={record} onClose={() => setOpen(null)} />}
      {open === 'promise' && <PromiseDialog record={record} onClose={() => setOpen(null)} />}
      {open === 'pending' && <PendingDialog record={record} onClose={() => setOpen(null)} />}
    </div>
  )
}

function Summary({ record }: { record: RentRecord }) {
  return (
    <div className="cs-chat mb-4 flex items-center justify-between gap-3">
      <div>
        <p className="font-semibold">{record.tenant.name}</p>
        <p className="cs-caption">{record.tenant.room_label} · {monthLabel(record.period)} · due {date(record.due_date)}</p>
      </div>
      <p className="cs-kpi">{money(record.amount)}</p>
    </div>
  )
}

export function RecordPaymentDialog({ record, onClose }: { record: RentRecord; onClose: () => void }) {
  const notify = useNotify()
  const [d, setD] = useState({ paid_on: today(), method: 'UPI' as PaymentMethod, reference: '', remarks: '' })
  const save = useMutation({
    mutationFn: () => api(`/rent/${record.id}/record-payment/`, { method: 'POST', body: d }),
    onSuccess: () => { notify.ok(`${record.tenant.name}: ${money(record.amount)} recorded as paid. Reminders for ${monthLabel(record.period)} stopped.`); onClose() },
    onError: notify.fail,
  })
  const submit = (e: FormEvent) => { e.preventDefault(); save.mutate() }

  return (
    <Modal open onClose={onClose} title={record.status === 'TENANT_CLAIMS_PAID' ? 'Verify and record payment' : 'Record payment'} width={520}
      footer={<><button className="cs-btn" onClick={onClose}>Cancel</button>
        <button form="pay-form" className="cs-btn cs-btn-primary" disabled={save.isPending}>{save.isPending ? 'Saving…' : `Mark ${money(record.amount)} as paid`}</button></>}>
      <Summary record={record} />
      {record.status === 'TENANT_CLAIMS_PAID' && (
        <p className="cs-callout mb-4">The tenant said on WhatsApp that they paid. Check your UPI or bank app before you confirm.</p>
      )}
      <form id="pay-form" onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
        <Field label="Received on" htmlFor="p-date">
          <input id="p-date" type="date" className="cs-input" required max={today()} value={d.paid_on} onChange={(e) => setD({ ...d, paid_on: e.target.value })} />
        </Field>
        <Field label="Paid by" htmlFor="p-method">
          <select id="p-method" className="cs-input" value={d.method} onChange={(e) => setD({ ...d, method: e.target.value as PaymentMethod })}>
            {Object.entries(PAYMENT_METHOD).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </Field>
        <div className="sm:col-span-2">
          <Field label="Reference (optional)" htmlFor="p-ref" help="UPI transaction ID or bank reference, so you can find it later.">
            <input id="p-ref" className="cs-input" maxLength={100} value={d.reference} onChange={(e) => setD({ ...d, reference: e.target.value })} />
          </Field>
        </div>
        <div className="sm:col-span-2">
          <Field label="Note (optional)" htmlFor="p-note"><input id="p-note" className="cs-input" value={d.remarks} onChange={(e) => setD({ ...d, remarks: e.target.value })} /></Field>
        </div>
      </form>
      <p className="cs-caption mt-4">Reminders for this month stop. Next month's rent is not affected.</p>
    </Modal>
  )
}

function PromiseDialog({ record, onClose }: { record: RentRecord; onClose: () => void }) {
  const notify = useNotify()
  const [d, setD] = useState({ promised_date: record.promised_date ?? addDays(today(), 3), remarks: '' })
  const save = useMutation({
    mutationFn: () => api(`/rent/${record.id}/set-promise/`, { method: 'POST', body: d }),
    onSuccess: () => { notify.ok(`${record.tenant.name} promised to pay by ${date(d.promised_date)}.`); onClose() },
    onError: notify.fail,
  })
  const quick: [string, string][] = [['In 3 days', addDays(today(), 3)], ['In 7 days', addDays(today(), 7)], ['In 15 days', addDays(today(), 15)]]

  return (
    <Modal open onClose={onClose} title="Promised payment date" width={480}
      footer={<><button className="cs-btn" onClick={onClose}>Cancel</button>
        <button form="promise-form" className="cs-btn cs-btn-primary" disabled={save.isPending}>Save promise</button></>}>
      <Summary record={record} />
      <p className="cs-muted mb-4">Use this when the tenant tells you by phone or in person when they'll pay. Reminders pause and start again around that date.</p>
      <form id="promise-form" className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
        <Field label="Will pay by" htmlFor="pr-date">
          <input id="pr-date" type="date" className="cs-input" required min={today()} value={d.promised_date} onChange={(e) => setD({ ...d, promised_date: e.target.value })} />
        </Field>
        <div className="flex flex-wrap gap-2">
          {quick.map(([l, v]) => <button type="button" key={l} className="cs-btn cs-btn-sm" onClick={() => setD({ ...d, promised_date: v })}>{l}</button>)}
        </div>
        <Field label="Note (optional)" htmlFor="pr-note"><input id="pr-note" className="cs-input" placeholder="e.g. salary on 10th" value={d.remarks} onChange={(e) => setD({ ...d, remarks: e.target.value })} /></Field>
      </form>
    </Modal>
  )
}

function PendingDialog({ record, onClose }: { record: RentRecord; onClose: () => void }) {
  const notify = useNotify()
  const [remarks, setRemarks] = useState('')
  const reopen = record.status === 'PAID'
  const claim = record.status === 'TENANT_CLAIMS_PAID'
  const save = useMutation({
    mutationFn: () => api(`/rent/${record.id}/keep-pending/`, { method: 'POST', body: { remarks } }),
    onSuccess: () => {
      notify.ok(claim ? `${record.tenant.name} was told on WhatsApp that the payment hasn't arrived. Reminders continue.`
        : `${record.tenant.name}'s rent is Pending again. Reminders continue.`)
      onClose()
    },
    onError: notify.fail,
  })
  return (
    <Modal open onClose={onClose} title={reopen ? 'Reopen this payment?' : claim ? 'Payment not received?' : 'Back to pending?'} width={480}
      footer={<><button className="cs-btn" onClick={onClose}>Cancel</button>
        <button className={`cs-btn ${reopen ? 'cs-btn-danger' : 'cs-btn-primary'}`} disabled={save.isPending} onClick={() => save.mutate()}>
          {reopen ? 'Reopen as pending' : 'Set to pending'}</button></>}>
      <Summary record={record} />
      <p className="cs-muted mb-4">
        {reopen ? 'The recorded payment details are removed and the rent becomes unpaid again.'
          : claim ? "Use this if the money hasn't arrived. The rent goes back to Pending, the tenant gets a WhatsApp message saying the payment wasn't received (with the options to answer again), and reminders start again."
          : 'The promise or status is cleared and reminders follow the normal schedule again.'}
      </p>
      <Field label="Reason (optional)" htmlFor="pe-note"><input id="pe-note" className="cs-input" value={remarks} onChange={(e) => setRemarks(e.target.value)} /></Field>
    </Modal>
  )
}

/** Payment details line for a paid record. */
export function PaidLine({ record }: { record: RentRecord }) {
  if (record.status !== 'PAID') return null
  const parts = [record.paid_on && `Paid ${date(record.paid_on)}`, record.payment_method && PAYMENT_METHOD[record.payment_method],
    record.payment_reference && `ref ${record.payment_reference}`].filter(Boolean)
  return <span className="cs-caption">{parts.join(' · ') || 'Paid'}</span>
}
