import { useMutation, useQuery } from '@tanstack/react-query'
import { Bed, BedDouble, Pencil, Plus, Trash2, Users } from 'lucide-react'
import { useState, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { useNotify } from '@/components/toast'
import { Badge, ConfirmDialog, Empty, ErrorNote, Field, Modal, PageHeader, Skeleton, Tabs } from '@/components/ui'
import { api, ApiError } from '@/lib/api'
import { money } from '@/lib/format'
import type { Paginated, PG, Room, RoomType } from '@/lib/types'

type Draft = Pick<Room, 'number' | 'room_type' | 'floor' | 'capacity' | 'notes'> & { id?: number; rent_per_bed: string }
type Filter = 'all' | RoomType | 'free'

const TYPES: Record<RoomType, { label: string; beds: string; help: string; icon: ReactNode }> = {
  SINGLE: { label: 'Single', beds: '1 bed', help: 'One person', icon: <Bed size={20} /> },
  DOUBLE: { label: 'Double', beds: '2 beds', help: 'Two people sharing', icon: <BedDouble size={20} /> },
  HALL: { label: 'Hall', beds: 'Many beds', help: 'Shared hall, you set the beds', icon: <Users size={20} /> },
}
const TYPE_KEYS = Object.keys(TYPES) as RoomType[]
const FIXED: Partial<Record<RoomType, number>> = { SINGLE: 1, DOUBLE: 2 }

export default function Rooms() {
  const notify = useNotify()
  const pg = useQuery({ queryKey: ['pg'], queryFn: () => api<PG>('/pg/') })
  const rooms = useQuery({ queryKey: ['rooms'], queryFn: () => api<Paginated<Room>>('/rooms/', { params: { page_size: 500 } }) })
  const [draft, setDraft] = useState<Draft | null>(null)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [del, setDel] = useState<Room | null>(null)
  const [filter, setFilter] = useState<Filter>('all')

  const save = useMutation({
    mutationFn: (r: Draft) => api(r.id ? `/rooms/${r.id}/` : '/rooms/', {
      method: r.id ? 'PATCH' : 'POST', body: { ...r, rent_per_bed: r.rent_per_bed === '' ? null : r.rent_per_bed },
    }),
    onSuccess: (_, r) => { notify.ok(`Room ${r.number} saved.`); setDraft(null) },
    onError: (e) => {
      if (e instanceof ApiError && e.data && typeof e.data === 'object') {
        setErrors(Object.fromEntries(Object.entries(e.data as Record<string, string[]>).map(([k, v]) => [k, Array.isArray(v) ? v.join(' ') : String(v)])))
      }
      notify.fail(e)
    },
  })
  const remove = useMutation({
    mutationFn: (id: number) => api(`/rooms/${id}/`, { method: 'DELETE' }),
    onSuccess: () => { notify.ok('Room deleted.'); setDel(null) },
    onError: (e) => { notify.fail(e); setDel(null) },
  })
  const open = (d: Draft) => { setErrors({}); setDraft(d) }
  const setType = (t: RoomType) => draft && setDraft({ ...draft, room_type: t, capacity: FIXED[t] ?? Math.max(draft.capacity, 4) })

  if (rooms.isLoading || pg.isLoading) return <Skeleton rows={8} />
  if (rooms.error) return <ErrorNote error={rooms.error} />
  const p = pg.data!
  const all = rooms.data!.results
  const count = (f: Filter) => all.filter((r) => f === 'all' || (f === 'free' ? r.occupants < r.capacity : r.room_type === f)).length
  const shown = all.filter((r) => filter === 'all' || (filter === 'free' ? r.occupants < r.capacity : r.room_type === filter))

  return (
    <>
      <PageHeader title="Rooms" description={<>{p.name}{p.address && ` · ${p.address}`} · <Link to="/settings?tab=pg">Edit PG details</Link></>}
        actions={<button className="cs-btn cs-btn-primary" onClick={() => open({ number: '', room_type: 'DOUBLE', floor: '', capacity: 2, rent_per_bed: '', notes: '' })}>
          <Plus size={16} /> Add room</button>} />

      <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4">
        {[['Rooms', p.room_count], ['Beds', p.bed_count], ['Occupied', p.occupied_beds], ['Free beds', p.bed_count - p.occupied_beds]].map(([l, v]) => (
          <div key={l} className="cs-card cs-stat"><p className="cs-caption">{l}</p><p className="cs-kpi mt-1">{v}</p></div>
        ))}
      </div>

      <div className="mb-4">
        <Tabs value={filter} onChange={setFilter} items={[
          { value: 'all', label: `All (${count('all')})` },
          ...TYPE_KEYS.map((t) => ({ value: t as Filter, label: `${TYPES[t].label} (${count(t)})` })),
          { value: 'free', label: `Has free beds (${count('free')})` }]} />
      </div>

      {!shown.length ? (
        <div className="cs-card"><Empty title={all.length ? 'No rooms match' : 'No rooms yet'}>{!all.length && 'Add your rooms, then add tenants to them.'}</Empty></div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {shown.map((r) => {
            const full = r.occupants >= r.capacity
            return (
              <section key={r.id} className="cs-card cs-card-body flex flex-col gap-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-start gap-3">
                    <span className="cs-icon-chip cs-icon-chip-accent" aria-hidden>{TYPES[r.room_type].icon}</span>
                    <div>
                      <h2 className="cs-h2 flex flex-wrap items-center gap-2">Room {r.number} <Badge>{r.room_type_label}</Badge></h2>
                      <p className="cs-caption">
                        {[`${r.capacity} bed${r.capacity > 1 ? 's' : ''}`, r.floor && `Floor ${r.floor}`, r.rent_per_bed && `${money(r.rent_per_bed)} / bed`].filter(Boolean).join(' · ')}
                      </p>
                      {r.notes && <p className="cs-caption">{r.notes}</p>}
                    </div>
                  </div>
                  <div className="flex gap-1">
                    <button className="cs-btn cs-btn-sm cs-icon-btn" aria-label={`Edit room ${r.number}`}
                      onClick={() => open({ id: r.id, number: r.number, room_type: r.room_type, floor: r.floor, capacity: r.capacity, rent_per_bed: r.rent_per_bed ?? '', notes: r.notes })}>
                      <Pencil size={14} /></button>
                    <button className="cs-btn cs-btn-sm cs-icon-btn cs-btn-danger" aria-label={`Delete room ${r.number}`} onClick={() => setDel(r)}><Trash2 size={14} /></button>
                  </div>
                </div>
                <div>
                  <div className="mb-1 flex justify-between"><span className="cs-caption">{r.occupants} of {r.capacity} beds taken</span><span className={`cs-caption ${full ? 'text-cs-warning' : ''}`}>{full ? 'Full' : `${r.capacity - r.occupants} free`}</span></div>
                  <div className={`cs-meter ${full ? 'cs-meter-full' : ''}`}><span style={{ width: `${Math.min(100, (r.occupants / r.capacity) * 100)}%` }} /></div>
                </div>
                <ul className="space-y-1">
                  {r.tenants.length ? r.tenants.map((t) => <li key={t.id}><Link to={`/tenants/${t.id}`}>{t.name}</Link></li>)
                    : <li className="cs-caption">Empty</li>}
                </ul>
              </section>
            )
          })}
        </div>
      )}

      {draft && (
        <Modal open onClose={() => setDraft(null)} title={draft.id ? `Edit room ${draft.number}` : 'Add room'} width={560}
          footer={<><button className="cs-btn" onClick={() => setDraft(null)}>Cancel</button><button form="room-form" className="cs-btn cs-btn-primary" disabled={save.isPending}>Save</button></>}>
          <form id="room-form" className="grid gap-4 sm:grid-cols-2" onSubmit={(e: FormEvent) => { e.preventDefault(); save.mutate(draft) }}>
            <div className="sm:col-span-2">
              <span className="cs-label">Room type</span>
              <div className="grid gap-2 sm:grid-cols-3" role="radiogroup" aria-label="Room type">
                {TYPE_KEYS.map((t) => (
                  <label key={t} className="cs-choice" data-checked={draft.room_type === t}>
                    <input type="radio" name="room-type" checked={draft.room_type === t} onChange={() => setType(t)} />
                    <span>
                      <span className="block font-semibold">{TYPES[t].label}</span>
                      <span className="cs-caption block">{TYPES[t].beds} · {TYPES[t].help}</span>
                    </span>
                  </label>
                ))}
              </div>
              {errors.room_type && <p className="cs-error">{errors.room_type}</p>}
            </div>
            <Field label="Room number" htmlFor="r-num" error={errors.number}><input id="r-num" className="cs-input" required value={draft.number} onChange={(e) => setDraft({ ...draft, number: e.target.value })} /></Field>
            {draft.room_type === 'HALL' ? (
              <Field label="Beds in the hall" htmlFor="r-cap" error={errors.capacity} help="How many tenants can stay here.">
                <input id="r-cap" type="number" min="2" className="cs-input" required value={draft.capacity} onChange={(e) => setDraft({ ...draft, capacity: Number(e.target.value) })} />
              </Field>
            ) : (
              <Field label="Beds" htmlFor="r-cap-fixed" help={`A ${TYPES[draft.room_type].label.toLowerCase()} room always has ${TYPES[draft.room_type].beds}.`}>
                <input id="r-cap-fixed" className="cs-input" disabled value={FIXED[draft.room_type]} />
              </Field>
            )}
            <Field label="Rent per bed, per month (₹)" htmlFor="r-rent" error={errors.rent_per_bed} help="Optional. Filled in for new tenants of this room.">
              <input id="r-rent" type="number" min="0" step="1" className="cs-input" placeholder="e.g. 7000" value={draft.rent_per_bed} onChange={(e) => setDraft({ ...draft, rent_per_bed: e.target.value })} />
            </Field>
            <Field label="Floor (optional)" htmlFor="r-floor" error={errors.floor}><input id="r-floor" className="cs-input" value={draft.floor} onChange={(e) => setDraft({ ...draft, floor: e.target.value })} /></Field>
            <div className="sm:col-span-2">
              <Field label="Notes (optional)" htmlFor="r-notes" error={errors.notes}><input id="r-notes" className="cs-input" placeholder="e.g. AC, attached bath" maxLength={200} value={draft.notes} onChange={(e) => setDraft({ ...draft, notes: e.target.value })} /></Field>
            </div>
          </form>
        </Modal>
      )}
      <ConfirmDialog open={!!del} onClose={() => setDel(null)} danger busy={remove.isPending} title={`Delete room ${del?.number}?`}
        confirmLabel="Delete" onConfirm={() => del && remove.mutate(del.id)} message="Only rooms that never had a tenant can be deleted." />
    </>
  )
}
