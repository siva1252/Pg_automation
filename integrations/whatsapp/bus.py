"""Redis channel between the Django/Celery processes and the WhatsApp worker.

Only ids and commands travel through Redis. The database stays the source of
truth, so losing Redis loses nothing: the worker re-scans pending rows.
"""
import json
import socket
import os

import redis
from django.conf import settings

OUTBOX_KEY = "wa:outbox"          # list of OutboundMessage ids to send
CONTROL_KEY = "wa:control"        # list of admin commands for the worker
QR_KEY = "wa:qr"                  # current pairing QR payload (short TTL, never stored in DB)
LOCK_KEY = "wa:worker:lock"       # single-instance lock for the Neonize worker
QR_TTL_SECONDS = 60
LOCK_TTL_SECONDS = 30

COMMANDS = {"connect", "disconnect", "reconnect", "logout"}

_client = None


def r() -> redis.Redis:
    global _client
    if _client is None:
        _client = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True, socket_timeout=10)
    return _client


def push_outbox(message_id: int) -> None:
    r().rpush(OUTBOX_KEY, message_id)


def push_control(command: str, **payload) -> None:
    if command not in COMMANDS:
        raise ValueError(f"Unknown command {command}")
    r().rpush(CONTROL_KEY, json.dumps({"command": command, **payload}))


def set_qr(code: str) -> None:
    r().set(QR_KEY, code, ex=QR_TTL_SECONDS)


def get_qr() -> str | None:
    return r().get(QR_KEY)


def clear_qr() -> None:
    r().delete(QR_KEY)


def worker_identity() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def acquire_worker_lock(identity: str) -> bool:
    return bool(r().set(LOCK_KEY, identity, nx=True, ex=LOCK_TTL_SECONDS))


def refresh_worker_lock(identity: str) -> bool:
    """Extend the lock only if we still own it (atomic)."""
    script = ("if redis.call('get', KEYS[1]) == ARGV[1] then "
              "return redis.call('expire', KEYS[1], ARGV[2]) else return 0 end")
    return bool(r().eval(script, 1, LOCK_KEY, identity, LOCK_TTL_SECONDS))


def release_worker_lock(identity: str) -> None:
    script = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"
    r().eval(script, 1, LOCK_KEY, identity)


def is_available() -> bool:
    try:
        return bool(r().ping())
    except redis.RedisError:
        return False
