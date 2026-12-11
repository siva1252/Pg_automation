import { useMutation } from '@tanstack/react-query'
import { BellOff, BellRing, CalendarX2, LogOut, MessageSquareText, Pencil, Trash2, UserRound, UserRoundCheck } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { useAuth } from '@/auth/AuthProvider'
import { api } from '@/lib/api'
import { today } from '@/lib/format'
import { isPaused, MESSAGE_MODE, messageModeOf, messageModeShort, type MessageMode } from '@/lib/messageMode'
import type { Tenant } from '@/lib/types'

import { MessageModePicker } from './MessageModePicker'
import { useSetMessageMode } from './useSetMessageMode'
import { useNotify } from './toast'
import { TenantForm } from './TenantForm'
import { ActionMenu, Badge, ConfirmDialog, Field, Modal } from './ui'

/** What this tenant receives on WhatsApp, in one badge. */
export function MessagesBadge({ tenant }: { tenant: Tenant }) {
  if (!tenant.is_active) return <Badge>Moved out</Badge>
  const mode = messageModeOf(tenant)
  if (mode === 'auto' && !tenant.whatsapp_consent) return <Badge tone="danger">No consent</Badge>
  return <Badge tone={MESSAGE_MODE[mode].tone}>{messageModeShort(tenant)}</Badge>
}

export function MessagesDialog({ tenant, onClose }: { tenant: Tenant; onClose: () => void }) {
  const [mode, setMode] = useState<MessageMode>(messageModeOf(tenant))
  const [until, setUntil] = useState(tenant.reminders_paused_until ?? '')
  const save = useSetMessageMode(tenant, onClose)
  const unchanged = mode === messageModeOf(tenant) && (mode !== 'pause' || until === tenant.reminders_paused_until)
  const invalid = mode === 'pause' && !(until > today())
  return (
    <Modal open onClose={onClose} title={`WhatsApp messages for ${tenant.name}`} width={540}
      footer={<>
        <button className="cs-btn" onClick={onClose}>Cancel</button>
        <button className="cs-btn cs-btn-primary" disabled={save.isPending || unchanged || invalid} onClick={() => save.mutate({ mode, until })}>
          {save.isPending ? 'Saving…' : 'Save'}
        </button>
      </>}>
      <MessageModePicker value={mode} until={until} onChange={(m, u) => { setMode(m); setUntil(u) }} />
      {!tenant.whatsapp_consent && mode !== 'stopped' && (
        <p className="cs-callout mt-4">This tenant hasn't agreed to WhatsApp messages yet, so nothing is sent until you tick consent in <strong>Edit</strong>.</p>
      )}
    </Modal>
  )
}

/** Move out (keeps history, stops rent and messages) or move back in. */
export function MoveOutDialog({ tenant, onClose }: { tenant: Tenant; onClose: () => void }) {
  const notify = useNotify()
  const leaving = tenant.is_active
  const save = useMutation({
    mutationFn: () => api(`/tenants/${tenant.id}/`, { method: 'PATCH', body: { is_active: !leaving } }),
    onSuccess: () => { notify.ok(leaving ? `${tenant.name} marked as moved out.` : `${tenant.name} is staying again.`); onClose() },
    onError: notify.fail,
  })
  return (
    <ConfirmDialog open onClose={onClose} busy={save.isPending} danger={leaving} onConfirm={() => save.mutate()}
      title={leaving ? `Mark ${tenant.name} as moved out?` : `Move ${tenant.name} back in?`}
      confirmLabel={leaving ? 'Mark moved out' : 'Move back in'}
      message={leaving
        ? 'Their bed is freed and no new rent or messages are created. Past rent and chat history are kept.'
        : 'They count as staying again. Rent records and reminders start from the next cycle.'} />
  )
}

/** Permanent delete. Owner (superuser) only; the name must be typed to confirm. */
export function DeleteTenantDialog({ tenant, onClose, onDeleted }: { tenant: Tenant; onClose: () => void; onDeleted?: () => void }) {
  const notify = useNotify()
  const [typed, setTyped] = useState('')
  const del = useMutation({
    mutationFn: () => api(`/tenants/${tenant.id}/`, { method: 'DELETE' }),
    onSuccess: () => { notify.ok(`${tenant.name} deleted.`); onClose(); onDeleted?.() },
    onError: notify.fail,
  })
  const match = typed.trim().toLowerCase() === tenant.name.trim().toLowerCase()
  return (
    <Modal open onClose={onClose} title={`Delete ${tenant.name}?`} width={480}
      footer={<>
        <button className="cs-btn" onClick={onClose}>Cancel</button>
        <button className="cs-btn cs-btn-danger" disabled={!match || del.isPending} onClick={() => del.mutate()}>
          {del.isPending ? 'Deleting…' : 'Delete for ever'}
        </button>
      </>}>
      <div className="space-y-4">
        <p className="cs-callout cs-tone-danger">
          This removes the tenant and <strong>all their rent records and payments</strong>. It can't be undone.
          If they just left, use <strong>Mark moved out</strong> instead; that keeps their history.
        </p>
        <Field label={`Type "${tenant.name}" to confirm`} htmlFor="del-name">
          <input id="del-name" className="cs-input" autoComplete="off" value={typed} onChange={(e) => setTyped(e.target.value)} />
        </Field>
      </div>
    </Modal>
  )
}

/**
 * Everything an admin can do to one tenant, behind a "⋯" button. Owns its own dialogs.
 * `where` hides the item that would just reopen the current page.
 */
export function TenantActionsMenu({ tenant, where, onSendMessage, large }: {
  tenant: Tenant; where: 'list' | 'profile'; onSendMessage?: () => void; large?: boolean
}) {
  const { user } = useAuth()
  const navigate = useNavigate()
  const [dialog, setDialog] = useState<'edit' | 'messages' | 'move' | 'delete' | null>(null)
  const quick = useSetMessageMode(tenant)
  const close = () => setDialog(null)
  const mode = messageModeOf(tenant)
  const active = tenant.is_active

  return (
    <>
      <ActionMenu label={`Actions for ${tenant.name}`} large={large} items={[
        where === 'list' && { label: 'Open profile', icon: <UserRound size={16} />, onClick: () => navigate(`/tenants/${tenant.id}`) },
        { label: 'Edit details', icon: <Pencil size={16} />, onClick: () => setDialog('edit') },
        where === 'profile' && active && onSendMessage && { label: 'Send a WhatsApp message', icon: <MessageSquareText size={16} />, onClick: onSendMessage },
        active && 'separator',
        active && mode === 'auto' && { label: 'Skip reminders this month', icon: <CalendarX2 size={16} />, onClick: () => quick.mutate({ mode: 'skip_month' }) },
        active && (isPaused(tenant) || mode === 'no_reminders') && { label: 'Turn reminders back on', icon: <BellRing size={16} />, onClick: () => quick.mutate({ mode: 'auto' }) },
        active && { label: 'Message settings…', icon: <BellOff size={16} />, onClick: () => setDialog('messages') },
        'separator',
        active
          ? { label: 'Mark moved out', icon: <LogOut size={16} />, onClick: () => setDialog('move') }
          : { label: 'Move back in', icon: <UserRoundCheck size={16} />, onClick: () => setDialog('move') },
        user?.is_superuser && { label: 'Delete tenant', icon: <Trash2 size={16} />, danger: true, onClick: () => setDialog('delete') },
      ]} />
      {dialog === 'edit' && <TenantForm tenant={tenant} onClose={close} />}
      {dialog === 'messages' && <MessagesDialog tenant={tenant} onClose={close} />}
      {dialog === 'move' && <MoveOutDialog tenant={tenant} onClose={close} />}
      {dialog === 'delete' && <DeleteTenantDialog tenant={tenant} onClose={close}
        onDeleted={() => { if (where === 'profile') navigate('/tenants', { replace: true }) }} />}
    </>
  )
}
