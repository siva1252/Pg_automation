import { useMutation, useQuery } from '@tanstack/react-query'
import { BedDouble, Pencil, Plus, Trash2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'

import { useNotify } from '@/components/toast'
import { ConfirmDialog, Empty, ErrorNote, Field, Modal, PageHeader, Skeleton, Tabs } from '@/components/ui'
import { api, ApiError } from '@/lib/api'
import type { Paginated, PG, Room } from '@/lib/types'

type Draft = Pick<Room, 'number' | 'floor' | 'capacity' | 'notes'> & { id?: number }
type Filter = 'all' | 'free' | 'full'

export default function Rooms() {
  const notify = useNotify()
  const pg = useQuery({ queryKey: ['pg'], queryFn: () => api<PG>('/pg/') })
  const rooms = useQuery({ queryKey: ['rooms'], queryFn: () => api<Paginated<Room>>('/rooms/', { params: { page_size: 500 } }) })
  const [draft, setDraft] = useState<Draft | null>(null)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [del, setDel] = useState<Room | null>(null)
  const [filter, setFilter] = useState<Filter>('all')

  const save = useMutation({
    mutationFn: (r: Draft) => api(r.id ? `/rooms/${r.id}/` : '/rooms/', { method: r.id ? 'PATCH' : 'POST', body: r }),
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

  if (rooms.isLoading || pg.isLoading) return <Skeleton rows={8} />
  if (rooms.error) return <ErrorNote error={rooms.error} />
  const p = pg.data!
  const all = rooms.data!.results
  const shown = all.filter((r) => filter === 'all' || (filter === 'free' ? r.occupants < r.capacity : r.occupants >= r.capacity))
  const free = p.bed_count - p.occupied_beds

  return (
    <>
      <PageHeader title="Rooms" description={<>{p.name}{p.address && ` · ${p.address}`} · <Link to="/settings?tab=pg">Edit PG details</Link></>}
        actions={<button className="cs-btn cs-btn-primary" onClick={() => open({ number: '', floor: '', capacity: 2, notes: '' })}><Plus size={16} /> Add room</button>} />

      <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4">
        {[['Rooms', p.room_count], ['Beds', p.bed_count], ['Occupied', p.occupied_beds], ['Free beds', free]].map(([l, v]) => (
          <div key={l} className="cs-card cs-stat"><p className="cs-caption">{l}</p><p className="cs-kpi mt-1">{v}</p></div>
        ))}
      </div>

      <div className="mb-4">
        <Tabs value={filter} onChange={setFilter} items={[
          { value: 'all', label: `All (${all.length})` },
          { value: 'free', label: `Has free beds (${all.filter((r) => r.occupants < r.capacity).length})` },
          { value: 'full', label: `Full (${all.filter((r) => r.occupants >= r.capacity).length})` }]} />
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
                  <div>
                    <h2 className="cs-h2 flex items-center gap-2"><BedDouble size={16} className="cs-muted" /> Room {r.number}</h2>
                    <p className="cs-caption">{[r.floor && `Floor ${r.floor}`, r.notes].filter(Boolean).join(' · ') || `${r.capacity} bed${r.capacity > 1 ? 's' : ''}`}</p>
                  </div>
                  <div className="flex gap-1">
                    <button className="cs-btn cs-btn-sm cs-icon-btn" aria-label={`Edit room ${r.number}`} onClick={() => open({ id: r.id, number: r.number, floor: r.floor, capacity: r.capacity, notes: r.notes })}><Pencil size={14} /></button>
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
        <Modal open onClose={() => setDraft(null)} title={draft.id ? `Edit room ${draft.number}` : 'Add room'}
          footer={<><button className="cs-btn" onClick={() => setDraft(null)}>Cancel</button><button form="room-form" className="cs-btn cs-btn-primary" disabled={save.isPending}>Save</button></>}>
          <form id="room-form" className="grid gap-4 sm:grid-cols-2" onSubmit={(e: FormEvent) => { e.preventDefault(); save.mutate(draft) }}>
            <Field label="Room number" htmlFor="r-num" error={errors.number}><input id="r-num" className="cs-input" required value={draft.number} onChange={(e) => setDraft({ ...draft, number: e.target.value })} /></Field>
            <Field label="Floor (optional)" htmlFor="r-floor" error={errors.floor}><input id="r-floor" className="cs-input" value={draft.floor} onChange={(e) => setDraft({ ...draft, floor: e.target.value })} /></Field>
            <Field label="Beds" htmlFor="r-cap" error={errors.capacity} help="How many tenants can stay in this room.">
              <input id="r-cap" type="number" min="1" className="cs-input" required value={draft.capacity} onChange={(e) => setDraft({ ...draft, capacity: Number(e.target.value) })} />
            </Field>
            <Field label="Notes (optional)" htmlFor="r-notes" error={errors.notes}><input id="r-notes" className="cs-input" placeholder="e.g. AC, attached bath" maxLength={200} value={draft.notes} onChange={(e) => setDraft({ ...draft, notes: e.target.value })} /></Field>
          </form>
        </Modal>
      )}
      <ConfirmDialog open={!!del} onClose={() => setDel(null)} danger busy={remove.isPending} title={`Delete room ${del?.number}?`}
        confirmLabel="Delete" onConfirm={() => del && remove.mutate(del.id)} message="Only rooms that never had a tenant can be deleted." />
    </>
  )
}
