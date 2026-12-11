import { useMutation } from '@tanstack/react-query'

import { api } from '@/lib/api'
import { messageModePatch, messageModeShort, type MessageMode } from '@/lib/messageMode'
import type { Tenant } from '@/lib/types'

import { useNotify } from './toast'

/** Save a message choice for one tenant (used by the dialog and the one-click menu items). */
export function useSetMessageMode(tenant: Tenant, onDone?: () => void) {
  const notify = useNotify()
  return useMutation({
    mutationFn: ({ mode, until }: { mode: MessageMode; until?: string }) =>
      api<Tenant>(`/tenants/${tenant.id}/`, { method: 'PATCH', body: messageModePatch(mode, until) }),
    onSuccess: (t) => { notify.ok(`${t.name}: ${messageModeShort(t).toLowerCase()}.`); onDone?.() },
    onError: notify.fail,
  })
}
