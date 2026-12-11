import { date, today, type Tone } from './format'
import type { Tenant } from './types'

/**
 * One plain choice for "what WhatsApp messages does this tenant get", mapped onto the backend's switches:
 *  - auto:         reminders on schedule + automatic replies
 *  - skip_month:   no reminders until the 1st of next month, then they restart by themselves
 *  - pause:        no reminders until a chosen date, then they restart by themselves
 *  - no_reminders: never send reminders (e.g. pays the owner directly); replies and manual messages still work
 *  - stopped:      nothing at all is sent, not even automatic replies; their messages are still saved
 */
export type MessageMode = 'auto' | 'skip_month' | 'pause' | 'no_reminders' | 'stopped'

type Switches = Pick<Tenant, 'messages_stopped' | 'excluded_from_reminders' | 'automation_enabled' | 'reminders_paused_until'>

export const MESSAGE_MODE: Record<MessageMode, { label: string; help: string; tone: Tone }> = {
  auto: {
    label: 'Send reminders',
    help: 'Rent reminders go out on schedule, and the tenant gets automatic replies.',
    tone: 'success',
  },
  skip_month: {
    label: 'Skip this month',
    help: 'Already paid or settled this month. Reminders start again by themselves on the 1st of next month.',
    tone: 'info',
  },
  pause: {
    label: 'Pause until a date',
    help: 'No reminders until the date you pick. They start again by themselves on that day.',
    tone: 'info',
  },
  no_reminders: {
    label: 'No reminders',
    help: 'For tenants who always pay the owner directly. You can still message them yourself.',
    tone: 'warning',
  },
  stopped: {
    label: 'Stop all messages',
    help: 'Nothing is sent, not even automatic replies. If they write, you still see it.',
    tone: 'danger',
  },
}

export const MESSAGE_MODES = Object.keys(MESSAGE_MODE) as MessageMode[]

/** First day of next month, as YYYY-MM-DD. */
export function nextMonthStart(): string {
  const [y, m] = today().split('-').map(Number)
  return m === 12 ? `${y + 1}-01-01` : `${y}-${String(m + 1).padStart(2, '0')}-01`
}

/** Is a pause still in effect? Reminders restart on the pause date itself. */
export const isPaused = (t: Pick<Tenant, 'reminders_paused_until'>) => !!t.reminders_paused_until && t.reminders_paused_until > today()

export function messageModeOf(t: Switches): MessageMode {
  if (t.messages_stopped) return 'stopped'
  if (t.excluded_from_reminders || !t.automation_enabled) return 'no_reminders'
  if (isPaused(t)) return t.reminders_paused_until === nextMonthStart() ? 'skip_month' : 'pause'
  return 'auto'
}

/** Short badge text, with the restart date for pauses. */
export function messageModeShort(t: Switches): string {
  const mode = messageModeOf(t)
  if (mode === 'skip_month') return 'Skipping this month'
  if (mode === 'pause') return `Paused till ${date(t.reminders_paused_until)}`
  return { auto: 'Reminders on', no_reminders: 'No reminders', stopped: 'All stopped' }[mode]
}

export function messageModePatch(mode: MessageMode, until?: string): Switches {
  const base = { messages_stopped: false, excluded_from_reminders: false, automation_enabled: true, reminders_paused_until: null }
  if (mode === 'stopped') return { ...base, messages_stopped: true }
  if (mode === 'no_reminders') return { ...base, excluded_from_reminders: true }
  if (mode === 'skip_month') return { ...base, reminders_paused_until: nextMonthStart() }
  if (mode === 'pause') return { ...base, reminders_paused_until: until || null }
  return base
}
