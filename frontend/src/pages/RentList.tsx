import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query'
import { Search } from 'lucide-react'
import { useNavigate, useSearchParams } from 'react-router-dom'

import { PaidLine, RentActions } from '@/components/RentActions'
import { RentBadge } from '@/components/StatusBadges'
import { useNotify } from '@/components/toast'
import { Card, Empty, ErrorNote, PageHeader, Pagination, Skeleton, Tabs } from '@/components/ui'
import { api } from '@/lib/api'
import { date, money, monthLabel } from '@/lib/format'
import type { Paginated, RentCounts, RentRecord } from '@/lib/types'

const TABS = [
  { value: 'TENANT_CLAIMS_PAID', label: 'Says paid · check' },
  { value: 'PAYMENT_PROMISED', label: 'Will pay later' },
  { value: 'PENDING', label: 'Not paid yet' },
  { value: 'NO_RESPONSE', label: 'No reply' },
  { value: 'PAID', label: 'Paid' },
  { value: 'ALL', label: 'All' },
] as const
type TabValue = (typeof TABS)[number]['value']

export default function RentList() {
  const navigate = useNavigate()
  const notify = useNotify()
  const [sp, setSp] = useSearchParams()
  const status = (sp.get('status') as TabValue) || 'TENANT_CLAIMS_PAID'
  const month = sp.get('month') ?? ''
  const q = sp.get('q') ?? ''
  const page = Number(sp.get('page') ?? 1)

  const set = (patch: Record<string, string>) => {
    const next = new URLSearchParams(sp)
    for (const [k, v] of Object.entries(patch)) (v ? next.set(k, v) : next.delete(k))
    if (!('page' in patch)) next.delete('page')
    setSp(next, { replace: true })
  }

  const list = useQuery({
    queryKey: ['rent', status, month, q, page],
    queryFn: () => api<Paginated<RentRecord>>('/rent/', { params: { status, month, q, page } }),
    placeholderData: keepPreviousData,
  })
  const counts = useQuery({
    queryKey: ['rent', 'counts', month, q],
    queryFn: () => api<RentCounts>('/rent/counts/', { params: { month, q } }),
  })
  const generate = useMutation({
    mutationFn: () => api<{ created: number }>('/rent/generate-month/', { method: 'POST' }),
    onSuccess: (r) => notify.ok(r.created ? `Created ${r.created} rent record(s) for this month.` : 'All active tenants already have this month\'s record.'),
    onError: notify.fail,
  })

  return (
    <>
      <PageHeader title="Rent" description="Every tenant's rent by month. Record payments and follow up on what's unpaid."
        actions={<button className="cs-btn" disabled={generate.isPending} onClick={() => generate.mutate()}>Create this month's records</button>} />

      <Card flush>
        <div className="px-4 pt-2"><Tabs value={status} onChange={(v) => set({ status: v })}
          items={TABS.map((t) => ({ value: t.value, label: <>{t.label}<span className="cs-caption">{counts.data?.[t.value] ?? 0}</span></> }))} /></div>
        <div className="flex flex-wrap items-end gap-3 px-4 py-4">
          <div className="relative min-w-56 flex-1">
            <Search size={16} className="cs-muted pointer-events-none absolute top-2.5 left-3" aria-hidden />
            <input className="cs-input pl-9" placeholder="Search tenant or phone" aria-label="Search" defaultValue={q}
              onKeyDown={(e) => e.key === 'Enter' && set({ q: (e.target as HTMLInputElement).value })}
              onBlur={(e) => e.target.value !== q && set({ q: e.target.value })} />
          </div>
          <input type="month" className="cs-input w-44" aria-label="Month" value={month} onChange={(e) => set({ month: e.target.value })} />
          {(month || q) && <button className="cs-btn" onClick={() => set({ month: '', q: '' })}>Clear</button>}
        </div>

        {list.isLoading ? <Skeleton /> : list.error ? <div className="p-4"><ErrorNote error={list.error} /></div> :
          !list.data?.results.length ? <Empty title="No rent records here">Try another tab or month.</Empty> : (
            <>
              <div className="overflow-x-auto">
                <table className="cs-table">
                  <thead><tr><th>Tenant</th><th>Month</th><th>Amount</th><th>Due</th><th>Status</th><th className="w-40" /></tr></thead>
                  <tbody>
                    {list.data.results.map((r) => (
                      <tr key={r.id} className="cs-row-link" onClick={() => navigate(`/rent/${r.id}`)}>
                        <td><span className="font-semibold">{r.tenant.name}</span><div className="cs-caption">{r.tenant.room_label}</div></td>
                        <td>{monthLabel(r.period)}</td>
                        <td className="cs-num">{money(r.amount)}</td>
                        <td className="cs-num">{date(r.due_date)}</td>
                        <td>
                          <RentBadge status={r.status} />
                          <div className="mt-1">{r.status === 'PAID' ? <PaidLine record={r} /> : r.status === 'PAYMENT_PROMISED' ? <span className="cs-caption">by {date(r.promised_date)}</span> : null}</div>
                        </td>
                        <td><RentActions record={r} compact /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <Pagination page={page} count={list.data.count} onPage={(p) => set({ page: String(p) })} />
            </>
          )}
      </Card>
    </>
  )
}
