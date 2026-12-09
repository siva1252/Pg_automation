"""Django settings for the PG Rent Automation project.

All secrets and environment-specific values come from environment variables
(.env in development). Nothing sensitive is hardcoded here.
"""
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env.bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["127.0.0.1", "localhost"])
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "rest_framework",
    "apps.core",
    "apps.rentals",
    "apps.reminders",
    "integrations.whatsapp",
    "apps.api",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("DB_NAME", default="pg"),
        "USER": env("DB_USER", default="postgres"),
        "PASSWORD": env("DB_PASSWORD", default=""),
        "HOST": env("DB_HOST", default="127.0.0.1"),
        "PORT": env("DB_PORT", default="5432"),
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-in"
TIME_ZONE = env("TIME_ZONE", default="Asia/Kolkata")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
# The React build (frontend/dist) is served under /static/app/ ; index.html is served by config.spa.
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"
STATICFILES_DIRS = [("app", FRONTEND_DIST)] if FRONTEND_DIST.exists() else []
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "/login"

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SAMESITE = SESSION_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
# Production (DEBUG off): HTTPS only. Behind a proxy, set SECURE_PROXY_SSL_HEADER as needed.
SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=not DEBUG)
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=0 if DEBUG else 3600)
SECURE_CONTENT_TYPE_NOSNIFF = True

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAdminUser"],
    "DEFAULT_PAGINATION_CLASS": "apps.api.pagination.Pagination",
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}

# ---------------- Redis / Celery ----------------
REDIS_URL = env("REDIS_URL", default="redis://127.0.0.1:6390/0")
CELERY_BROKER_URL = env("CELERY_BROKER_URL", default="redis://127.0.0.1:6390/1")
CELERY_RESULT_BACKEND = None
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_ALWAYS_EAGER = env.bool("CELERY_TASK_ALWAYS_EAGER", default=False)
REMINDER_DISPATCH_INTERVAL_SECONDS = env.int("REMINDER_DISPATCH_INTERVAL_SECONDS", default=300)

CELERY_BEAT_SCHEDULE = {
    # The beat only *ticks*. What is eligible, and when, is decided from the
    # reminder configuration stored in the database (editable in the dashboard).
    "dispatch-reminders": {
        "task": "apps.reminders.tasks.dispatch_due_reminders",
        "schedule": REMINDER_DISPATCH_INTERVAL_SECONDS,
    },
    "ensure-monthly-rent-records": {
        "task": "apps.rentals.tasks.ensure_monthly_rent_records",
        "schedule": 3600,
    },
    "daily-report": {
        "task": "apps.reminders.tasks.send_daily_report_if_due",
        "schedule": 600,
    },
    "sweep-unprocessed-inbound": {
        "task": "integrations.whatsapp.tasks.sweep_unprocessed_inbound",
        "schedule": 120,
    },
    "mark-no-response": {
        "task": "apps.reminders.tasks.mark_no_response",
        "schedule": 1800,
    },
}

# ---------------- Email ----------------
EMAIL_BACKEND = env("EMAIL_BACKEND", default="django.core.mail.backends.smtp.EmailBackend")
EMAIL_HOST = env("SMTP_HOST", default="smtp.gmail.com")
EMAIL_PORT = env.int("SMTP_PORT", default=587)
EMAIL_HOST_USER = env("SMTP_USER", default="")
EMAIL_HOST_PASSWORD = env("SMTP_PASS", default="")
EMAIL_USE_TLS = True
EMAIL_TIMEOUT = 20
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default=EMAIL_HOST_USER or "noreply@localhost")
ADMIN_NOTIFICATION_EMAILS = env.list("ADMIN_NOTIFICATION_EMAILS", default=[])
# Where links in emails point (the React admin).
# Name used when the PG record is first created; edit it later in Settings → PG details.
PG_NAME = env("PG_NAME", default="My PG")
FRONTEND_URL = env("FRONTEND_URL", default="http://127.0.0.1:8000")

# ---------------- WhatsApp ----------------
WHATSAPP_PROVIDER = env("WHATSAPP_PROVIDER", default="neonize")
WHATSAPP_SESSION_DIR = BASE_DIR / env("WHATSAPP_SESSION_DIR", default="var/whatsapp")
DEFAULT_COUNTRY_CODE = env("DEFAULT_COUNTRY_CODE", default="91")
WHATSAPP_SEND_MIN_INTERVAL_SECONDS = env.float("WHATSAPP_SEND_MIN_INTERVAL_SECONDS", default=4)
WHATSAPP_SEND_JITTER_SECONDS = env.float("WHATSAPP_SEND_JITTER_SECONDS", default=3)
WHATSAPP_MAX_BACKLOG_HOURS = env.int("WHATSAPP_MAX_BACKLOG_HOURS", default=12)
WHATSAPP_MAX_RETRIES = env.int("WHATSAPP_MAX_RETRIES", default=3)

# WAHA (self-hosted WhatsApp HTTP API in Docker). Used when WHATSAPP_PROVIDER=waha.
WAHA_URL = env("WAHA_URL", default="http://127.0.0.1:3000")
WAHA_API_KEY = env("WAHA_API_KEY", default="")
WAHA_SESSION = env("WAHA_SESSION", default="default")
# Where WAHA posts events. From inside Docker, 127.0.0.1 is the container itself:
# use host.docker.internal (Django on this PC) or the compose service name (web).
WAHA_WEBHOOK_URL = env("WAHA_WEBHOOK_URL", default="")
WAHA_WEBHOOK_SECRET = env("WAHA_WEBHOOK_SECRET", default="")
WAHA_TIMEOUT_SECONDS = env.float("WAHA_TIMEOUT_SECONDS", default=30)
if WAHA_WEBHOOK_URL:
    # WAHA calls Django by this host name (host.docker.internal / web): accept it.
    from urllib.parse import urlparse as _urlparse
    _hook_host = _urlparse(WAHA_WEBHOOK_URL).hostname
    if _hook_host and _hook_host not in ALLOWED_HOSTS and "*" not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_hook_host)

# Meta Cloud API (future). Read lazily by the Meta provider only; never required for Neonize.
META_ACCESS_TOKEN = env("META_ACCESS_TOKEN", default="")
META_PHONE_NUMBER_ID = env("META_PHONE_NUMBER_ID", default="")
META_BUSINESS_ACCOUNT_ID = env("META_BUSINESS_ACCOUNT_ID", default="")
META_WEBHOOK_VERIFY_TOKEN = env("META_WEBHOOK_VERIFY_TOKEN", default="")
META_APP_SECRET = env("META_APP_SECRET", default="")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"std": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "std"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        # whatsmeow/neonize can be chatty and may print session details at DEBUG.
        "whatsmeow": {"level": "WARNING"},
        "neonize": {"level": "WARNING"},
    },
}
