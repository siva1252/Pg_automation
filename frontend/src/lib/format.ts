import type { ConnectionStatus, InboundStatus, OutboundStatus, PaymentMethod, RentStatus } from './types'

const inr = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 })

export const money = (v: string | number | null | undefined) => (v === null || v === undefined || v === '' ? '-' : inr.format(Number(v)))

export function date(v: string | null | undefined): string {
  if (!v) return '-'
  const [y, m, d] = v.slice(0, 10).split('-')
  return `${d}-${m}-${y}`
}

export function dateTime(v: string | null | undefined): string {
  if (!v) return '-'
  return new Date(v).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })
}

export function monthLabel(v: string | null | undefined): string {
  if (!v) return '-'
  return new Date(v.slice(0, 10) + 'T00:00:00').toLocaleDateString('en-IN', { month: 'short', year: 'numeric' })
}

export const phone = (p: string) => (p ? '+' + p : '-')

export const currentMonth = () => today().slice(0, 7)

type Tone = 'success' | 'warning' | 'info' | 'danger' | 'neutral'

export const RENT_STATUS: Record<RentStatus, { label: string; tone: Tone }> = {
  PENDING: { label: 'Not paid yet', tone: 'info' },
  NO_RESPONSE: { label: 'No reply', tone: 'danger' },
  TENANT_CLAIMS_PAID: { label: 'Says paid · check', tone: 'warning' },
  PAYMENT_PROMISED: { label: 'Will pay later', tone: 'info' },
  PAID: { label: 'Paid', tone: 'success' },
}

export const OUTBOUND_STATUS: Record<OutboundStatus, { label: string; tone: Tone }> = {
  PENDING: { label: 'Queued', tone: 'info' },
  PROCESSING: { label: 'Sending', tone: 'info' },
  SENT: { label: 'Sent', tone: 'success' },
  DELIVERED: { label: 'Delivered', tone: 'success' },
  READ: { label: 'Read', tone: 'success' },
  FAILED: { label: 'Failed', tone: 'danger' },
  UNCERTAIN: { label: 'Needs review', tone: 'warning' },
  CANCELLED: { label: 'Cancelled', tone: 'neutral' },
  SKIPPED: { label: 'Skipped', tone: 'neutral' },
}

export const INBOUND_STATUS: Record<InboundStatus, { label: string; tone: Tone }> = {
  NEW: { label: 'New', tone: 'info' },
  PROCESSED: { label: 'Handled', tone: 'success' },
  UNKNOWN_SENDER: { label: 'Unknown sender', tone: 'danger' },
  IGNORED: { label: 'Ignored', tone: 'neutral' },
  FAILED: { label: 'Failed', tone: 'danger' },
}

export const CONNECTION_TONE: Record<ConnectionStatus, Tone> = {
  CONNECTED: 'success',
  CONNECTING: 'warning',
  AWAITING_QR: 'warning',
  DISCONNECTED: 'neutral',
  LOGGED_OUT: 'danger',
  CONFLICT: 'danger',
  BANNED: 'danger',
  ERROR: 'danger',
  WORKER_OFFLINE: 'danger',
}

export const INTENT_LABEL: Record<string, string> = {
  PAID: 'Already paid',
  MORE_TIME: 'Needs more time',
  DATE: 'Promised date',
  STOP: 'Opted out',
  MESSAGE: 'Message for admin',
  VOTE_FAILED: 'Choice could not be read',
  UNKNOWN: 'Not understood',
}

export const SOURCE_LABEL = { ADMIN: 'Admin', TENANT_WHATSAPP: 'Tenant (WhatsApp)', SYSTEM: 'System' } as const

export const PAYMENT_METHOD: Record<Exclude<PaymentMethod, ''>, string> = {
  UPI: 'UPI', CASH: 'Cash', BANK: 'Bank transfer', CARD: 'Card', OTHER: 'Other',
}

export const today = () => {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

export const addDays = (iso: string, n: number) => {
  const d = new Date(iso + 'T00:00:00')
  d.setDate(d.getDate() + n)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

/** Days from today to an ISO date: negative = in the past. */
export const daysFrom = (iso: string) => Math.round((new Date(iso + 'T00:00:00').getTime() - new Date(today() + 'T00:00:00').getTime()) / 86_400_000)

export const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join('')

export type { Tone }
