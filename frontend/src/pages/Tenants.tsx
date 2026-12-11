import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { CheckCircle2, Plus, Search } from 'lucide-react'
import { useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'

import { RecordPaymentDialog } from '@/components/RentActions'
import { RentBadge } from '@/components/StatusBadges'
import { TenantForm } from '@/components/TenantForm'
import { MessagesBadge, TenantActionsMenu } from '@/components/TenantMessages'
import { Badge, Card, Empty, ErrorNote, PageHeader, Pagination, Skeleton, Tabs } from '@/components/ui'
import { api } from '@/lib/api'
import { initials, money, phone, RENT_STATUS } from '@/lib/format'
import type { Paginated, RentRecord, RentStatus, Tenant } from '@/lib/types'

export default function Tenants() {
  const navigate = useNavigate()
  const [sp, setSp] = useSearchParams()
  const active = sp.get('active') ?? 'true'
  const status = sp.get('status') ?? ''
  const q = sp.get('q') ?? ''
  const page = Number(sp.get('page') ?? 1)
  const [creating, setCreating] = useState(false)
  const [payFor, setPayFor] = useState<number | null>(null)

  const list = useQuery({
    queryKey: ['tenants', active, status, q, page],
    queryFn: () => api<Paginated<Tenant>>('/tenants/', { params: { active: active === 'all' ? '' : active, status, q, page } }),
    placeholderData: keepPreviousData,
  })
  const payRecord = useQuery({ queryKey: ['rent', payFor], queryFn: () => api<RentRecord>(`/rent/${payFor}/`), enabled: payFor !== null })

  const set = (k: string, v: string) => {
    const next = new URLSearchParams(sp)
    if (v) next.set(k, v); else next.delete(k)
    next.delete('page')
    setSp(next, { replace: true })
  }

  return (
    <>
      <PageHeader title="Tenants" description="Everyone staying at the PG, and where their rent stands this month."
        actions={<button className="cs-btn cs-btn-primary" onClick={() => setCreating(true)}><Plus size={16} /> Add tenant</button>} />
      <Card flush>
        <div className="px-4 pt-2">
          <Tabs value={active} onChange={(v) => set('active', v)}
            items={[{ value: 'true', label: 'Staying' }, { value: 'false', label: 'Moved out' }, { value: 'all', label: 'All' }]} />
        </div>
        <div className="flex flex-wrap items-end gap-3 px-4 py-4">
          <div className="relative min-w-56 flex-1">
            <Search size={16} className="cs-muted pointer-events-none absolute top-2.5 left-3" aria-hidden />
            <input className="cs-input pl-9" placeholder="Search name, phone or room" aria-label="Search" defaultValue={q}
              onKeyDown={(e) => e.key === 'Enter' && set('q', (e.target as HTMLInputElement).value)}
              onBlur={(e) => e.target.value !== q && set('q', e.target.value)} />
          </div>
          <select className="cs-input w-52" aria-label="This month's rent" value={status} onChange={(e) => set('status', e.target.value)}>
            <option value="">This month: any status</option>
            {(Object.keys(RENT_STATUS) as RentStatus[]).map((k) => <option key={k} value={k}>This month: {RENT_STATUS[k].label}</option>)}
          </select>
        </div>
        {list.isLoading ? <Skeleton /> : list.error ? <div className="p-4"><ErrorNote error={list.error} /></div> :
          !list.data?.results.length ? <Empty title="No tenants found">{q || status ? 'Try clearing the filters.' : 'Add a tenant to start tracking rent.'}</Empty> : (
            <>
              <div className="overflow-x-auto">
                <table className="cs-table">
                  <thead><tr><th>Tenant</th><th>Room</th><th>Rent</th><th>This month</th><th>Messages</th><th className="w-56" /></tr></thead>
                  <tbody>
                    {list.data.results.map((t) => {
                      const open = t.current_record && t.current_status && t.current_status !== 'PAID'
                      return (
                        <tr key={t.id} className="cs-row-link" onClick={() => navigate(`/tenants/${t.id}`)}>
                          <td>
                            <div className="flex items-center gap-3">
                              <span className="cs-avatar" aria-hidden>{initials(t.name)}</span>
                              <div>
                                <span className="font-semibold">{t.name}</span>{!t.is_active && <> <Badge>Moved out</Badge></>}
                                <div className="cs-caption cs-num">{phone(t.phone)}</div>
                              </div>
                            </div>
                          </td>
                          <td>{t.room_label}</td>
                          <td className="cs-num">{money(t.monthly_rent)}<div className="cs-caption">due on day {t.due_day}</div></td>
                          <td>{t.current_status ? <RentBadge status={t.current_status} /> : <span className="cs-caption">No record</span>}</td>
                          <td><MessagesBadge tenant={t} /></td>
                          <td onClick={(e) => e.stopPropagation()}>
                            <div className="flex items-center justify-end gap-2">
                              {open && (
                                <button className="cs-btn cs-btn-sm" onClick={() => setPayFor(t.current_record)}>
                                  <CheckCircle2 size={14} /> {t.current_status === 'TENANT_CLAIMS_PAID' ? 'Verify payment' : 'Record payment'}
                                </button>
                              )}
                              <TenantActionsMenu tenant={t} where="list" />
                            </div>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
              <Pagination page={page} count={list.data.count} onPage={(p) => { const n = new URLSearchParams(sp); n.set('page', String(p)); setSp(n) }} />
            </>
          )}
      </Card>
      {creating && <TenantForm onClose={() => setCreating(false)} onSaved={(t) => navigate(`/tenants/${t.id}`)} />}
      {payFor !== null && payRecord.data && <RecordPaymentDialog record={payRecord.data} onClose={() => setPayFor(null)} />}
    </>
  )
}
