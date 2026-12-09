import { useQuery } from '@tanstack/react-query'
import {
  BedDouble, CalendarCheck, Inbox, LayoutDashboard, LogOut, MessageSquareText, Send, Settings, Users,
} from 'lucide-react'
import type { ReactNode } from 'react'
import { NavLink, Outlet } from 'react-router-dom'

import { useAuth } from '@/auth/AuthProvider'
import { api } from '@/lib/api'
import { CONNECTION_TONE } from '@/lib/format'
import type { NavCounts, PG, WhatsAppStatus } from '@/lib/types'

import { useNotify } from './toast'

const DOT = { success: 'text-cs-success', warning: 'text-cs-warning', info: 'text-cs-info', danger: 'text-cs-danger', neutral: 'text-cs-muted' } as const

function Item({ to, icon, label, badge, end }: { to: string; icon: ReactNode; label: string; badge?: ReactNode; end?: boolean }) {
  return (
    <NavLink to={to} end={end} className="cs-nav-link">
      {icon}
      <span className="flex-1">{label}</span>
      {badge}
    </NavLink>
  )
}

export default function Layout() {
  const { user, logout } = useAuth()
  const notify = useNotify()
  const counts = useQuery({ queryKey: ['nav-counts'], queryFn: () => api<NavCounts>('/nav-counts/'), refetchInterval: 20_000 })
  const pg = useQuery({ queryKey: ['pg'], queryFn: () => api<PG>('/pg/'), staleTime: 60_000 })
  const wa = useQuery({ queryKey: ['wa-status'], queryFn: () => api<WhatsAppStatus>('/whatsapp/status/'), refetchInterval: 10_000 })
  const c = counts.data
  const waTone = wa.data ? CONNECTION_TONE[wa.data.status] : 'neutral'

  return (
    <div className="flex min-h-full flex-col md:flex-row">
      <aside className="border-cs-border bg-cs-surface md:sticky md:top-0 md:flex md:h-screen md:w-60 md:shrink-0 md:flex-col md:border-r">
        <div className="flex items-center gap-2 px-5 py-4">
          <span className="grid h-8 w-8 shrink-0 place-items-center rounded-cs bg-cs-accent font-bold text-cs-on-accent" aria-hidden>{(pg.data?.name ?? 'P').trim()[0]?.toUpperCase()}</span>
          <span className="min-w-0"><span className="block truncate font-semibold">{pg.data?.name ?? 'PG Rent'}</span><span className="cs-caption block">Rent manager</span></span>
        </div>
        <nav className="flex gap-1 overflow-x-auto px-3 pb-3 md:flex-1 md:flex-col md:overflow-visible" aria-label="Main">
          <Item to="/" end icon={<LayoutDashboard size={17} />} label="Overview" />
          <Item to="/rent" icon={<CalendarCheck size={17} />} label="Rent"
            badge={c?.claims ? <span className="cs-count" title="Payment claims to verify">{c.claims}</span> : null} />
          <Item to="/tenants" icon={<Users size={17} />} label="Tenants" />
          <Item to="/rooms" icon={<BedDouble size={17} />} label="Rooms" />
          <Item to="/whatsapp" icon={<MessageSquareText size={17} />} label="WhatsApp"
            badge={<span className={`cs-dot ${DOT[waTone]}`} title={wa.data?.status_label} aria-label={wa.data?.status_label} />} />
          <Item to="/messages" icon={<Send size={17} />} label="Messages"
            badge={c?.uncertain ? <span className="cs-count" title="Messages needing review">{c.uncertain}</span> : null} />
          <Item to="/replies" icon={<Inbox size={17} />} label="Replies" />
          <Item to="/settings" icon={<Settings size={17} />} label="Settings" />
        </nav>
        <div className="hidden border-t border-cs-border px-3 py-3 md:block">
          <div className="flex items-center justify-between gap-2 px-2">
            <span className="cs-caption truncate">Signed in as <strong>{user?.name}</strong></span>
            <button className="cs-btn cs-icon-btn" aria-label="Log out" title="Log out"
              onClick={() => logout().catch(notify.fail)}><LogOut size={16} /></button>
          </div>
        </div>
      </aside>
      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 md:px-8 md:py-8">
        <Outlet />
      </main>
    </div>
  )
}
