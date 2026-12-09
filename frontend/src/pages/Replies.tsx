import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'

import { InboundBadge } from '@/components/StatusBadges'
import { Card, Empty, ErrorNote, PageHeader, Pagination, Skeleton, Tabs } from '@/components/ui'
import { api } from '@/lib/api'
import { dateTime, INTENT_LABEL, phone } from '@/lib/format'
import type { InboundMessage, Paginated } from '@/lib/types'

export default function Replies() {
  const [sp, setSp] = useSearchParams()
  const status = sp.get('status') ?? ''
  const page = Number(sp.get('page') ?? 1)
  const list = useQuery({
    queryKey: ['inbound', status, page],
    queryFn: () => api<Paginated<InboundMessage>>('/messages/inbound/', { params: { status, page } }),
    placeholderData: keepPreviousData,
    refetchInterval: 10_000,
  })

  return (
    <>
      <PageHeader title="Replies" description="Messages tenants sent, and what the system did with each one." />
      <Card flush>
        <div className="px-4 pt-2">
          <Tabs value={status} onChange={(v) => setSp(v ? { status: v } : {}, { replace: true })}
            items={[{ value: '', label: 'All' }, { value: 'PROCESSED', label: 'Handled' }, { value: 'UNKNOWN_SENDER', label: 'Unknown sender' }, { value: 'FAILED', label: 'Failed' }]} />
        </div>
        {list.isLoading ? <Skeleton /> : list.error ? <div className="p-4"><ErrorNote error={list.error} /></div> :
          !list.data?.results.length ? <Empty title="No replies yet">Tenant replies to reminders show up here.</Empty> : (
            <>
              <div className="overflow-x-auto">
                <table className="cs-table">
                  <thead><tr><th>Received</th><th>From</th><th>Message</th><th>Understood as</th><th>Result</th></tr></thead>
                  <tbody>
                    {list.data.results.map((m) => (
                      <tr key={m.id}>
                        <td className="whitespace-nowrap">{dateTime(m.received_at)}</td>
                        <td className="whitespace-nowrap">
                          {m.tenant_name ? <span className="font-semibold">{m.tenant_name}</span> : <span className="cs-muted">Unknown {m.push_name}</span>}
                          <div className="cs-caption">{m.from_phone ? phone(m.from_phone) : m.sender_id}</div>
                        </td>
                        <td className="max-w-xs"><p className="cs-chat whitespace-pre-wrap">{m.text}</p></td>
                        <td>{INTENT_LABEL[m.intent] ?? (m.intent || '-')}</td>
                        <td className="max-w-xs">
                          <InboundBadge status={m.processing_status} />
                          <p className="cs-caption mt-1">{m.processing_note}</p>
                          {m.rent_record && <Link className="cs-caption" to={`/rent/${m.rent_record}`}>Open rent record</Link>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <Pagination page={page} count={list.data.count} onPage={(p) => setSp({ ...(status ? { status } : {}), page: String(p) })} />
            </>
          )}
      </Card>
    </>
  )
}
