"""Turns a tenant's reply into an intent. Deliberately strict: anything we are not
sure about is UNKNOWN, so we never change rent status on a guess.
(For example "not paid" must not count as "paid".)"""
import re
from dataclasses import dataclass
import datetime as dt

PAID, MORE_TIME, STOP, DATE, UNKNOWN = "PAID", "MORE_TIME", "STOP", "DATE", "UNKNOWN"
MESSAGE = "MESSAGE"           # option 3: the tenant wants to write something to the admin
VOTE_FAILED = "VOTE_FAILED"   # a poll vote WhatsApp delivered but WAHA could not decrypt

_PAID = {"1", "already paid", "paid", "1 already paid", "i have paid", "i paid", "payment done", "paid already"}
_MORE_TIME = {"2", "need more time", "more time", "2 need more time", "need time"}
_MESSAGE = {"3", "3 send a message", "send a message", "send message", "message", "other"}
_STOP = {"stop", "unsubscribe", "stop reminders"}
_BUTTON_IDS = {"PAID": PAID, "MORE_TIME": MORE_TIME, "MESSAGE": MESSAGE}
_DATE_RE = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$")


@dataclass
class ParsedReply:
    intent: str
    date: dt.date | None = None
    date_error: str = ""


def _normalise(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[^\w\s/.-]", " ", text)     # drop emoji/punctuation except date separators
    text = re.sub(r"(?<=\d)[.)]\s*(?=[a-z])", " ", text)  # "1. already paid" / "1) paid" -> "1 already paid"
    return re.sub(r"\s+", " ", text).strip(" .")


def parse_date(text: str) -> tuple[dt.date | None, str]:
    m = _DATE_RE.match(text.strip())
    if not m:
        return None, "format"
    day, month, year = (int(g) for g in m.groups())
    try:
        return dt.date(year, month, day), ""
    except ValueError:
        return None, "invalid"


def parse_reply(text: str, button_reply_id: str = "") -> ParsedReply:
    if button_reply_id in _BUTTON_IDS:
        return ParsedReply(_BUTTON_IDS[button_reply_id])
    if button_reply_id == VOTE_FAILED:
        return ParsedReply(VOTE_FAILED)
    norm = _normalise(text or "")
    if norm in _PAID:
        return ParsedReply(PAID)
    if norm in _MORE_TIME:
        return ParsedReply(MORE_TIME)
    if norm in _MESSAGE:
        return ParsedReply(MESSAGE)
    if norm in _STOP:
        return ParsedReply(STOP)
    d, err = parse_date(norm)
    if d or err == "invalid":
        return ParsedReply(DATE, date=d, date_error=err)
    return ParsedReply(UNKNOWN)
