export type RentStatus = 'PENDING' | 'NO_RESPONSE' | 'TENANT_CLAIMS_PAID' | 'PAYMENT_PROMISED' | 'PAID'
export type OutboundStatus =
  | 'PENDING' | 'PROCESSING' | 'SENT' | 'DELIVERED' | 'READ' | 'FAILED' | 'UNCERTAIN' | 'CANCELLED' | 'SKIPPED'
export type InboundStatus = 'NEW' | 'PROCESSED' | 'UNKNOWN_SENDER' | 'IGNORED' | 'FAILED'
export type ConnectionStatus =
  | 'DISCONNECTED' | 'CONNECTING' | 'AWAITING_QR' | 'CONNECTED' | 'LOGGED_OUT' | 'CONFLICT' | 'BANNED' | 'ERROR'
  | 'WORKER_OFFLINE'

export interface Paginated<T> {
  count: number
  next: string | null
  previous: string | null
  results: T[]
}

export interface User { id: number; username: string; name: string; is_superuser: boolean }

export interface PG {
  id: number; name: string; address: string; phone: string; upi_id: string
  room_count: number; bed_count: number; occupied_beds: number; tenant_count: number
}
export type RoomType = 'SINGLE' | 'DOUBLE' | 'HALL'
export interface Room {
  id: number; number: string; room_type: RoomType; room_type_label: string; rent_per_bed: string | null
  floor: string; capacity: number; notes: string; occupants: number
  tenants: { id: number; name: string }[]
}
export type PaymentMethod = 'UPI' | 'CASH' | 'BANK' | 'CARD' | 'OTHER' | ''

export interface Tenant {
  id: number
  name: string
  phone: string
  email: string
  room: number
  room_label: string
  monthly_rent: string
  due_day: number
  joined_on: string
  is_active: boolean
  whatsapp_consent: boolean
  consent_recorded_at: string | null
  automation_enabled: boolean
  excluded_from_reminders: boolean
  messages_stopped: boolean
  messages_stopped_at: string | null
  reminders_paused_until: string | null
  created_at: string
  current_record: number | null
  current_status: RentStatus | null
}

export interface TenantSummary {
  total_paid: string | number
  outstanding: string | number
  open_months: number
  months_paid: number
  on_time_rate: number | null
  last_payment: RentRecord | null
}

export type ConversationItem =
  | ({ direction: 'out'; at: string } & OutboundMessage)
  | ({ direction: 'in'; at: string } & InboundMessage)

export type ActivityItem =
  | ({ kind: 'status'; at: string; month: string; rent_record: number } & HistoryItem)
  | { kind: 'profile'; at: string; id: string; title: string; note: string; changed_by: string }

export type RentCounts = Partial<Record<RentStatus | 'ALL', number>>

export interface TenantMini { id: number; name: string; phone: string; room_label: string; whatsapp_consent: boolean; is_active: boolean }

export interface RentRecord {
  id: number
  tenant: TenantMini
  period: string
  amount: string
  due_date: string
  status: RentStatus
  promised_date: string | null
  tenant_responded_at: string | null
  verified_by: string | null
  verified_at: string | null
  verification_remarks: string
  paid_on: string | null
  payment_method: PaymentMethod
  payment_reference: string
  updated_at: string
}

export interface HistoryItem {
  id: number
  from_status: RentStatus | ''
  to_status: RentStatus
  source: 'ADMIN' | 'TENANT_WHATSAPP' | 'SYSTEM'
  changed_by: string | null
  note: string
  reply_text: string
  created_at: string
}

export interface OutboundMessage {
  id: number
  tenant: number | null
  tenant_name: string
  rent_record: number | null
  to_phone: string
  body: string
  message_type: string
  type_label: string
  status: OutboundStatus
  scheduled_for: string
  sent_at: string | null
  delivered_at: string | null
  read_at: string | null
  failure_reason: string
  retry_count: number
  created_at: string
}

export interface InboundMessage {
  id: number
  tenant: number | null
  tenant_name: string
  rent_record: number | null
  from_phone: string
  sender_id: string
  push_name: string
  text: string
  intent: string
  processing_status: InboundStatus
  processing_note: string
  received_at: string
}

export interface RentRecordDetail extends RentRecord {
  history: HistoryItem[]
  inbound: InboundMessage[]
  outbound: OutboundMessage[]
}

export interface TemplateOption { id: string; title: string }
export interface MessageTemplate {
  id: number
  key: string
  name: string
  body: string
  options: TemplateOption[]
  meta_template_name: string
  meta_template_language: string
  is_system: boolean
  updated_at: string
}

export interface ReminderStep {
  id: number
  name: string
  trigger: 'DUE_DATE' | 'PROMISED_DATE'
  offset_days: number
  send_time: string
  template: number
  template_name: string
  is_active: boolean
}

export interface AutomationSettings {
  automation_enabled: boolean
  automation_paused: boolean
  no_response_after_hours: number
  promise_max_days_ahead: number
  conversation_timeout_hours: number
  daily_followup_enabled: boolean
  daily_followup_time: string
  daily_followup_max_days: number
  daily_report_enabled: boolean
  daily_report_time: string
  updated_at: string
}

export interface Notification {
  id: number
  created_at: string
  level: 'INFO' | 'ACTION' | 'WARNING'
  title: string
  body: string
  link: string
  is_read: boolean
}

export interface WhatsAppStatus {
  provider: string
  status: ConnectionStatus
  status_label: string
  desired_state: string
  worker_online: boolean
  phone_number: string
  push_name: string
  has_session: boolean
  last_connected_at: string | null
  last_disconnected_at: string | null
  last_heartbeat_at: string | null
  last_error: string
  ban_expires_at: string | null
  qr_available: boolean
  automation_enabled: boolean
  automation_paused: boolean
  sent: number
  received: number
  failed: number
  uncertain: number
  pending: number
  last_outgoing_at: string | null
  last_incoming_at: string | null
  last_incoming_text: string
}

export interface Overview {
  month: string
  status_counts: Record<RentStatus, number>
  expected_amount: string | number
  collected_amount: string | number
  active_tenants: number
  tenants_without_consent: number
  overdue: number
  promises_due: number
  claims: RentRecord[]
  whatsapp: WhatsAppStatus
}

export interface NavCounts { claims: number; uncertain: number; unread: number }
