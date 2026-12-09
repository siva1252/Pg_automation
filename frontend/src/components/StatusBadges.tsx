import { CONNECTION_TONE, INBOUND_STATUS, OUTBOUND_STATUS, RENT_STATUS } from '@/lib/format'
import type { ConnectionStatus, InboundStatus, OutboundStatus, RentStatus } from '@/lib/types'

import { Badge } from './ui'

export const RentBadge = ({ status }: { status: RentStatus }) => (
  <Badge tone={RENT_STATUS[status].tone}>{RENT_STATUS[status].label}</Badge>
)

export const OutboundBadge = ({ status }: { status: OutboundStatus }) => (
  <Badge tone={OUTBOUND_STATUS[status].tone}>{OUTBOUND_STATUS[status].label}</Badge>
)

export const InboundBadge = ({ status }: { status: InboundStatus }) => (
  <Badge tone={INBOUND_STATUS[status].tone}>{INBOUND_STATUS[status].label}</Badge>
)

export const ConnectionBadge = ({ status, label }: { status: ConnectionStatus; label: string }) => (
  <Badge tone={CONNECTION_TONE[status]} dot>{label}</Badge>
)
