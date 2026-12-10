# WhatsApp integration: design, risks and the Meta migration

## 1. Which provider, now and later

| Option | Fits today? | Fits the Meta future? | Verdict |
|---|---|---|---|
| **WAHA** (self-hosted Docker HTTP API, engine GOWS) | Yes. REST to send, signed webhooks to receive, QR login, delivery/read acks, own dashboard. | Same shape (HTTP send + webhook), so the switch is small. | **Used now** (`WHATSAPP_PROVIDER=waha`). |
| **Neonize** (Python wrapper of Go `whatsmeow`) | Yes. No extra container. | No. | **Backup** (`WHATSAPP_PROVIDER=neonize`). |
| **pywa** (official Meta Cloud API) | No, there's no QR login for a personal number. | Yes. | **Use it when migrating** (or plain `requests`). |

WAHA and Neonize both use the unofficial "linked device" mechanism, so **the ban risk is the same**.
WAHA was chosen because the WhatsApp connection lives in its own container: restarting or crashing
Django/Celery/the worker never drops the session, login and reconnects are WAHA's job, and its
HTTP + webhook design matches Meta's.

### WAHA setup
- `docker compose up -d waha` (image `devlikeapro/waha:gows`, port bound to 127.0.0.1:3000, session in the
  `waha_sessions` volume, `restart: unless-stopped`).
- `.env`: `WAHA_URL`, `WAHA_API_KEY` (sent as `X-Api-Key`), `WAHA_SESSION=default`,
  `WAHA_WEBHOOK_URL` (how the container reaches Django: `host.docker.internal` locally, `web` in compose),
  `WAHA_WEBHOOK_SECRET` (HMAC-SHA512 signature, header `X-Webhook-Hmac`), dashboard login.
- The worker creates/updates the session itself with the webhook (events `message`, `message.ack`,
  `session.status`) and ignores groups, channels, status and broadcasts.
- Sending still goes through the single worker, one message at a time with the gap + jitter.
- A device unlinked from the phone becomes **Logged out**, the admin is notified, and no QR is shown until
  the admin presses Connect. A stopped session of an already-linked device is restarted automatically.
- If WAHA is down, messages stay queued (never failed) and the dashboard says so.

### Meta Cloud API: "free" vs "subscription"
- **Meta itself has no subscription.** The Cloud API (hosted by Meta) costs nothing to access; you pay
  **per delivered template message**, by category and country.
- **The "subscription" plans** (AiSensy, Interakt, WATI and so on) are BSPs (Business Solution Providers).
  They resell the same API with a dashboard on top and charge a monthly fee plus a markup.
  This project already has its own dashboard, so **connect directly to Meta's Cloud API (no BSP)**.
- Rough India figures as of late 2026 (third-party summaries; **check Meta's official rate card**):
  utility templates ≈ ₹0.115 each, marketing ≈ ₹0.86. Messages a tenant starts, and your replies within
  24 hours, are cheap or free, but Meta changed these rules on 1 Oct 2026, so check the current rules.
  Rent reminders are **utility** templates. 50 tenants × about 4 reminders a month is roughly ₹25 a month.
- You need a Meta Business account, a phone number that is **not** registered on the WhatsApp app,
  and **pre-approved templates** for any message that opens a conversation (all reminders).

## 2. Architecture

```
 Dashboard / API (Django) ──┐            ┌── Celery Beat: ticks every few minutes
                            │            │     dispatch_due_reminders, mark_no_response,
                            ▼            ▼     daily report, monthly records, inbound sweep
                 WhatsAppService.enqueue()  ──► OutboundMessage row (PENDING, idempotency key)
                            │
            provider.dispatch_mode
          ┌─────────────────┴───────────────────┐
     "worker" (WAHA, Neonize)              "direct" (Meta, later)
   Redis list wa:outbox                 Celery task send_outbound_message
          │                                     │
   run_whatsapp_worker  ◄──── one process, the only sender (WAHA: HTTP; Neonize: owns the session)
     claim → eligibility re-check → render → send (rate limited) → SENT/FAILED/UNCERTAIN
     events: QR, connected, disconnected, logged out, ban, message, receipt
          │ incoming message
          ▼
   InboundMessage (unique provider id) ─► Celery process_inbound_message ─► parse ─► rent status
```

Business modules never import Neonize. They call `integrations/whatsapp/services/whatsapp_service.py`.

### Reliability rules built in
- **No duplicates:** each reminder has a unique `idempotency_key` (`rem:<record>:<step>`), enforced by a
  DB constraint. A row can only be claimed once (`PENDING → PROCESSING`). Incoming events are unique on the
  provider message id, and every auto-reply is keyed to the message it answers.
- **Uncertain sends are never retried automatically.** A timeout or a worker crash mid-send gives
  `UNCERTAIN`, plus an admin notification. The admin checks the phone and presses *Mark sent* or *Resend*.
- **Only confirmed failures are retried** (`not connected` and similar), with exponential backoff up to
  `WHATSAPP_MAX_RETRIES`.
- **No blind backlog:** right before each send, the worker checks the current rent status, consent,
  exclusions, global and per-tenant switches, whether the step is still active, and whether the promised
  date has changed. Messages older than `WHATSAPP_MAX_BACKLOG_HOURS` are skipped.
- **While disconnected or paused**, messages stay `PENDING`. They are never dropped or marked failed.
- **Single worker:** a Redis lock stops a second worker from using the same session.
  A `StreamReplaced` event (session opened elsewhere) stops the worker instead of fighting over it.
- **DB is the source of truth:** if Redis is lost, the worker re-scans pending rows every 30 seconds and
  Beat re-processes unprocessed inbound rows.
- **SENT ≠ DELIVERED:** DELIVERED and READ are set only from WhatsApp receipts.
- **Rate limiting:** there is a minimum gap between sends, plus random jitter.

## 3. Tenant conversation

| Tenant sends | Result |
|---|---|
| `1`, `Already Paid`, `Paid` (typed, or tapped in the poll) | Status becomes **Tenant Claims Paid** (never Paid). Queued reminders are cancelled. The admin gets an email and a dashboard notification. The tenant gets an acknowledgement. If the admin then chooses **Set to pending** (money not received), the tenant automatically gets the `claim_rejected` message with the options again. |
| `2`, `Need More Time` (typed, or tapped in the poll) | The admin is alerted, and the tenant is asked for a date (DD-MM-YYYY). Waits `conversation_timeout_hours`. |
| `3`, `Send a Message` (typed, or tapped in the poll) | The tenant is asked to type their message. Whatever they send next (text, or a photo) goes to the admin as an alert, and the tenant gets "sent to the PG admin". The rent status never changes. Waits `conversation_timeout_hours`. |
| a valid future date (within `promise_max_days_ahead`) | Status becomes **Payment Promised** and the date is stored. The admin is notified. Promised-date steps take over. |
| a past, invalid or too-distant date | Asks again. Nothing changes. |
| `STOP` | Consent is removed and the admin is notified. |
| anything else | The options are explained (at most once per 10 minutes). Nothing changes. |
| a poll vote WAHA could not decrypt (`poll.vote.failed`) | The tenant is asked to type `1`, `2` or `3` instead. Nothing changes. |
| any message while the admin has **stopped messages** for this tenant (or the tenant opted out) | Stored, and the admin is alerted. **No reply**, and nothing changes. |
| unknown number | Stored and shown to the admin. **No reply.** |
| own or group messages | Ignored (prevents loops). |

**Stop messages (per tenant).** The *Stop messages* button on a tenant's page sets `messages_stopped`.
Nothing is sent to that tenant after that: reminders, daily follow-ups, automatic replies and manual messages,
including messages already queued (they are skipped at send time). *Resume messages* turns it back on.

**Daily follow-up.** While a month is **No Response**, the tenant gets the `no_response_nudge` message (with the
options) once a day at `daily_followup_time`. It is skipped on a day another reminder already goes out, or when
the tenant wrote to us in the last 24 hours. It stops after `daily_followup_max_days` messages for that month
(0 = no limit), or as soon as the status changes. Set these in Settings → Automation.

**Options as a poll (WAHA).** A normal WhatsApp number can't send buttons, so with WAHA the options go as a
WhatsApp **poll**: the message text first, then a poll whose question is the last line of the template
(e.g. *Please update your payment status:*). The poll's message id is stored on the outbound message, so a
`poll.vote` webhook is matched to the tenant and turned into a reply with that option's id (`PAID`,
`MORE_TIME`, `MESSAGE`). If the poll can't be sent after the text went out, the options follow as a numbered list instead.
Typing `1`, `2` or `3` always works too.

Only an admin can set **Paid** (enforced in `apps/rentals/services.py`). Marking a month Paid cancels that
month's pending reminders only. Every change is written to `RentStatusHistory` and `AuditLog`.

## 4. Neonize-specific notes and risks
- **Unofficial client.** WhatsApp can restrict or ban the number at any time, especially for automated or bulk
  messages, messages to people who haven't saved the number, or many reports. Nothing here guarantees
  the account is safe. Use a **dedicated number**, message only tenants who **consented**
  (`whatsapp_consent`), keep the volume low, and treat Neonize as **demo only**.
- **Hidden sender IDs (LIDs).** WhatsApp increasingly sends a hidden ID instead of a phone number.
  The provider uses `SenderAlt` or the stored LID→phone mapping. If neither resolves, the message shows
  as "unknown sender".
- **Buttons** are unreliable on non-business linked devices, so options are sent as a numbered list
  (`1. Already Paid`, `2. Need More Time`). With Meta they become real reply buttons (`PAID` / `MORE_TIME`),
  which the parser already understands.
- **Session files** live in `WHATSAPP_SESSION_DIR` (default `var/whatsapp/`, git-ignored). Anyone with this
  file can act as your WhatsApp account. Keep it private, back it up securely, and never commit it.
  *Unlink device* in the dashboard logs out and deletes it.
- **The QR code** is kept only in Redis with a 60-second expiry, served only to staff users, and never logged.
- **The phone that owns the number** must open WhatsApp at least about every 14 days, or linked devices are
  logged out.

## 5. Neonize vs Meta: behaviour differences

| | Neonize | Meta Cloud API |
|---|---|---|
| Login | QR scan, session file | Permanent access token + Phone Number ID |
| Process model | One long-running worker | Stateless HTTPS from Celery; webhooks for incoming messages |
| Starting a conversation | Any text | **Approved template** only (outside the 24-hour window) |
| Free-form text | Any time | Only within 24 hours of the tenant's last message |
| Buttons | Numbered text (WAHA: a tappable poll) | Native reply buttons |
| Receipts | delivered/read (whatsmeow `Receipt`) | `sent` / `delivered` / `read` / `failed` webhooks |
| Incoming | `MessageEv` event | `messages[]` webhook (verify `X-Hub-Signature-256` with the app secret) |
| Ban risk | Real | Official (quality rating and messaging limits apply instead) |

## 6. Migrating to Meta Cloud API: exact steps
1. Create a Meta Business account and a WhatsApp Business App. Add a phone number that is not on the
   WhatsApp app. Create a System User with a permanent token (`whatsapp_business_messaging`,
   `whatsapp_business_management`).
2. Create templates in WhatsApp Manager that match `rent_reminder`, `rent_followup`, `promise_reminder` and
   `promise_followup` (category **Utility**, with quick-reply buttons *Already Paid* / *Need More Time*).
   After approval, fill in `meta_template_name` / `meta_template_language` on each `MessageTemplate`.
3. `pip install pywa` and implement `integrations/whatsapp/providers/meta_provider.py`:
   - `send_text_message` → text message (auto-replies happen inside the 24-hour window);
   - for automated reminders, send the approved template with body parameters, mapped from
     `apps/reminders/templating.context_for`;
   - `send_interactive_message` → reply buttons with ids `PAID` / `MORE_TIME`;
   - `process_incoming_message(payload)` → `IncomingMessage` (`wa_id` → `from_phone`, button reply id →
     `button_reply_id`).
4. Replace the `meta_webhook` placeholder in `integrations/whatsapp/views.py`:
   GET verifies `hub.verify_token`. POST checks the signature, then
   `record_incoming()` + `process_inbound_message.delay()` for messages, and
   `whatsapp_service.apply_status_update()` for statuses. Register
   `https://<your-domain>/api/whatsapp/webhook/meta/` in the Meta app.
5. Set `WHATSAPP_PROVIDER=meta` and the `META_*` variables. Stop `run_whatsapp_worker`.
   Celery workers now send directly (`dispatch_mode = "direct"`).
6. In `apps/reminders/eligibility.py`, pass the template name and parameters for automated types when the
   provider is Meta.

Nothing else changes: rent records, tenants, the reminder schedule, follow-ups, reply handling,
verification, the dashboard, email reports and audit logs are all provider-neutral.
