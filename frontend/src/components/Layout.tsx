import { useQuery } from '@tanstack/react-query'
import {
  BedDouble, CalendarCheck, ChevronDown, ChevronsLeft, ChevronsRight, Inbox, LayoutDashboard, LogOut, Menu,
  MessageSquareText, Search, Send, Settings, Users, X,
} from 'lucide-react'
import { useEffect, useRef, useState, useSyncExternalStore, type FormEvent, type ReactNode } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'

import { useAuth } from '@/auth/AuthProvider'
import { api } from '@/lib/api'
import { BRAND } from '@/lib/brand'
import { CONNECTION_TONE, initials } from '@/lib/format'
import type { NavCounts, WhatsAppStatus } from '@/lib/types'

import { useNotify } from './toast'

const DOT = { success: 'text-cs-success', warning: 'text-cs-warning', info: 'text-cs-info', danger: 'text-cs-danger', neutral: 'text-cs-muted' } as const
const COLLAPSE_KEY = 'cs-sidebar-collapsed'

type NavItem = { to: string; icon: ReactNode; label: string; end?: boolean; badge?: ReactNode }

const laptopQuery = window.matchMedia('(min-width: 1024px)')
const useIsLaptop = () => useSyncExternalStore(
  (cb) => { laptopQuery.addEventListener('change', cb); return () => laptopQuery.removeEventListener('change', cb) },
  () => laptopQuery.matches,
)

/** Copies each table header's text onto its cells, so tables can stack into labelled cards on phones. */
function useTableLabels() {
  const location = useLocation()
  useEffect(() => {
    const label = () => {
      document.querySelectorAll<HTMLTableElement>('table.cs-table').forEach((t) => {
        const heads = Array.from(t.querySelectorAll('thead th')).map((th) => th.textContent?.trim() ?? '')
        t.querySelectorAll('tbody tr').forEach((tr) => {
          Array.from(tr.children).forEach((td, i) => {
            const h = heads[i]
            if (h && td.getAttribute('data-label') !== h) td.setAttribute('data-label', h)
          })
        })
      })
    }
    label()
    const obs = new MutationObserver(label)
    const main = document.querySelector('main')
    if (main) obs.observe(main, { childList: true, subtree: true })
    return () => obs.disconnect()
  }, [location.pathname])
}

function NavList({ groups, rail }: { groups: { title: string; items: NavItem[] }[]; rail: boolean }) {
  return (
    <>
      {groups.map((g) => (
        <div key={g.title}>
          <p className="cs-nav-group" aria-hidden={rail}>{g.title}</p>
          <div className="space-y-1">
            {g.items.map((it) => (
              <NavLink key={it.to} to={it.to} end={it.end} className="cs-nav-link" title={rail ? it.label : undefined} aria-label={rail ? it.label : undefined}>
                <span className="shrink-0">{it.icon}</span>
                {!rail && <span className="flex-1 truncate">{it.label}</span>}
                {it.badge}
              </NavLink>
            ))}
          </div>
        </div>
      ))}
    </>
  )
}

function ProfileMenu() {
  const { user, logout } = useAuth()
  const notify = useNotify()
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false) }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey) }
  }, [open])

  const name = user?.name || 'Admin'
  const close = () => setOpen(false)
  return (
    <div className="relative" ref={ref}>
      <button className="cs-profile-btn" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((v) => !v)} aria-label="Profile menu">
        <span className="cs-avatar" aria-hidden>{initials(name)}</span>
        <span className="hidden font-semibold md:inline">{name}</span>
        <ChevronDown size={16} className="cs-muted hidden md:block" aria-hidden />
      </button>
      {open && (
        <div className="cs-menu" role="menu">
          <div className="flex items-center gap-3 px-2.5 py-2">
            <span className="cs-avatar" aria-hidden>{initials(name)}</span>
            <span className="min-w-0">
              <span className="block truncate font-semibold">{name}</span>
              <span className="cs-caption block">Administrator</span>
            </span>
          </div>
          <div className="cs-menu-sep" />
          <Link to="/settings?tab=pg" role="menuitem" className="cs-menu-item" onClick={close}><Settings size={16} /> Settings</Link>
          <Link to="/whatsapp" role="menuitem" className="cs-menu-item" onClick={close}><MessageSquareText size={16} /> WhatsApp</Link>
          <div className="cs-menu-sep" />
          <button role="menuitem" className="cs-menu-item cs-menu-item-danger" onClick={() => logout().catch(notify.fail)}>
            <LogOut size={16} /> Log out
          </button>
        </div>
      )}
    </div>
  )
}

export default function Layout() {
  const navigate = useNavigate()
  const isLaptop = useIsLaptop()
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(COLLAPSE_KEY) === '1')
  const [drawer, setDrawer] = useState(false)
  const counts = useQuery({ queryKey: ['nav-counts'], queryFn: () => api<NavCounts>('/nav-counts/'), refetchInterval: 20_000 })
  const wa = useQuery({ queryKey: ['wa-status'], queryFn: () => api<WhatsAppStatus>('/whatsapp/status/'), refetchInterval: 10_000 })
  const c = counts.data
  const waTone = wa.data ? CONNECTION_TONE[wa.data.status] : 'neutral'
  const waOk = wa.data?.status === 'CONNECTED'
  useTableLabels()

  // Tablets always get the icon rail; laptops get whatever the user chose.
  const rail = !isLaptop || collapsed
  const toggle = () => setCollapsed((v) => { localStorage.setItem(COLLAPSE_KEY, v ? '0' : '1'); return !v })

  const groups: { title: string; items: NavItem[] }[] = [
    { title: 'Main', items: [
      { to: '/', end: true, icon: <LayoutDashboard size={18} />, label: 'Dashboard' },
      { to: '/rent', icon: <CalendarCheck size={18} />, label: 'Rent',
        badge: c?.claims ? <span className="cs-count" title="Payments to verify">{c.claims}</span> : null },
      { to: '/tenants', icon: <Users size={18} />, label: 'Tenants' },
      { to: '/rooms', icon: <BedDouble size={18} />, label: 'Rooms' },
    ] },
    { title: 'WhatsApp', items: [
      { to: '/whatsapp', icon: <MessageSquareText size={18} />, label: 'Connection',
        badge: <span className={`cs-dot cs-nav-dot ${DOT[waTone]}`} aria-hidden /> },
      { to: '/messages', icon: <Send size={18} />, label: 'Messages',
        badge: c?.uncertain ? <span className="cs-count" title="Messages to review">{c.uncertain}</span> : null },
      { to: '/replies', icon: <Inbox size={18} />, label: 'Replies' },
    ] },
    { title: 'System', items: [{ to: '/settings', icon: <Settings size={18} />, label: 'Settings' }] },
  ]

  const brand = (compact: boolean) => (
    <Link to="/" className={`flex h-16 shrink-0 items-center gap-3 border-b border-cs-border text-cs-foreground hover:no-underline ${compact ? 'justify-center' : 'px-5'}`} title={BRAND.name}>
      <span className="cs-brand-mark" aria-hidden>{BRAND.short}</span>
      {!compact && <span className="truncate font-semibold">{BRAND.name}</span>}
    </Link>
  )

  function search(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const q = String(new FormData(e.currentTarget).get('q') ?? '').trim()
    navigate(q ? `/tenants?q=${encodeURIComponent(q)}` : '/tenants')
  }

  return (
    <div className="flex min-h-full">
      {/* Sidebar: hidden on phones (drawer instead), icon rail on tablets, full or collapsed on laptops */}
      <aside className={`cs-sidebar sticky top-0 hidden h-screen shrink-0 flex-col md:flex ${rail ? 'cs-rail w-[76px]' : 'w-64'}`}>
        {brand(rail)}
        <nav className="flex-1 overflow-x-hidden overflow-y-auto px-3 py-2" aria-label="Main">
          <NavList groups={groups} rail={rail} />
        </nav>
        {isLaptop && (
          <div className="border-t border-cs-border p-3">
            <button className="cs-nav-link w-full cursor-pointer border-0 bg-transparent font-[inherit]" onClick={toggle}
              aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}>
              {collapsed ? <ChevronsRight size={18} /> : <><ChevronsLeft size={18} /><span>Collapse</span></>}
            </button>
          </div>
        )}
      </aside>

      {/* Phone drawer */}
      {drawer && (
        <div className="cs-drawer md:hidden" onMouseDown={(e) => e.target === e.currentTarget && setDrawer(false)}>
          <aside className="cs-sidebar flex h-full w-72 max-w-[85vw] flex-col">
            <div className="flex items-center border-b border-cs-border pr-3">
              <div className="min-w-0 flex-1 [&>a]:border-0">{brand(false)}</div>
              <button className="cs-btn cs-icon-btn" onClick={() => setDrawer(false)} aria-label="Close menu"><X size={20} /></button>
            </div>
            <nav className="flex-1 overflow-y-auto px-3 py-2" aria-label="Main" onClick={(e) => { if ((e.target as HTMLElement).closest('a')) setDrawer(false) }}>
              <NavList groups={groups} rail={false} />
            </nav>
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="cs-topbar">
          <button className="cs-btn cs-icon-btn shrink-0 md:hidden" onClick={() => setDrawer(true)} aria-label="Open menu"><Menu size={20} /></button>
          <form onSubmit={search} className="relative max-w-md min-w-0 flex-1" role="search">
            <Search size={16} className="cs-muted pointer-events-none absolute top-1/2 left-3 -translate-y-1/2" aria-hidden />
            <input name="q" className="cs-input pl-9" placeholder="Search tenants" aria-label="Search tenants" />
          </form>
          <div className="ml-auto flex shrink-0 items-center gap-2">
            <Link to="/whatsapp" className="cs-pill" title={`WhatsApp: ${wa.data?.status_label ?? '…'}`} aria-label={`WhatsApp: ${wa.data?.status_label ?? ''}`}>
              <span className={`cs-dot ${DOT[waTone]}`} aria-hidden />
              <span className="hidden sm:inline">{waOk ? 'WhatsApp connected' : 'WhatsApp offline'}</span>
            </Link>
            <ProfileMenu />
          </div>
        </header>
        <main className="w-full flex-1 px-4 py-6 sm:px-6 lg:px-8">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
