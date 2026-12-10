import { useMutation, useQuery } from '@tanstack/react-query'
import { Eye, Pencil, Plus, Send, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'

import { useNotify } from '@/components/toast'
import { Badge, Card, Check, ConfirmDialog, Empty, ErrorNote, Field, Modal, PageHeader, Skeleton, Tabs } from '@/components/ui'
import { api } from '@/lib/api'
import type { PG, AutomationSettings, MessageTemplate, Paginated, ReminderStep, TemplateOption } from '@/lib/types'

type Tab = 'pg' | 'automation' | 'schedule' | 'templates'

export default function Settings() {
  const [sp, setSp] = useSearchParams()
  const tab = (sp.get('tab') as Tab) || 'schedule'
  return (
    <>
      <PageHeader title="Settings" description="When reminders go out, what they say, and how replies are handled." />
      <div className="mb-6">
        <Tabs value={tab} onChange={(v) => setSp({ tab: v }, { replace: true })}
          items={[{ value: 'pg', label: 'PG details' }, { value: 'schedule', label: 'Reminder schedule' }, { value: 'templates', label: 'Message templates' }, { value: 'automation', label: 'Automation rules' }]} />
      </div>
      {tab === 'schedule' && <Schedule />}
      {tab === 'templates' && <Templates />}
      {tab === 'automation' && <Automation />}
      {tab === 'pg' && <PgDetails />}
    </>
  )
}

/* ------------------------------------------------------------------ PG details */
function PgDetails() {
  const notify = useNotify()
  const q = useQuery({ queryKey: ['pg'], queryFn: () => api<PG>('/pg/') })
  const [d, setD] = useState({ name: '', address: '', phone: '', upi_id: '' })
  useEffect(() => { if (q.data) setD({ name: q.data.name, address: q.data.address, phone: q.data.phone, upi_id: q.data.upi_id }) }, [q.data])
  const save = useMutation({
    mutationFn: () => api('/pg/', { method: 'PATCH', body: d }),
    onSuccess: () => notify.ok('PG details saved.'),
    onError: notify.fail,
  })
  if (q.isLoading) return <Skeleton rows={4} />
  if (q.error) return <ErrorNote error={q.error} />
  return (
    <form className="max-w-2xl" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
      <Card title="Your PG">
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="sm:col-span-2"><Field label="PG name" htmlFor="pg-name" help="Shown in the sidebar, emails, and as {pg_name} in messages.">
            <input id="pg-name" className="cs-input" required value={d.name} onChange={(e) => setD({ ...d, name: e.target.value })} /></Field></div>
          <div className="sm:col-span-2"><Field label="Address" htmlFor="pg-addr">
            <textarea id="pg-addr" className="cs-input min-h-16" value={d.address} onChange={(e) => setD({ ...d, address: e.target.value })} /></Field></div>
          <Field label="Contact number" htmlFor="pg-phone" help="Use {pg_phone} in messages.">
            <input id="pg-phone" className="cs-input" type="tel" value={d.phone} onChange={(e) => setD({ ...d, phone: e.target.value })} /></Field>
          <Field label="UPI ID for rent" htmlFor="pg-upi" help="Use {upi_id} in reminders so tenants know where to pay.">
            <input id="pg-upi" className="cs-input" placeholder="owner@upi" value={d.upi_id} onChange={(e) => setD({ ...d, upi_id: e.target.value })} /></Field>
        </div>
      </Card>
      <button className="cs-btn cs-btn-primary mt-6" disabled={save.isPending}>Save PG details</button>
    </form>
  )
}

/* ------------------------------------------------------------------ automation rules */
function Automation() {
  const notify = useNotify()
  const q = useQuery({ queryKey: ['automation-settings'], queryFn: () => api<AutomationSettings>('/automation-settings/') })
  const [d, setD] = useState<AutomationSettings | null>(null)
  useEffect(() => { if (q.data) setD(q.data) }, [q.data])
  const save = useMutation({
    mutationFn: (body: Partial<AutomationSettings>) => api('/automation-settings/', { method: 'PATCH', body }),
    onSuccess: () => notify.ok('Settings saved.'),
    onError: notify.fail,
  })
  const sendNow = useMutation({
    mutationFn: () => api<{ sent_to: string[] }>('/report/send/', { method: 'POST' }),
    onSuccess: (r) => notify.ok(`Report emailed to ${r.sent_to.join(', ')}.`),
    onError: notify.fail,
  })
  if (q.isLoading || !d) return <Skeleton rows={6} />
  if (q.error) return <ErrorNote error={q.error} />
  const num = (k: keyof AutomationSettings) => (e: React.ChangeEvent<HTMLInputElement>) => setD({ ...d, [k]: Number(e.target.value) })

  return (
    <form onSubmit={(e) => { e.preventDefault(); const { automation_enabled: _a, automation_paused: _p, updated_at: _u, ...body } = d; save.mutate(body) }}>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Replies and statuses">
          <div className="space-y-4">
            <Field label="Mark 'No response' after (hours)" htmlFor="nr" help="Counted from when a reminder was sent without a reply.">
              <input id="nr" type="number" min="1" className="cs-input" value={d.no_response_after_hours} onChange={num('no_response_after_hours')} />
            </Field>
            <Field label="Latest promised date allowed (days ahead)" htmlFor="pm" help="A tenant can't promise a date further out than this.">
              <input id="pm" type="number" min="1" className="cs-input" value={d.promise_max_days_ahead} onChange={num('promise_max_days_ahead')} />
            </Field>
            <Field label="Wait for a promised date (hours)" htmlFor="ct" help="After a tenant replies '2', how long we accept a date.">
              <input id="ct" type="number" min="1" className="cs-input" value={d.conversation_timeout_hours} onChange={num('conversation_timeout_hours')} />
            </Field>
          </div>
        </Card>
        <Card title="Daily reminder when a tenant doesn't reply">
          <div className="space-y-4">
            <Check label="Send a daily 'please reply' message" checked={d.daily_followup_enabled} onChange={(v) => setD({ ...d, daily_followup_enabled: v })}
              help="For rent marked 'No response'. Skipped on days another reminder goes out, or when the tenant wrote in the last 24 hours." />
            <Field label="Send at" htmlFor="ft">
              <input id="ft" type="time" className="cs-input w-40" value={d.daily_followup_time.slice(0, 5)} onChange={(e) => setD({ ...d, daily_followup_time: e.target.value })} />
            </Field>
            <Field label="Stop after (days)" htmlFor="fm" help="0 = keep going until they reply. Many unanswered messages raise the risk of WhatsApp restricting your number.">
              <input id="fm" type="number" min="0" className="cs-input w-40" value={d.daily_followup_max_days} onChange={num('daily_followup_max_days')} />
            </Field>
          </div>
        </Card>
        <Card title="Daily email report">
          <div className="space-y-4">
            <Check label="Send a daily report to the admin email" checked={d.daily_report_enabled} onChange={(v) => setD({ ...d, daily_report_enabled: v })}
              help="Claims to verify, promises due, overdue rent and WhatsApp health." />
            <Field label="Send at" htmlFor="rt">
              <input id="rt" type="time" className="cs-input w-40" value={d.daily_report_time.slice(0, 5)} onChange={(e) => setD({ ...d, daily_report_time: e.target.value })} />
            </Field>
            <div className="flex flex-wrap gap-2">
              <a className="cs-btn" href="/api/report/preview/" target="_blank" rel="noreferrer"><Eye size={16} /> Preview report</a>
              <button type="button" className="cs-btn" disabled={sendNow.isPending} onClick={() => sendNow.mutate()}><Send size={16} /> {sendNow.isPending ? 'Sending…' : 'Email it now'}</button>
            </div>
            <p className="cs-caption">Automation on/off and pause are on the WhatsApp page.</p>
          </div>
        </Card>
      </div>
      <div className="mt-6"><button className="cs-btn cs-btn-primary" disabled={save.isPending}>Save settings</button></div>
    </form>
  )
}

/* ------------------------------------------------------------------ schedule */
type StepDraft = Omit<ReminderStep, 'id' | 'template_name'> & { id?: number }

function describe(s: { trigger: string; offset_days: number }) {
  const base = s.trigger === 'DUE_DATE' ? 'due date' : 'promised date'
  if (s.offset_days === 0) return `On the ${base}`
  const n = Math.abs(s.offset_days)
  return `${n} day${n > 1 ? 's' : ''} ${s.offset_days < 0 ? 'before' : 'after'} the ${base}`
}

function Schedule() {
  const notify = useNotify()
  const steps = useQuery({ queryKey: ['steps'], queryFn: () => api<Paginated<ReminderStep>>('/reminder-steps/', { params: { page_size: 200 } }) })
  const templates = useQuery({ queryKey: ['templates'], queryFn: () => api<Paginated<MessageTemplate>>('/templates/', { params: { page_size: 200 } }) })
  const [draft, setDraft] = useState<StepDraft | null>(null)
  const [del, setDel] = useState<ReminderStep | null>(null)
  const save = useMutation({
    mutationFn: (s: StepDraft) => api(s.id ? `/reminder-steps/${s.id}/` : '/reminder-steps/', { method: s.id ? 'PATCH' : 'POST', body: s }),
    onSuccess: () => { notify.ok('Reminder step saved.'); setDraft(null) },
    onError: notify.fail,
  })
  const toggle = useMutation({
    mutationFn: (s: ReminderStep) => api(`/reminder-steps/${s.id}/`, { method: 'PATCH', body: { is_active: !s.is_active } }),
    onError: notify.fail,
  })
  const remove = useMutation({
    mutationFn: (id: number) => api(`/reminder-steps/${id}/`, { method: 'DELETE' }),
    onSuccess: () => { notify.ok('Step deleted.'); setDel(null) },
    onError: notify.fail,
  })

  if (steps.isLoading) return <Skeleton rows={6} />
  if (steps.error) return <ErrorNote error={steps.error} />
  const groups: [string, ReminderStep[]][] = [
    ['Before and after the due date', steps.data!.results.filter((s) => s.trigger === 'DUE_DATE')],
    ['After a tenant promises a date', steps.data!.results.filter((s) => s.trigger === 'PROMISED_DATE')],
  ]
  const firstTemplate = templates.data?.results.find((t) => t.key === 'rent_reminder')?.id ?? templates.data?.results[0]?.id ?? 0

  return (
    <>
      <p className="cs-callout cs-callout-info mb-6">
        Every few minutes the system checks this schedule. Each step goes to a tenant at most once per month. A step is skipped if the
        rent is already paid, the tenant has claimed payment, or it's more than 12 hours late.
      </p>
      <div className="mb-4 flex justify-end">
        <button className="cs-btn cs-btn-primary" onClick={() => setDraft({ name: '', trigger: 'DUE_DATE', offset_days: 0, send_time: '10:00', template: firstTemplate, is_active: true })}>
          <Plus size={16} /> Add step
        </button>
      </div>
      <div className="space-y-6">
        {groups.map(([title, items]) => (
          <Card key={title} title={title} flush>
            {!items.length ? <Empty title="No steps" /> : (
              <table className="cs-table">
                <thead><tr><th>When</th><th>Time</th><th>Message</th><th>Active</th><th className="w-24" /></tr></thead>
                <tbody>
                  {items.map((s) => (
                    <tr key={s.id}>
                      <td><span className="font-semibold">{describe(s)}</span><div className="cs-caption">{s.name}</div></td>
                      <td className="cs-num">{s.send_time.slice(0, 5)}</td>
                      <td>{s.template_name}</td>
                      <td>
                        <label className="cs-check"><input type="checkbox" checked={s.is_active} onChange={() => toggle.mutate(s)} aria-label={`Active: ${s.name}`} />
                          <span>{s.is_active ? <Badge tone="success">On</Badge> : <Badge>Off</Badge>}</span></label>
                      </td>
                      <td>
                        <div className="flex justify-end gap-1">
                          <button className="cs-btn cs-btn-sm cs-icon-btn" aria-label={`Edit ${s.name}`} onClick={() => setDraft({ ...s, send_time: s.send_time.slice(0, 5) })}><Pencil size={14} /></button>
                          <button className="cs-btn cs-btn-sm cs-icon-btn cs-btn-danger" aria-label={`Delete ${s.name}`} onClick={() => setDel(s)}><Trash2 size={14} /></button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        ))}
      </div>

      {draft && (
        <Modal open onClose={() => setDraft(null)} title={draft.id ? 'Edit reminder step' : 'Add reminder step'}
          footer={<><button className="cs-btn" onClick={() => setDraft(null)}>Cancel</button><button form="step-form" className="cs-btn cs-btn-primary" disabled={save.isPending}>Save</button></>}>
          <form id="step-form" className="grid gap-4 sm:grid-cols-2" onSubmit={(e: FormEvent) => { e.preventDefault(); save.mutate(draft) }}>
            <div className="sm:col-span-2">
              <Field label="Name" htmlFor="s-name"><input id="s-name" className="cs-input" required value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></Field>
            </div>
            <Field label="Counted from" htmlFor="s-trig">
              <select id="s-trig" className="cs-input" value={draft.trigger} onChange={(e) => setDraft({ ...draft, trigger: e.target.value as StepDraft['trigger'] })}>
                <option value="DUE_DATE">Rent due date</option>
                <option value="PROMISED_DATE">Tenant's promised date</option>
              </select>
            </Field>
            <Field label="Days (negative = before)" htmlFor="s-off">
              <input id="s-off" type="number" className="cs-input" value={draft.offset_days} onChange={(e) => setDraft({ ...draft, offset_days: Number(e.target.value) })} />
            </Field>
            <Field label="Send at" htmlFor="s-time"><input id="s-time" type="time" className="cs-input" required value={draft.send_time} onChange={(e) => setDraft({ ...draft, send_time: e.target.value })} /></Field>
            <Field label="Message template" htmlFor="s-tpl">
              <select id="s-tpl" className="cs-input" value={draft.template} onChange={(e) => setDraft({ ...draft, template: Number(e.target.value) })}>
                {templates.data?.results.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select>
            </Field>
            <p className="cs-callout cs-callout-info sm:col-span-2">{describe(draft)}, at {draft.send_time || '--:--'}.</p>
            <div className="sm:col-span-2"><Check label="Active" checked={draft.is_active} onChange={(v) => setDraft({ ...draft, is_active: v })} /></div>
          </form>
        </Modal>
      )}
      <ConfirmDialog open={!!del} onClose={() => setDel(null)} danger busy={remove.isPending} title={`Delete "${del?.name}"?`}
        confirmLabel="Delete" onConfirm={() => del && remove.mutate(del.id)} message="Reminders already sent stay in the message history." />
    </>
  )
}

/* ------------------------------------------------------------------ templates */
const PLACEHOLDERS = ['tenant_name', 'room_number', 'pg_name', 'pg_phone', 'upi_id', 'rent_amount', 'due_date', 'month', 'promised_date', 'max_promise_date']
type TplDraft = Omit<MessageTemplate, 'id' | 'is_system' | 'updated_at'> & { id?: number; is_system?: boolean }

function Templates() {
  const notify = useNotify()
  const list = useQuery({ queryKey: ['templates'], queryFn: () => api<Paginated<MessageTemplate>>('/templates/', { params: { page_size: 200 } }) })
  const [selected, setSelected] = useState<number | 'new' | null>(null)
  const [d, setD] = useState<TplDraft | null>(null)
  const [preview, setPreview] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const bodyRef = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    if (!list.data) return
    if (selected === null && list.data.results.length) setSelected(list.data.results[0].id)
  }, [list.data, selected])
  useEffect(() => {
    if (selected === 'new') setD({ key: '', name: '', body: '', options: [], meta_template_name: '', meta_template_language: 'en' })
    else if (selected !== null) { const t = list.data?.results.find((x) => x.id === selected); if (t) setD({ ...t }) }
  }, [selected, list.data])

  // Live preview, debounced.
  useEffect(() => {
    if (!d) return
    const h = setTimeout(() => {
      api<{ text: string }>('/templates/preview/', { method: 'POST', body: { body: d.body, options: d.options } })
        .then((r) => setPreview(r.text)).catch((e) => setPreview(e instanceof Error ? e.message : ''))
    }, 300)
    return () => clearTimeout(h)
  }, [d?.body, d?.options]) // eslint-disable-line react-hooks/exhaustive-deps

  const save = useMutation({
    mutationFn: (t: TplDraft) => api<MessageTemplate>(t.id ? `/templates/${t.id}/` : '/templates/', { method: t.id ? 'PATCH' : 'POST', body: t }),
    onSuccess: (t) => { notify.ok('Template saved.'); setSelected(t.id) },
    onError: notify.fail,
  })
  const remove = useMutation({
    mutationFn: (id: number) => api(`/templates/${id}/`, { method: 'DELETE' }),
    onSuccess: () => { notify.ok('Template deleted.'); setConfirmDelete(false); setSelected(null) },
    onError: (e) => { notify.fail(e); setConfirmDelete(false) },
  })

  const insert = (ph: string) => {
    if (!d) return
    const el = bodyRef.current
    const token = `{${ph}}`
    const start = el?.selectionStart ?? d.body.length
    const end = el?.selectionEnd ?? d.body.length
    setD({ ...d, body: d.body.slice(0, start) + token + d.body.slice(end) })
    requestAnimationFrame(() => { el?.focus(); el?.setSelectionRange(start + token.length, start + token.length) })
  }
  const setOption = (i: number, patch: Partial<TemplateOption>) =>
    d && setD({ ...d, options: d.options.map((o, j) => (j === i ? { ...o, ...patch } : o)) })

  if (list.isLoading) return <Skeleton rows={6} />
  if (list.error) return <ErrorNote error={list.error} />

  return (
    <div className="grid gap-6 lg:grid-cols-[260px_1fr]">
      <Card flush title="Templates" actions={<button className="cs-btn cs-btn-sm" onClick={() => setSelected('new')}><Plus size={14} /> New</button>}>
        <ul className="p-2">
          {list.data!.results.map((t) => (
            <li key={t.id}>
              <button className={`cs-nav-link w-full text-left ${selected === t.id ? 'active' : ''}`} onClick={() => setSelected(t.id)}>
                <span className="flex-1 truncate">{t.name}</span>{t.is_system && <span className="cs-caption">system</span>}
              </button>
            </li>
          ))}
        </ul>
      </Card>

      {d && (
        <form onSubmit={(e) => { e.preventDefault(); save.mutate(d) }} className="space-y-6">
          <Card title={d.id ? d.name : 'New template'}
            actions={d.id && !d.is_system ? <button type="button" className="cs-btn cs-btn-sm cs-btn-danger" onClick={() => setConfirmDelete(true)}><Trash2 size={14} /> Delete</button> : null}>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Name" htmlFor="tpl-name"><input id="tpl-name" className="cs-input" required value={d.name} onChange={(e) => setD({ ...d, name: e.target.value })} /></Field>
              <Field label="Key" htmlFor="tpl-key" help={d.is_system ? 'Used by the system; can’t be renamed.' : 'Lowercase letters, numbers and _ only.'}>
                <input id="tpl-key" className="cs-input" required pattern="[a-z0-9_-]+" disabled={d.is_system} value={d.key} onChange={(e) => setD({ ...d, key: e.target.value })} />
              </Field>
            </div>
            <div className="mt-4 grid gap-6 xl:grid-cols-2">
              <div>
                <Field label="Message" htmlFor="tpl-body">
                  <textarea id="tpl-body" ref={bodyRef} className="cs-input min-h-56" required value={d.body} onChange={(e) => setD({ ...d, body: e.target.value })} />
                </Field>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {PLACEHOLDERS.map((p) => <button type="button" key={p} className="cs-btn cs-btn-sm" onClick={() => insert(p)}>{`{${p}}`}</button>)}
                </div>
              </div>
              <div>
                <span className="cs-label">Preview (sample tenant)</span>
                <pre className="cs-msg cs-chat min-h-56">{preview}</pre>
              </div>
            </div>
          </Card>

          <Card title="Reply options" actions={<button type="button" className="cs-btn cs-btn-sm" onClick={() => setD({ ...d, options: [...d.options, { id: '', title: '' }] })}><Plus size={14} /> Option</button>}>
            <p className="cs-muted mb-3">Shown as numbered choices now, and as tap buttons on the Meta API later. Keep the ids <code>PAID</code> and <code>MORE_TIME</code>: replies are matched on them.</p>
            {!d.options.length ? <p className="cs-caption">No options. This template is plain text.</p> : (
              <div className="space-y-2">
                {d.options.map((o, i) => (
                  <div key={i} className="grid grid-cols-[2rem_1fr_1.6fr_auto] items-center gap-2">
                    <span className="cs-muted cs-num">{i + 1}.</span>
                    <input className="cs-input" aria-label={`Option ${i + 1} id`} placeholder="ID, e.g. PAID" value={o.id} onChange={(e) => setOption(i, { id: e.target.value.toUpperCase() })} />
                    <input className="cs-input" aria-label={`Option ${i + 1} title`} placeholder="Title, e.g. Already Paid" value={o.title} onChange={(e) => setOption(i, { title: e.target.value })} />
                    <button type="button" className="cs-btn cs-icon-btn cs-btn-danger" aria-label={`Remove option ${i + 1}`} onClick={() => setD({ ...d, options: d.options.filter((_, j) => j !== i) })}><Trash2 size={14} /></button>
                  </div>
                ))}
              </div>
            )}
          </Card>

          <Card title="Meta Cloud API (for later)">
            <p className="cs-muted mb-3">Once you move to the official API, reminders need a template approved by Meta. Enter its name here.</p>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Approved template name" htmlFor="mt-name"><input id="mt-name" className="cs-input" value={d.meta_template_name} onChange={(e) => setD({ ...d, meta_template_name: e.target.value })} /></Field>
              <Field label="Language" htmlFor="mt-lang"><input id="mt-lang" className="cs-input" value={d.meta_template_language} onChange={(e) => setD({ ...d, meta_template_language: e.target.value })} /></Field>
            </div>
          </Card>

          <button className="cs-btn cs-btn-primary" disabled={save.isPending}>Save template</button>
        </form>
      )}
      <ConfirmDialog open={confirmDelete} onClose={() => setConfirmDelete(false)} danger busy={remove.isPending}
        title={`Delete "${d?.name}"?`} confirmLabel="Delete" onConfirm={() => d?.id && remove.mutate(d.id)}
        message="You can't delete a template that a reminder step still uses." />
    </div>
  )
}
