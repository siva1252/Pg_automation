"""Starter templates and reminder steps. Loaded by a data migration and by
``manage.py setup_defaults``; never overwrites rows an admin has edited."""
from datetime import time

PAYMENT_OPTIONS = [{"id": "PAID", "title": "Already Paid"}, {"id": "MORE_TIME", "title": "Need More Time"},
                   {"id": "MESSAGE", "title": "Send a Message"}]
# What older installs stored, so a migration can add option 3 to templates nobody edited.
OLD_PAYMENT_OPTIONS = PAYMENT_OPTIONS[:2]
OLD_INVALID_RESPONSE = "Sorry, I didn't understand that. Please reply with:\n1 - Already Paid\n2 - Need More Time"

TEMPLATES = [
    ("rent_reminder", "Rent reminder",
     "Hi {tenant_name},\n\nYour PG rent reminder.\n\nRoom: {room_number}\nRent: ₹{rent_amount}\n"
     "Due Date: {due_date}\n\nPlease update your payment status:", PAYMENT_OPTIONS),
    ("rent_followup", "Overdue follow-up",
     "Hi {tenant_name},\n\nYour rent of ₹{rent_amount} for {month} (Room {room_number}) was due on {due_date} "
     "and is still pending.\n\nPlease update your payment status:", PAYMENT_OPTIONS),
    ("promise_reminder", "Promised date reminder",
     "Hi {tenant_name},\n\nToday is the date you gave for paying your rent of ₹{rent_amount} for {month} "
     "({promised_date}).\n\nPlease update your payment status:", PAYMENT_OPTIONS),
    ("promise_followup", "Promised date passed",
     "Hi {tenant_name},\n\nYour promised payment date {promised_date} has passed and the rent of "
     "₹{rent_amount} for {month} is still pending.\n\nPlease update your payment status:", PAYMENT_OPTIONS),
    ("no_response_nudge", "Daily reminder (no reply yet)",
     "Hi {tenant_name},\n\nWe haven't heard from you about your rent of ₹{rent_amount} for {month} "
     "(Room {room_number}, due {due_date}).\n\nPlease reply so we know your status:", PAYMENT_OPTIONS),
    ("claim_rejected", "Payment not received (admin checked)",
     "Hi {tenant_name},\n\nWe checked, but we have not received your rent of ₹{rent_amount} for {month} yet. "
     "If you have paid, please share the payment screenshot or reference with the PG office.\n\n"
     "Please update your payment status:", PAYMENT_OPTIONS),
    ("vote_unreadable", "Choice could not be read",
     "Sorry {tenant_name}, we could not read your choice. Please reply with:\n1 - Already Paid\n"
     "2 - Need More Time\n3 - Send a Message", []),
    ("ask_message", "Ask for the tenant's message",
     "Please type your message below (you can also send a photo). The PG admin will read it and get back to you.",
     []),
    ("message_ack", "Message passed to admin",
     "Thank you {tenant_name}. Your message has been sent to the PG admin.", []),
    ("ask_promise_date", "Ask for promised date",
     "Please provide your expected rent payment date in DD-MM-YYYY format (latest {max_promise_date}).", []),
    ("claim_ack", "Payment claim received",
     "Thank you {tenant_name}. We have noted that you paid the rent for {month}. "
     "The PG admin will verify the payment and confirm.", []),
    ("promise_ack", "Promised date received",
     "Thank you {tenant_name}. We have noted {promised_date} as your payment date for the {month} rent.", []),
    ("invalid_date", "Invalid date",
     "Sorry, that date is not valid. Please send a future date in DD-MM-YYYY format, no later than "
     "{max_promise_date}.", []),
    ("invalid_response", "Unsupported reply",
     "Sorry, I didn't understand that. Please reply with:\n1 - Already Paid\n2 - Need More Time\n"
     "3 - Send a Message", []),
    ("no_pending_rent", "No pending rent",
     "Hi {tenant_name}, there is no pending rent on your account right now. Thank you!", []),
    ("opt_out_ack", "Opt-out confirmation",
     "You will no longer receive rent reminders on WhatsApp. Please contact the PG office to turn them back on.",
     []),
]

# (name, trigger, offset_days, send_time, template_key)
STEPS = [
    ("2 days before due date", "DUE_DATE", -2, time(10, 0), "rent_reminder"),
    ("On due date", "DUE_DATE", 0, time(10, 0), "rent_reminder"),
    ("3 days overdue", "DUE_DATE", 3, time(11, 0), "rent_followup"),
    ("7 days overdue", "DUE_DATE", 7, time(11, 0), "rent_followup"),
    ("On promised date", "PROMISED_DATE", 0, time(10, 0), "promise_reminder"),
    ("1 day after promised date", "PROMISED_DATE", 1, time(11, 0), "promise_followup"),
]


def load_defaults(MessageTemplate, ReminderStep, AutomationSettings) -> None:
    AutomationSettings.objects.get_or_create(pk=1)
    by_key = {}
    for key, name, body, options in TEMPLATES:
        tpl, _ = MessageTemplate.objects.get_or_create(key=key, defaults={"name": name, "body": body,
                                                                          "options": options})
        by_key[key] = tpl
    if not ReminderStep.objects.exists():
        for name, trigger, offset, at, key in STEPS:
            ReminderStep.objects.create(name=name, trigger=trigger, offset_days=offset, send_time=at,
                                        template=by_key[key])
