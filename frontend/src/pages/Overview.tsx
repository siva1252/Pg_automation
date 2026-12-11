import { useMutation, useQuery } from '@tanstack/react-query'
import { AlarmClock, BadgeCheck, CalendarClock, Users, Wallet } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'

import { RentActions } from '@/components/RentActions'
import { ConnectionBadge, RentBadge } from '@/components/StatusBadges'
import { Badge, Card, Empty, ErrorNote, PageHeader, Skeleton } from '@/components/ui'
import { api } from '@/lib/api'
import { dateTime, money, monthLabel } from '@/lib/format'
import type { Notification, Overview as OverviewData, Paginated, RentStatus } from '@/lib/types'

const ORDER: RentStatus[] = ['TENANT_CLAIMS_PAID', 'PAYMENT_PROMISED', 'PENDING', 'NO_RESPONSE', 'PAID']

export default function Overview() {
  const navigate = useNavigate()
  const q = useQuery({ queryKey: ['overview'], queryFn: () => api<OverviewData>('/overview/'), refetchInterval: 30_000 })
  const notes = useQuery({
    queryKey: ['notifications', 'unread'],
    queryFn: () => api<Paginated<Notification>>('/notifications/', { params: { unread: 'true', page_size: 15 } }),
  })
  const readAll = useMutation({ mutationFn: () => api('/notifications/mark-all-read/', { method: 'POST' }) })

  if (q.isLoading) return <Skeleton rows={8} />
  if (q.error) return <ErrorNote error={q.error} />
  const d = q.data!
  const monthParam = d.month.slice(0, 7)
  const collectedPct = Number(d.expected_amount) ? Math.round((Number(d.collected_amount) / Number(d.expected_amount)) * 100) : 0

  return (
    <>
      <PageHeader title="Dashboard" description={`${monthLabel(d.month)} · ${d.active_tenants} tenants staying`}
        actions={<Link to="/tenants" className="cs-btn cs-btn-primary hover:no-underline"><Users size={16} /> See tenants</Link>} />

      <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <div className="cs-card cs-tile">
          <span className="cs-icon-chip cs-icon-chip-accent" aria-hidden><Wallet size={22} /></span>
          <div className="min-w-0 flex-1">
            <p className="cs-caption">Collected this month</p>
            <p className="cs-kpi mt-1">{money(d.collected_amount)}</p>
            <div className="cs-meter mt-2" role="progressbar" aria-valuenow={collectedPct} aria-valuemin={0} aria-valuemax={100}>
              <span style={{ width: `${Math.min(collectedPct, 100)}%` }} />
            </div>
            <p className="cs-caption mt-1">{collectedPct}% of {money(d.expected_amount)}</p>
          </div>
        </div>
        <Link to="/rent?status=TENANT_CLAIMS_PAID" className="cs-card cs-tile">
          <span className="cs-icon-chip cs-tone-warning" aria-hidden><BadgeCheck size={22} /></span>
          <div>
            <p className="cs-caption">Payments to verify</p>
            <p className="cs-kpi mt-1">{d.status_counts.TENANT_CLAIMS_PAID}</p>
            <p className="cs-caption mt-1">Tenant says paid</p>
          </div>
        </Link>
        <Link to="/rent?status=PENDING" className="cs-card cs-tile">
          <span className="cs-icon-chip cs-tone-danger" aria-hidden><AlarmClock size={22} /></span>
          <div>
            <p className="cs-caption">Overdue</p>
            <p className="cs-kpi mt-1">{d.overdue}</p>
            <p className="cs-caption mt-1">Past due date</p>
          </div>
        </Link>
        <Link to="/rent?status=PAYMENT_PROMISED" className="cs-card cs-tile">
          <span className="cs-icon-chip cs-tone-info" aria-hidden><CalendarClock size={22} /></span>
          <div>
            <p className="cs-caption">Promises due</p>
            <p className="cs-kpi mt-1">{d.promises_due}</p>
            <p className="cs-caption mt-1">Promised date reached</p>
          </div>
        </Link>
      </div>

      <Card className="mb-6" title="This month by status">
        <div className="flex flex-wrap gap-2">
          {ORDER.map((s) => (
            <Link key={s} to={`/rent?status=${s}&month=${monthParam}`} className="cs-btn hover:no-underline">
              <RentBadge status={s} /> <span className="cs-num font-semibold">{d.status_counts[s]}</span>
            </Link>
          ))}
        </div>
        {d.tenants_without_consent > 0 && (
          <p className="cs-callout mt-4">
            {d.tenants_without_consent} active tenant{d.tenants_without_consent > 1 ? 's have' : ' has'} no WhatsApp consent and
            won't get reminders. <Link to="/tenants">Review tenants</Link>
          </p>
        )}
      </Card>

      <div className="mb-6 grid gap-6 lg:grid-cols-[1.6fr_1fr]">
        <Card title="Payments to verify" flush>
          {d.claims.length === 0 ? <Empty title="Nothing to check right now">When a tenant replies "1" on WhatsApp, they show up here.</Empty> : (
            <table className="cs-table">
              <thead><tr><th>Tenant</th><th>Month</th><th>Amount</th><th className="w-40" /></tr></thead>
              <tbody>
                {d.claims.map((r) => (
                  <tr key={r.id} className="cs-row-link" onClick={() => navigate(`/rent/${r.id}`)}>
                    <td><span className="font-semibold">{r.tenant.name}</span><div className="cs-caption">{r.tenant.room_label}</div></td>
                    <td>{monthLabel(r.period)}</td>
                    <td className="cs-num">{money(r.amount)}</td>
                    <td><RentActions record={r} compact /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>

        <Card title="WhatsApp" actions={<Link to="/whatsapp" className="cs-btn cs-btn-sm hover:no-underline">Open</Link>}>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2">
            <dt className="cs-muted">Status</dt><dd><ConnectionBadge status={d.whatsapp.status} label={d.whatsapp.status_label} /></dd>
            <dt className="cs-muted">Automation</dt>
            <dd>{!d.whatsapp.automation_enabled ? <Badge>Off</Badge> : d.whatsapp.automation_paused ? <Badge tone="warning">Paused</Badge> : <Badge tone="success">On</Badge>}</dd>
            <dt className="cs-muted">Sent / received</dt><dd className="cs-num">{d.whatsapp.sent} / {d.whatsapp.received}</dd>
            <dt className="cs-muted">Needs attention</dt>
            <dd className="cs-num">{d.whatsapp.failed} failed · {d.whatsapp.uncertain} to review</dd>
          </dl>
        </Card>
      </div>

      <Card title="Notifications" flush actions={notes.data?.results.length ? (
        <button className="cs-btn cs-btn-sm" disabled={readAll.isPending} onClick={() => readAll.mutate()}>Mark all read</button>) : null}>
        {!notes.data?.results.length ? <Empty title="You're all caught up" /> : (
          <ul>
            {notes.data.results.map((n) => (
              <li key={n.id} className="flex gap-4 border-b border-cs-border px-5 py-3 last:border-0">
                <span className="cs-caption w-28 shrink-0">{dateTime(n.created_at)}</span>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    {n.level !== 'INFO' && <Badge tone={n.level === 'ACTION' ? 'warning' : 'danger'}>{n.level === 'ACTION' ? 'Action needed' : 'Warning'}</Badge>}
                    {n.link ? <Link to={n.link} className="font-semibold">{n.title}</Link> : <span className="font-semibold">{n.title}</span>}
                  </div>
                  {n.body && <p className="cs-caption mt-1 line-clamp-2">{n.body}</p>}
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  )
}
