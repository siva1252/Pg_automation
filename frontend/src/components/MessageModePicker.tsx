import { addDays, date, today } from '@/lib/format'
import { MESSAGE_MODE, MESSAGE_MODES, nextMonthStart, type MessageMode } from '@/lib/messageMode'

/** Radio cards for every option; "Pause until a date" shows a date field when picked. */
export function MessageModePicker({ value, until, onChange, name = 'message-mode' }: {
  value: MessageMode; until: string; onChange: (mode: MessageMode, until: string) => void; name?: string
}) {
  const tomorrow = addDays(today(), 1)
  return (
    <div className="space-y-2" role="radiogroup">
      {MESSAGE_MODES.map((m) => (
        <label key={m} className="cs-choice" data-checked={value === m}>
          <input type="radio" name={name} checked={value === m} onChange={() => onChange(m, m === 'pause' ? (value === 'pause' && until ? until : addDays(today(), 7)) : until)} />
          <span className="min-w-0 flex-1">
            <span className="block font-semibold">{MESSAGE_MODE[m].label}</span>
            <span className="cs-caption block">
              {m === 'skip_month' ? `${MESSAGE_MODE[m].help.split('.')[0]}. Reminders start again on ${date(nextMonthStart())}.` : MESSAGE_MODE[m].help}
            </span>
            {m === 'pause' && value === 'pause' && (
              <span className="mt-3 block max-w-48">
                <span className="cs-label">Start reminders again on</span>
                <input type="date" className="cs-input" aria-label="Start reminders again on" min={tomorrow} required value={until}
                  onChange={(e) => onChange('pause', e.target.value)} />
              </span>
            )}
          </span>
        </label>
      ))}
    </div>
  )
}
