"""FAA NAS airport status for US airports (CF-012 design r3 §3, §5).

One public XML feed lists ground stops, ground delay programmes, general
arrival/departure delays and airport closures by FAA code. It is fetched at
most every 5 minutes and cached; an item scores only while the cached feed is
fresh (15 minutes) and the item is in force. One item scores per airport: the
strongest (a stop or whole-airport closure +3, else a programme or a delay of
15+ minutes +2), never a sum.
"""

import logging
import re
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import redis
import requests

from app.core.config import settings
from app.services.cache import cache_response, check_cache

logger = logging.getLogger(__name__)

FAA_URL = "https://nasstatus.faa.gov/api/airport-status-information"
SOURCE = "FAA NAS Status"
CACHE_KEY = "faa:nas-status:v1"
REFRESH = timedelta(minutes=5)
STALE = timedelta(minutes=15)  # an older feed makes the FAA sign unknown
CACHE_TTL_S = int(STALE.total_seconds())
MAX_BYTES = 2_000_000  # the feed is a few kB
DECLARED_ENCODING = re.compile(r"""^\s*<\?xml[^>]*encoding\s*=\s*["']([^"']+)["']""")
UTF8 = {"utf-8", "utf8", "us-ascii", "ascii"}
ATTEMPT_KEY = "faa:nas-status:attempt"  # at most one upstream attempt per 5 min
_local_attempt: float | None = None  # monotonic time, used only if Redis is down
_local_lock = threading.Lock()
_local_feed: dict | None = None  # this process's last good feed
DELAY_MIN = 15  # minutes: a general arrival/departure delay counts from here

STOP, PROGRAMME, DELAY, CLOSURE = "ground_stop", "delay_programme", "delay", "closure"
POINTS = {STOP: 3, CLOSURE: 3, PROGRAMME: 2, DELAY: 2}

# A whole-airport closure: "AD AP CLSD" followed only by the NOTAM's validity
# (10-digit start-end). Any qualifier (TO ..., EXC, DLY hours, a runway or a
# taxiway) means a partial closure, which is ignored (errs towards ignoring).
WHOLE_CLOSURE = re.compile(r"\bAD AP CLSD(\s+\d{10}-\d{10}(EST)?)?\s*$")
MINUTES = re.compile(r"(?:(\d+)\s*hours?)?(?:\s*and\s*)?(?:(\d+)\s*minutes?)?")
FEED_TIME = "%a %b %d %H:%M:%S %Y GMT"
CLOSURE_TIME = re.compile(r"^([A-Z][a-z]{2}) (\d{1,2}) at (\d{2}):(\d{2}) UTC\.?$")


class FaaError(Exception):
    """The FAA feed couldn't be fetched or read."""


def minutes(text: str | None) -> int | None:
    """Minutes from FAA text such as "1 hour and 38 minutes"."""
    if not text:
        return None
    m = MINUTES.fullmatch(text.strip())
    if not m or not any(m.groups()):
        return None
    return int(m.group(1) or 0) * 60 + int(m.group(2) or 0)


def closure_time(
    text: str | None, near: datetime, after: datetime | None = None
) -> datetime | None:
    """ "Dec 22 at 07:00 UTC." has no year. A start is the latest such time not
    after `near` (the feed time, plus a day of slack); a reopening (`after` =
    the start) is the first such time after the start."""
    m = CLOSURE_TIME.match((text or "").strip())
    if not m:
        return None
    month, day, hour, minute = m.groups()
    times = []
    for year in (near.year - 1, near.year, near.year + 1):
        try:
            times.append(
                datetime.strptime(
                    f"{year} {month} {day} {hour}:{minute}", "%Y %b %d %H:%M"
                ).replace(tzinfo=timezone.utc)
            )
        except ValueError:
            continue
    if after is not None:
        return next((t for t in times if t > after), None)
    past = [t for t in times if t <= near + timedelta(days=1)]
    return past[-1] if past else None


def text(el: ET.Element, tag: str) -> str:
    found = el.find(tag)
    return (found.text or "").strip() if found is not None else ""


def parse(xml: str | bytes) -> dict:
    """The feed as {"updated": iso | None, "items": [...]}; raises FaaError."""
    raw = xml.encode() if isinstance(xml, str) else xml
    if len(raw) > MAX_BYTES:
        raise FaaError("too_large")
    try:
        decoded = raw.decode("utf-8")  # UTF-16 and other encodings are refused
    except UnicodeDecodeError as e:
        raise FaaError("not_utf8") from e
    declared = DECLARED_ENCODING.search(decoded[:200])
    if "\x00" in decoded or (declared and declared.group(1).lower() not in UTF8):
        raise FaaError("not_utf8")
    if "<!DOCTYPE" in decoded.upper() or "<!ENTITY" in decoded.upper():
        # No DTD, so no entity expansion or external entities (XML bombs);
        # the FAA feed declares none.
        raise FaaError("declarations_refused")
    try:
        # DTDs and entities were refused above, so B314's attacks can't apply.
        root = ET.fromstring(raw)  # nosec B314
    except ET.ParseError as e:
        raise FaaError("unreadable") from e
    if root.tag != "AIRPORT_STATUS_INFORMATION":
        raise FaaError("unexpected_document")
    try:
        updated = datetime.strptime(text(root, "Update_Time"), FEED_TIME).replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        updated = None
    near = updated or datetime.now(timezone.utc)
    items = []
    for block in root.iter("Delay_type"):
        name = text(block, "Name")
        for el in block.iter("Program"):  # ground stops
            items.append(
                {
                    "airport": text(el, "ARPT"),
                    "kind": STOP,
                    "reason": text(el, "Reason"),
                    "detail": f"until {text(el, 'End_Time')}".strip(),
                }
            )
        for el in block.iter("Ground_Delay"):
            items.append(
                {
                    "airport": text(el, "ARPT"),
                    "kind": PROGRAMME,
                    "reason": text(el, "Reason"),
                    "detail": f"average {text(el, 'Avg')}",
                }
            )
        for el in block.iter("Delay"):
            for ad in el.iter("Arrival_Departure"):
                worst = minutes(text(ad, "Max"))
                if worst is None or worst < DELAY_MIN:
                    continue
                items.append(
                    {
                        "airport": text(el, "ARPT"),
                        "kind": DELAY,
                        "reason": text(el, "Reason"),
                        "detail": f"{(ad.get('Type') or 'traffic').lower()} delays "
                        f"{text(ad, 'Min')}–{text(ad, 'Max')}",
                    }
                )
        if name == "Airport Closures":
            for el in block.iter("Airport"):
                reason = text(el, "Reason")
                if not WHOLE_CLOSURE.search(reason):
                    continue  # partial closure: ignored
                start = closure_time(text(el, "Start"), near)
                reopen = start and closure_time(text(el, "Reopen"), near, start)
                if start is None or reopen is None:
                    continue  # can't tell when it applies: ignored
                items.append(
                    {
                        "airport": text(el, "ARPT"),
                        "kind": CLOSURE,
                        "reason": reason,
                        "detail": f"closed until {reopen.strftime('%d %b %H:%M UTC')}",
                        "start": start.isoformat(),
                        "end": reopen.isoformat(),
                    }
                )
    return {"updated": updated.isoformat() if updated else None, "items": items}


def fetch() -> dict:
    """The feed, parsed, with its fetch time. Raises FaaError."""
    try:
        response = requests.get(
            FAA_URL,
            headers={"User-Agent": settings.METAR_USER_AGENT},
            timeout=settings.PROVIDER_TIMEOUT,
        )
    except requests.RequestException as e:
        raise FaaError(type(e).__name__) from e
    if response.status_code != 200:
        raise FaaError(f"http_{response.status_code}")
    feed = parse(response.content)
    feed["fetched_at"] = datetime.now(timezone.utc).isoformat()
    return feed


def status(now: datetime) -> dict | None:
    """The cached feed, refreshed if older than 5 minutes; None if unavailable.

    A failed refresh keeps the cached copy, which stops counting once it is
    15 minutes old.
    """
    global _local_feed
    # If Redis is down nothing is cached there, so keep this process's last
    # good copy instead (it is shown until it is 15 minutes old).
    cached = check_cache(CACHE_KEY) or _local_feed
    if cached and now - datetime.fromisoformat(cached["fetched_at"]) < REFRESH:
        return cached
    if not may_attempt():
        return cached  # another request is fetching, or one failed recently
    try:
        feed = fetch()
    except FaaError as e:
        logger.warning("FAA status unavailable: %s", e)
        return cached
    _local_feed = feed
    cache_response(CACHE_KEY, feed, CACHE_TTL_S)
    return feed


def may_attempt() -> bool:
    """Claim the one upstream attempt allowed per 5 minutes (successful or
    not, across processes; per process if Redis is down)."""
    from app.services import cache

    try:
        return bool(
            cache.redis_client.set(
                ATTEMPT_KEY, "1", nx=True, ex=int(REFRESH.total_seconds())
            )
        )
    except redis.RedisError:
        # Redis is down: limit this process instead (one attempt per 5 min).
        global _local_attempt
        with _local_lock:  # concurrent requests: only one may pass
            now = time.monotonic()
            if (
                _local_attempt is not None
                and now - _local_attempt < REFRESH.total_seconds()
            ):
                return False
            _local_attempt = now
            return True


def strongest(feed: dict | None, faa_code: str | None, now: datetime) -> dict:
    """The FAA sign for one airport.

    Returns {"status": present|absent|unknown|not_applicable, "points", "item"}.
    """
    if not faa_code:
        return {"status": "not_applicable", "points": 0, "item": None}
    if not feed or now - datetime.fromisoformat(feed["fetched_at"]) >= STALE:
        return {"status": "unknown", "points": 0, "item": None}
    best = None
    for item in feed["items"]:
        if item["airport"] != faa_code:
            continue
        if item["kind"] == CLOSURE and not (
            datetime.fromisoformat(item["start"])
            <= now
            < datetime.fromisoformat(item["end"])
        ):
            continue
        if best is None or POINTS[item["kind"]] > POINTS[best["kind"]]:
            best = item
    if best is None:
        return {"status": "absent", "points": 0, "item": None}
    return {"status": "present", "points": POINTS[best["kind"]], "item": best}
