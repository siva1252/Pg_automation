import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'

import { useNotify } from '@/components/toast'
import { Check, Field, Modal } from '@/components/ui'
import { api, ApiError } from '@/lib/api'
import { today } from '@/lib/format'
import type { Paginated, Room, Tenant } from '@/lib/types'

type Draft = Pick<Tenant, 'name' | 'phone' | 'email' | 'monthly_rent' | 'due_day' | 'joined_on' | 'is_active'
  | 'whatsapp_consent' | 'automation_enabled' | 'excluded_from_reminders'> & { room: number | '' }

const EMPTY: Draft = {
  name: '', phone: '', email: '', room: '', monthly_rent: '', due_day: 5, joined_on: today(), is_active: true,
  whatsapp_consent: false, automation_enabled: true, excluded_from_reminders: false,
}

export function TenantForm({ tenant, onClose, onSaved }: { tenant?: Tenant; onClose: () => void; onSaved?: (t: Tenant) => void }) {
  const notify = useNotify()
  const rooms = useQuery({ queryKey: ['rooms'], queryFn: () => api<Paginated<Room>>('/rooms/', { params: { page_size: 500 } }) })
  const [d, setD] = useState<Draft>(EMPTY)
  const [errors, setErrors] = useState<Record<string, string>>({})
  useEffect(() => {
    if (tenant) {
      const { name, phone, email, room, monthly_rent, due_day, joined_on, is_active, whatsapp_consent, automation_enabled, excluded_from_reminders } = tenant
      setD({ name, phone, email, room, monthly_rent, due_day, joined_on, is_active, whatsapp_consent, automation_enabled, excluded_from_reminders })
    }
  }, [tenant])

  const save = useMutation({
    mutationFn: () => api<Tenant>(tenant ? `/tenants/${tenant.id}/` : '/tenants/', { method: tenant ? 'PATCH' : 'POST', body: d }),
    onSuccess: (t) => {
      notify.ok(tenant ? `Saved ${t.name}.` : `Added ${t.name}. This month's rent record was created.`)
      onSaved?.(t)
      onClose()
    },
    onError: (e) => {
      if (e instanceof ApiError && e.data && typeof e.data === 'object') {
        setErrors(Object.fromEntries(Object.entries(e.data as Record<string, string[]>).map(([k, v]) => [k, Array.isArray(v) ? v.join(' ') : String(v)])))
      }
      notify.fail(e)
    },
  })
  const up = <K extends keyof Draft>(k: K, v: Draft[K]) => setD((x) => ({ ...x, [k]: v }))
  const submit = (e: FormEvent) => { e.preventDefault(); setErrors({}); save.mutate() }
  const noRooms = rooms.data && rooms.data.results.length === 0

  return (
    <Modal open onClose={onClose} width={640} title={tenant ? `Edit ${tenant.name}` : 'Add tenant'}
      footer={<>
        <button className="cs-btn" onClick={onClose}>Cancel</button>
        <button className="cs-btn cs-btn-primary" form="tenant-form" disabled={save.isPending || !!noRooms}>{save.isPending ? 'Saving…' : 'Save'}</button>
      </>}>
      {noRooms ? (
        <p className="cs-callout">Add a room first. <Link to="/rooms">Go to Rooms</Link></p>
      ) : (
        <form id="tenant-form" onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
          <Field label="Full name" htmlFor="t-name" error={errors.name}>
            <input id="t-name" className="cs-input" required value={d.name} onChange={(e) => up('name', e.target.value)} />
          </Field>
          <Field label="WhatsApp number" htmlFor="t-phone" error={errors.phone} help="10 digits, or with country code.">
            <input id="t-phone" className="cs-input" type="tel" required value={d.phone} onChange={(e) => up('phone', e.target.value)} />
          </Field>
          <Field label="Room" htmlFor="t-room" error={errors.room}>
            <select id="t-room" className="cs-input" required value={d.room} onChange={(e) => up('room', e.target.value ? Number(e.target.value) : '')}>
              <option value="">Select a room</option>
              {rooms.data?.results.map((r) => {
                const full = r.occupants >= r.capacity && r.id !== tenant?.room
                return <option key={r.id} value={r.id} disabled={full}>Room {r.number} · {r.occupants}/{r.capacity} beds{full ? ' (full)' : ''}</option>
              })}
            </select>
          </Field>
          <Field label="Email (optional)" htmlFor="t-email" error={errors.email}>
            <input id="t-email" className="cs-input" type="email" value={d.email} onChange={(e) => up('email', e.target.value)} />
          </Field>
          <Field label="Monthly rent (₹)" htmlFor="t-rent" error={errors.monthly_rent}>
            <input id="t-rent" className="cs-input" type="number" min="0" step="1" required value={d.monthly_rent} onChange={(e) => up('monthly_rent', e.target.value)} />
          </Field>
          <Field label="Rent due day" htmlFor="t-due" error={errors.due_day} help="Day of the month, 1 to 28.">
            <input id="t-due" className="cs-input" type="number" min="1" max="28" required value={d.due_day} onChange={(e) => up('due_day', Number(e.target.value))} />
          </Field>
          <Field label="Joined on" htmlFor="t-joined" error={errors.joined_on}>
            <input id="t-joined" className="cs-input" type="date" value={d.joined_on} onChange={(e) => up('joined_on', e.target.value)} />
          </Field>
          <div className="space-y-3 border-t border-cs-border pt-4 sm:col-span-2">
            <Check label="Tenant agreed to WhatsApp messages" checked={d.whatsapp_consent} onChange={(v) => up('whatsapp_consent', v)}
              help="Required for any reminder or manual message. Tenants can opt out by replying STOP." />
            <Check label="Automatic reminders" checked={d.automation_enabled} onChange={(v) => up('automation_enabled', v)}
              help="Turn off to stop reminders for this tenant only." />
            <Check label="Exclude from reminders" checked={d.excluded_from_reminders} onChange={(v) => up('excluded_from_reminders', v)}
              help="For example, pays in advance or asked not to be contacted." />
            {tenant && <Check label="Still living here" checked={d.is_active} onChange={(v) => up('is_active', v)}
              help="Untick when the tenant moves out. History is kept; no new rent or messages." />}
          </div>
        </form>
      )}
    </Modal>
  )
}
