# PG Rent Automation

Django + Celery + Redis + PostgreSQL app that tracks monthly PG rent, sends WhatsApp reminders,
understands tenant replies ("1 Already Paid" / "2 Need More Time" + promised date), and lets an admin
verify payments. WhatsApp runs through **WAHA** (a self-hosted Docker container, unofficial) today, with
**Neonize** as a backup, behind a provider interface ready for the **official Meta Cloud API**. Design, risks and the migration steps are in
[docs/WHATSAPP.md](docs/WHATSAPP.md).

## Processes

| Process | Command | Count |
|---|---|---|
| API + built frontend | `python manage.py runserver` | 1+ |
| Frontend dev server (hot reload) | `cd frontend; npm run dev` → http://127.0.0.1:5173 | dev only |
| Celery worker | `celery -A config worker -l info --pool=solo` (Windows) | 1+ |
| Celery Beat | `celery -A config beat -l info` | **exactly 1** |
| WhatsApp worker | `python manage.py run_whatsapp_worker` (sends queued messages, rate limited) | **exactly 1** (enforced by a Redis lock) |
| WAHA (WhatsApp connection) | `docker compose up -d waha` → dashboard http://127.0.0.1:3000/dashboard | 1 |
| Redis | `docker run -d --name pg_rent_redis -p 6390:6379 redis:7-alpine` | 1 |

No browser or WhatsApp Web window is needed. The machine running WAHA and the worker must stay on and online.
WAHA posts tenant replies and delivery/read ticks to `/api/whatsapp/webhook/waha/`, signed with
`WAHA_WEBHOOK_SECRET` (HMAC-SHA512); unsigned calls are rejected. To use Neonize instead, set
`WHATSAPP_PROVIDER=neonize` and restart the worker.

## Setup (Windows, local)

```powershell
cd C:\Users\VivekNookala\Desktop\pg_rent_automation
python -m venv venv
.\venv\Scripts\pip install -r requirements.txt
copy .env.example .env          # then fill in DB_*, SMTP_*, ADMIN_NOTIFICATION_EMAILS
.\venv\Scripts\python manage.py migrate
.\venv\Scripts\python manage.py createsuperuser
.\venv\Scripts\python manage.py seed_demo --phone 98XXXXXXXX   # optional: demo PG + you as a tenant
```

Frontend (React + Vite + TypeScript + Tailwind + TanStack Query):
```powershell
cd frontend
npm install
npm run dev      # development: http://127.0.0.1:5173 (proxies /api to Django on :8000)
npm run build    # production: Django serves the build at http://127.0.0.1:8000
```

Then run each process from the table above in its own terminal.

## Using it

Everything is done in the React admin. Django admin (`/admin/`) stays only as a superuser fallback.

1. **Settings → PG details:** your PG's name, address, contact number and UPI ID. One installation manages one PG.
   **Rooms:** add rooms and beds. **Tenants:** add tenants (tick *WhatsApp consent*); a full room can't take another tenant.
2. **Connect WhatsApp:** open *WhatsApp* → **Connect** → scan the QR with WhatsApp → *Linked devices*.
   The session is saved in `var/whatsapp/`, so restarts reconnect without a QR.
3. **Test message:** on the same page, under *Send a test message*. Its status shows under *Messages*.
4. **Settings:** reminder schedule, message templates with live preview, and automation rules.
5. **Turn automation on:** *WhatsApp* → **Enable automation**. Use Pause/Resume any time.
6. **Change a tenant's rent status** from the Rent list, the tenant's profile or the Overview:
   - **Record payment / Verify payment**: received date, UPI / cash / bank, reference. The only way rent becomes Paid.
   - **Promised date**: the tenant told you by phone when they'll pay; reminders follow that date.
   - **Not received / Back to pending**: reminders resume. Reopening a Paid month needs a superuser.
   Each tenant's profile has tabs: Overview, Rent history, WhatsApp chat and Activity.

### Try the full workflow with your own phone
1. `seed_demo --phone <your number>`, connect WhatsApp with a **different** number (the PG's),
   and enable automation.
2. To get a reminder now, go to *Settings → Reminder schedule* and set the *On due date* step's time to a few minutes ahead.
   Or open the rent record and set its due date to today.
3. Reply `1` → the record becomes *Tenant Claims Paid*, you get an email, and the dashboard shows it.
   Or reply `2`, then a date such as `20-12-2026` → *Payment Promised*.
4. Verify it in *Rent review*. Further reminders for that month stop. Next month is unaffected.

## Tests

```powershell
.\venv\Scripts\python manage.py test tests
```
87 tests cover outgoing messages, eligibility, scheduling, incoming replies, the rent workflow,
the WAHA and Neonize event parsers, the signed WAHA webhook, send classification, and every admin API with its permissions. They use a fake
provider and never send real WhatsApp messages.

## Docker

`docker compose up -d --build` builds the frontend and starts web, celery_worker, celery_beat, whatsapp_worker, waha and redis.
Every service has `restart: unless-stopped`, so everything comes back after a reboot.
Postgres is expected on the host (set `DB_HOST=host.docker.internal`), or start the bundled one with
`docker compose --profile db up -d` and `DB_HOST=db`. The WhatsApp login is kept in the `waha_sessions`
volume (WAHA) or `whatsapp_session` (Neonize). Never scale `whatsapp_worker` or `celery_beat` above 1.

## Environment variables
See `.env.example`. Secrets live only in `.env` (git-ignored). The `META_*` variables are only needed for
`WHATSAPP_PROVIDER=meta`. `WAHA_*` are needed for `waha`.

## Layout
```
apps/core          audit log, admin notifications, phone normalisation
apps/rentals       PG, Room, Tenant, RentRecord, status history, status-change service (only admin -> PAID)
apps/reminders     automation settings, message templates, reminder steps, scheduler, eligibility, daily report
apps/api           JSON API for the React admin (session auth + CSRF, admin only)
frontend/          React admin (Vite, TypeScript, Tailwind; tokens in src/styles/globals.css)
integrations/whatsapp
  providers/       base interface, waha_provider, neonize_provider, meta_provider (placeholder)
  services/        whatsapp_service (outbound), incoming_message_service, message_parser, tenant_matcher, control,
                   waha_webhook (signed WAHA events)
  workers/         base (queue, lock, rate limit), waha_worker, neonize_worker
  events/          neonize event handlers
  bus.py           Redis hand-off between Django/Celery and the worker
```
