import { MoreHorizontal, X } from 'lucide-react'
import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

import type { Tone } from '@/lib/format'

export function Badge({ tone = 'neutral', dot, children }: { tone?: Tone; dot?: boolean; children: ReactNode }) {
  return (
    <span className={`cs-badge ${tone === 'neutral' ? '' : 'cs-tone-' + tone}`}>
      {dot && <span className="cs-dot" aria-hidden />}
      {children}
    </span>
  )
}

export function PageHeader({ title, description, actions }: { title: ReactNode; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="cs-h1">{title}</h1>
        {description && <p className="cs-muted mt-1">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  )
}

export function Card({ title, actions, children, className = '', flush }: {
  title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; flush?: boolean
}) {
  return (
    <section className={`cs-card ${className}`}>
      {(title || actions) && (
        <div className="cs-card-head">
          {title && <h2 className="cs-h2">{title}</h2>}
          {actions && <div className="flex gap-2">{actions}</div>}
        </div>
      )}
      <div className={flush ? 'overflow-x-auto' : 'cs-card-body'}>{children}</div>
    </section>
  )
}

export function Field({ label, help, error, children, htmlFor }: {
  label: string; help?: ReactNode; error?: string; children: ReactNode; htmlFor?: string
}) {
  return (
    <div>
      <label className="cs-label" htmlFor={htmlFor}>{label}</label>
      {children}
      {error ? <p className="cs-error">{error}</p> : help ? <p className="cs-help">{help}</p> : null}
    </div>
  )
}

export function Check({ label, help, checked, onChange, disabled }: {
  label: string; help?: ReactNode; checked: boolean; onChange: (v: boolean) => void; disabled?: boolean
}) {
  const id = useId()
  return (
    <label className="cs-check" htmlFor={id}>
      <input id={id} type="checkbox" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span>
        <span className="font-semibold">{label}</span>
        {help && <span className="cs-caption block">{help}</span>}
      </span>
    </label>
  )
}

export function Switch({ checked, onChange, label, disabled }: {
  checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean
}) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label} title={checked ? 'On' : 'Off'}
      className="cs-switch" disabled={disabled} onClick={() => onChange(!checked)} />
  )
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="px-6 py-12 text-center">
      <p className="font-semibold">{title}</p>
      {children && <div className="cs-muted mt-1">{children}</div>}
    </div>
  )
}

export function Skeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div className="space-y-3 p-5" aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }).map((_, i) => <div key={i} className="cs-skeleton h-5" />)}
    </div>
  )
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null
  return <div className="cs-callout cs-tone-danger">{error instanceof Error ? error.message : 'Something went wrong.'}</div>
}

export function Tabs<T extends string>({ value, onChange, items }: {
  value: T; onChange: (v: T) => void; items: { value: T; label: ReactNode }[]
}) {
  return (
    <div className="cs-tabs" role="tablist">
      {items.map((it) => (
        <button key={it.value} role="tab" type="button" className="cs-tab" aria-selected={value === it.value}
          onClick={() => onChange(it.value)}>
          {it.label}
        </button>
      ))}
    </div>
  )
}

export function Pagination({ page, count, pageSize = 50, onPage }: {
  page: number; count: number; pageSize?: number; onPage: (p: number) => void
}) {
  const pages = Math.max(1, Math.ceil(count / pageSize))
  if (pages <= 1) return null
  return (
    <div className="flex items-center justify-between gap-3 border-t border-cs-border px-4 py-3">
      <span className="cs-caption">Page {page} of {pages} · {count} total</span>
      <div className="flex gap-2">
        <button className="cs-btn cs-btn-sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
        <button className="cs-btn cs-btn-sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</button>
      </div>
    </div>
  )
}

export function Modal({ open, onClose, title, children, footer, width = 520 }: {
  open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; footer?: ReactNode; width?: number
}) {
  const ref = useRef<HTMLDivElement>(null)
  // Callers often pass a new onClose on every render; keep the latest in a ref so the
  // focus-on-open effect runs once per opening, not on every keystroke.
  const closeRef = useRef(onClose)
  useEffect(() => { closeRef.current = onClose })
  useEffect(() => {
    if (!open) return
    const prev = document.activeElement as HTMLElement | null
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') closeRef.current() }
    document.addEventListener('keydown', onKey)
    ref.current?.querySelector<HTMLElement>('input:not([type="radio"]):not(:disabled), textarea, select, button:not([data-close])')?.focus()
    return () => {
      document.removeEventListener('keydown', onKey)
      prev?.focus()
    }
  }, [open])
  if (!open) return null
  return (
    <div className="cs-overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={ref} className="cs-modal" style={{ maxWidth: width }} role="dialog" aria-modal="true">
        <div className="cs-card-head">
          <h2 className="cs-h2">{title}</h2>
          <button data-close className="cs-btn cs-icon-btn" onClick={onClose} aria-label="Close"><X size={16} /></button>
        </div>
        <div className="cs-card-body">{children}</div>
        {footer && <div className="flex justify-end gap-2 border-t border-cs-border px-5 py-3">{footer}</div>}
      </div>
    </div>
  )
}

export function ConfirmDialog({ open, title, message, confirmLabel, danger, busy, onConfirm, onClose }: {
  open: boolean; title: string; message: ReactNode; confirmLabel: string; danger?: boolean; busy?: boolean
  onConfirm: () => void; onClose: () => void
}) {
  return (
    <Modal open={open} onClose={onClose} title={title} width={440}
      footer={<>
        <button className="cs-btn" onClick={onClose}>Cancel</button>
        <button className={`cs-btn ${danger ? 'cs-btn-danger' : 'cs-btn-primary'}`} disabled={busy} onClick={onConfirm}>
          {confirmLabel}
        </button>
      </>}>
      <div className="cs-muted">{message}</div>
    </Modal>
  )
}

export type MenuAction = { label: string; icon?: ReactNode; onClick: () => void; danger?: boolean } | 'separator' | null | false | undefined

/** "⋯" button with a dropdown. Rendered in a portal so tables and cards never clip it. */
export function ActionMenu({ items, label = 'More actions', large }: { items: MenuAction[]; label?: string; large?: boolean }) {
  const btn = useRef<HTMLButtonElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const [pos, setPos] = useState<{ top?: number; bottom?: number; right: number } | null>(null)
  const list = items.filter(Boolean) as Exclude<MenuAction, null | false | undefined>[]

  useEffect(() => {
    if (!pos) return
    const close = () => setPos(null)
    const onDown = (e: MouseEvent) => {
      if (!menu.current?.contains(e.target as Node) && !btn.current?.contains(e.target as Node)) close()
    }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') { close(); btn.current?.focus() } }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    window.addEventListener('resize', close)
    window.addEventListener('scroll', close, true)
    menu.current?.querySelector<HTMLElement>('button')?.focus()
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
      window.removeEventListener('resize', close)
      window.removeEventListener('scroll', close, true)
    }
  }, [pos])

  function toggle(e: { stopPropagation: () => void }) {
    e.stopPropagation()
    if (pos) return setPos(null)
    const r = btn.current!.getBoundingClientRect()
    const right = Math.max(8, window.innerWidth - r.right)
    const below = window.innerHeight - r.bottom > 48 * list.length + 24
    setPos(below ? { top: r.bottom + 6, right } : { bottom: window.innerHeight - r.top + 6, right })
  }

  return (
    <>
      <button ref={btn} type="button" className={large ? 'cs-btn cs-icon-btn' : 'cs-btn cs-btn-sm cs-icon-btn'} aria-label={label} title={label}
        aria-haspopup="menu" aria-expanded={!!pos} onClick={toggle}>
        <MoreHorizontal size={large ? 18 : 16} />
      </button>
      {pos && createPortal(
        <div ref={menu} className="cs-menu cs-menu-fixed" role="menu" style={pos}
          onClick={(e) => e.stopPropagation()} onMouseDown={(e) => e.stopPropagation()}>
          {list.map((it, i) => it === 'separator' ? <div key={i} className="cs-menu-sep" /> : (
            <button key={it.label} role="menuitem" type="button" className={`cs-menu-item ${it.danger ? 'cs-menu-item-danger' : ''}`}
              onClick={() => { setPos(null); it.onClick() }}>
              {it.icon}{it.label}
            </button>
          ))}
        </div>,
        document.body,
      )}
    </>
  )
}
