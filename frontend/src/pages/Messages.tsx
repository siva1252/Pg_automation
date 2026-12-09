import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'

import { OutboundBadge } from '@/components/StatusBadges'
import { useNotify } from '@/components/toast'
import { Card, Empty, ErrorNote, PageHeader, Pagination, Skeleton, Tabs } from '@/components/ui'
import { api } from '@/lib/api'
import { dateTime, phone } from '@/lib/format'
import type { OutboundMessage, Paginated } from '@/lib/types'

const TABS = [
  { value: '', label: 'All' },
  { value: 'UNCERTAIN', label: 'Needs review' },
  { value: 'FAILED', label: 'Failed' },
  { value: 'PENDING', label: 'Queued' },
  { value: 'SENT', label: 'Sent' },
  { value: 'DELIVERED', label: 'Delivered' },
  { value: 'READ', label: 'Read' },
  { value: 'SKIPPED', label: 'Skipped' },
  { value: 'CANCELLED', label: 'Cancelled' },
]

export default function Messages() {
  const notify = useNotify()
  const [sp, setSp] = useSearchParams()
  const status = sp.get('status') ?? ''
  const page = Number(sp.get('page') ?? 1)
  const list = useQuery({
    queryKey: ['outbound', status, page],
    queryFn: () => api<Paginated<OutboundMessage>>('/messages/outbound/', { params: { status, page } }),
    placeholderData: keepPreviousData,
    refetchInterval: 10_000,
  })
  const act = useMutation({
    mutationFn: ({ id, action }: { id: number; action: 'mark-sent' | 'resend' }) => api(`/messages/outbound/${id}/${action}/`, { method: 'POST' }),
    onSuccess: (_, v) => notify.ok(v.action === 'resend' ? 'Queued again. Rules are checked again before it is sent.' : 'Marked as sent.'),
    onError: notify.fail,
  })

  return (
    <>
      <PageHeader title="Messages" description="Everything sent, or waiting to be sent, on WhatsApp." />
      <p className="cs-callout cs-callout-info mb-6">
        <strong>Sent</strong> means WhatsApp's server accepted the message. <strong>Delivered</strong> and <strong>Read</strong> appear only when the
        phone confirms. <strong>Needs review</strong> messages are never retried automatically, because a retry could send a duplicate. Check the chat on the phone, then mark it sent or resend it.
      </p>
      <Card flush>
        <div className="px-4 pt-2">
          <Tabs value={status} onChange={(v) => setSp(v ? { status: v } : {}, { replace: true })} items={TABS} />
        </div>
        {list.isLoading ? <Skeleton /> : list.error ? <div className="p-4"><ErrorNote error={list.error} /></div> :
          !list.data?.results.length ? <Empty title="No messages here" /> : (
            <>
              <div className="overflow-x-auto">
                <table className="cs-table">
                  <thead><tr><th>#</th><th>When</th><th>Type</th><th>To</th><th>Message</th><th>Status</th><th /></tr></thead>
                  <tbody>
                    {list.data.results.map((m) => (
                      <tr key={m.id}>
                        <td className="cs-num cs-muted">{m.id}</td>
                        <td className="whitespace-nowrap">{dateTime(m.created_at)}{m.sent_at && <div className="cs-caption">sent {dateTime(m.sent_at)}</div>}</td>
                        <td className="whitespace-nowrap">{m.type_label}</td>
                        <td className="whitespace-nowrap">
                          {m.rent_record ? <Link to={`/rent/${m.rent_record}`}>{m.tenant_name}</Link> : m.tenant_name || phone(m.to_phone)}
                        </td>
                        <td className="max-w-sm">
                          <p className="line-clamp-3 whitespace-pre-wrap">{m.body || <span className="cs-muted">(written when sent)</span>}</p>
                          {m.failure_reason && <p className="cs-error">{m.failure_reason}</p>}
                          {m.retry_count > 0 && <p className="cs-caption">Retries: {m.retry_count}</p>}
                        </td>
                        <td><OutboundBadge status={m.status} /></td>
                        <td>
                          <div className="flex gap-2">
                            {m.status === 'UNCERTAIN' && <button className="cs-btn cs-btn-sm" disabled={act.isPending} onClick={() => act.mutate({ id: m.id, action: 'mark-sent' })}>Mark sent</button>}
                            {['UNCERTAIN', 'FAILED', 'SKIPPED'].includes(m.status) && <button className="cs-btn cs-btn-sm" disabled={act.isPending} onClick={() => act.mutate({ id: m.id, action: 'resend' })}>Resend</button>}
                          </div>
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
