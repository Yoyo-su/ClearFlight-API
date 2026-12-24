from datetime import datetime, timedelta, timezone
from pathlib import Path

import fakeredis
import pytest
import requests

from app.services import faa

LIVE = Path(__file__).parent / "testfiles/faa/live_20261224.xml"
FEED_AT = datetime(
    2026, 12, 24, 13, 42, 21, tzinfo=timezone.utc
)  # the fixture's update time


def feed_at(t: datetime, xml: str | bytes | None = None) -> dict:
    feed = faa.parse(xml if xml is not None else LIVE.read_bytes())
    feed["fetched_at"] = t.isoformat()
    return feed


def doc(*blocks: str) -> str:
    body = "".join(blocks)
    return (
        "<AIRPORT_STATUS_INFORMATION><Update_Time>Thu Dec 24 12:08:17 2026 GMT"
        f"</Update_Time>{body}</AIRPORT_STATUS_INFORMATION>"
    )


def closure(
    arpt: str, reason: str, start="Dec 24 at 10:00 UTC.", reopen="Dec 24 at 18:00 UTC."
) -> str:
    return (
        "<Delay_type><Name>Airport Closures</Name><Airport_Closure_List><Airport>"
        f"<ARPT>{arpt}</ARPT><Reason>{reason}</Reason><Start>{start}</Start>"
        f"<Reopen>{reopen}</Reopen></Airport></Airport_Closure_List></Delay_type>"
    )


def delay(arpt: str, low: str, high: str, kind="Departure") -> str:
    return (
        "<Delay_type><Name>General Arrival/Departure Delay Info</Name>"
        f"<Arrival_Departure_Delay_List><Delay><ARPT>{arpt}</ARPT><Reason>WX</Reason>"
        f'<Arrival_Departure Type="{kind}"><Min>{low}</Min><Max>{high}</Max>'
        "<Trend>Increasing</Trend></Arrival_Departure></Delay>"
        "</Arrival_Departure_Delay_List></Delay_type>"
    )


@pytest.mark.describe("FAA feed parser (recorded 2026-12-24)")
class TestParse:
    @pytest.mark.it(
        "reads the ground stop, delay programme and delays at LGA, JFK and MCO"
    )
    def test_live(self):
        feed = faa.parse(LIVE.read_bytes())
        kinds = sorted((i["airport"], i["kind"]) for i in feed["items"])
        assert kinds == [
            ("JFK", "delay"),
            ("LGA", "delay"),
            ("LGA", "delay_programme"),
            ("LGA", "ground_stop"),
            ("MCO", "delay"),
        ]
        assert feed["updated"] == FEED_AT.isoformat()

    @pytest.mark.it("ignores partial closures (to GA, to VTOL, daily hours)")
    def test_partial_closures(self):
        feed = faa.parse(LIVE.read_bytes())
        assert not [i for i in feed["items"] if i["kind"] == "closure"]

    @pytest.mark.it(
        "counts a whole-airport closure, with or without its NOTAM validity"
    )
    @pytest.mark.parametrize(
        "reason",
        [
            "!ABC 12/001 ABC AD AP CLSD",
            "!ABC 12/001 ABC AD AP CLSD 2612241000-2612241800",
        ],
    )
    def test_whole_closure(self, reason):
        feed = faa.parse(doc(closure("ABC", reason)))
        assert [i["kind"] for i in feed["items"]] == ["closure"]

    @pytest.mark.it("ignores a qualified closure")
    @pytest.mark.parametrize(
        "reason",
        [
            "!ABC 12/001 ABC AD AP CLSD TO NON SKED TRANSIENT GA ACFT",
            "!ABC 12/001 ABC AD AP CLSD EXC PPR",
            "!ABC 12/001 ABC AD AP CLSD DLY 0700-1415 2612220700-2612241415",
            "!ABC 12/001 ABC RWY 04/22 CLSD",
        ],
    )
    def test_qualified_closure(self, reason):
        assert faa.parse(doc(closure("ABC", reason)))["items"] == []

    @pytest.mark.it("counts delays from a maximum of 15 minutes")
    @pytest.mark.parametrize(
        "low, high, counted",
        [
            ("1 minute", "14 minutes", False),
            ("1 minute", "15 minutes", True),
            ("45 minutes", "1 hour and 15 minutes", True),
        ],
    )
    def test_delay_threshold(self, low, high, counted):
        assert bool(faa.parse(doc(delay("ABC", low, high)))["items"]) is counted

    @pytest.mark.it("reads FAA durations")
    @pytest.mark.parametrize(
        "text, value",
        [
            ("34 minutes", 34),
            ("1 hour and 38 minutes", 98),
            ("2 hours", 120),
            ("", None),
            ("soon", None),
        ],
    )
    def test_minutes(self, text, value):
        assert faa.minutes(text) == value

    @pytest.mark.it(
        "dates a closure's start in the latest year not after the feed, and its reopening after the start"
    )
    def test_closure_year(self):
        near = datetime(2026, 12, 24, tzinfo=timezone.utc)
        start = faa.closure_time("May 27 at 18:26 UTC.", near)
        assert start.year == 2026
        assert faa.closure_time("May 28 at 16:00 UTC.", near, start).year == 2026
        late = faa.closure_time("Oct 01 at 16:33 UTC.", near)
        assert faa.closure_time("Jan 01 at 08:00 UTC.", near, late).year == 2027
        assert (
            faa.closure_time("Dec 24 at 20:00 UTC.", near).year == 2026
        )  # a day of slack
        assert faa.closure_time("whenever", near) is None

    @pytest.mark.it("refuses DTDs and entities (XML bombs) and oversized documents")
    @pytest.mark.parametrize(
        "xml",
        [
            '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><AIRPORT_STATUS_INFORMATION>&a;</AIRPORT_STATUS_INFORMATION>',
            "<!doctype AIRPORT_STATUS_INFORMATION><AIRPORT_STATUS_INFORMATION/>",
            "<AIRPORT_STATUS_INFORMATION>"
            + " " * 2_000_000
            + "</AIRPORT_STATUS_INFORMATION>",
        ],
    )
    def test_refused(self, xml):
        with pytest.raises(faa.FaaError):
            faa.parse(xml)

    @pytest.mark.it("refuses documents that aren't UTF-8 (where a DTD could hide)")
    @pytest.mark.parametrize(
        "xml",
        [
            '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE x><AIRPORT_STATUS_INFORMATION/>'.encode(
                "utf-16"
            ),
            b'<?xml version="1.0" encoding="UTF-7"?><AIRPORT_STATUS_INFORMATION>+ADw-!DOCTYPE</AIRPORT_STATUS_INFORMATION>',
            b"<AIRPORT_STATUS_INFORMATION>\xff\xfe</AIRPORT_STATUS_INFORMATION>",
        ],
    )
    def test_not_utf8(self, xml):
        with pytest.raises(faa.FaaError):
            faa.parse(xml)

    @pytest.mark.it("accepts a declared UTF-8 document")
    def test_utf8_declared(self):
        xml = b'<?xml version="1.0" encoding="UTF-8"?>' + LIVE.read_bytes()
        assert faa.parse(xml)["items"]

    @pytest.mark.it("rejects a document that isn't the status feed")
    @pytest.mark.parametrize("xml", ["<html>", "<other/>"])
    def test_unreadable(self, xml):
        with pytest.raises(faa.FaaError):
            faa.parse(xml)


@pytest.mark.describe("FAA sign for one airport")
class TestStrongest:
    @pytest.mark.it(
        "scores the strongest item once: a ground stop at LGA is +3, not a sum"
    )
    def test_lga(self):
        sign = faa.strongest(feed_at(FEED_AT), "LGA", FEED_AT)
        assert (sign["status"], sign["points"], sign["item"]["kind"]) == (
            "present",
            3,
            "ground_stop",
        )

    @pytest.mark.it("picks the strongest item whatever the feed order")
    def test_order(self):
        t = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
        xml = doc(
            delay("ABC", "15 minutes", "30 minutes"),
            closure("ABC", "!ABC 12/001 ABC AD AP CLSD"),
        )
        sign = faa.strongest(feed_at(t, xml), "ABC", t)
        assert (sign["points"], sign["item"]["kind"]) == (3, "closure")

    @pytest.mark.it("scores a delay of 15+ minutes at JFK as +2")
    def test_jfk(self):
        sign = faa.strongest(feed_at(FEED_AT), "JFK", FEED_AT)
        assert (sign["status"], sign["points"]) == ("present", 2)

    @pytest.mark.it(
        "is absent for a US airport with no item, not applicable without an FAA code"
    )
    def test_absent_and_na(self):
        assert faa.strongest(feed_at(FEED_AT), "SFO", FEED_AT)["status"] == "absent"
        assert (
            faa.strongest(feed_at(FEED_AT), None, FEED_AT)["status"] == "not_applicable"
        )

    @pytest.mark.it("is unknown when the feed is missing or 15 minutes old")
    def test_stale(self):
        assert faa.strongest(None, "LGA", FEED_AT)["status"] == "unknown"
        late = FEED_AT + faa.STALE
        assert faa.strongest(feed_at(FEED_AT), "LGA", late)["status"] == "unknown"
        assert (
            faa.strongest(feed_at(FEED_AT), "LGA", late - timedelta(seconds=1))[
                "status"
            ]
            == "present"
        )

    @pytest.mark.it("counts a whole-airport closure only while it is in force")
    @pytest.mark.parametrize(
        "hour, present", [(9, False), (10, True), (17, True), (18, False)]
    )
    def test_closure_in_force(self, hour, present):
        t = datetime(2026, 12, 24, hour, tzinfo=timezone.utc)
        feed = feed_at(t, doc(closure("ABC", "!ABC 12/001 ABC AD AP CLSD")))
        assert (faa.strongest(feed, "ABC", t)["status"] == "present") is present


class Response:
    def __init__(self, status: int, content: bytes = b""):
        self.status_code, self.content = status, content


@pytest.mark.describe("FAA feed fetch and cache")
class TestStatus:
    @pytest.fixture(autouse=True)
    def store(self, monkeypatch):
        from app.services import cache

        self.redis = fakeredis.FakeStrictRedis(decode_responses=True)
        monkeypatch.setattr(cache, "redis_client", self.redis)
        self.cache = {}
        monkeypatch.setattr(faa, "_local_attempt", None)
        monkeypatch.setattr(faa, "_local_feed", None)
        monkeypatch.setattr(faa, "check_cache", lambda k: self.cache.get(k))
        monkeypatch.setattr(
            faa, "cache_response", lambda k, v, ttl: self.cache.__setitem__(k, v)
        )

    @pytest.mark.it("fetches, caches, and reuses the copy for 5 minutes")
    def test_cached(self, monkeypatch):
        calls = []
        monkeypatch.setattr(
            faa.requests,
            "get",
            lambda *a, **k: calls.append(1) or Response(200, LIVE.read_bytes()),
        )
        now = datetime.now(timezone.utc)
        assert faa.status(now)["items"]
        assert faa.status(now + timedelta(minutes=4))["items"] and len(calls) == 1
        self.redis.delete(faa.ATTEMPT_KEY)  # the 5-min attempt claim has expired
        faa.status(now + timedelta(minutes=5, seconds=1))
        assert len(calls) == 2

    @pytest.mark.it(
        "makes at most one upstream attempt per 5 minutes, even when it fails"
    )
    def test_attempt_cap(self, monkeypatch):
        calls = []

        def get(*a, **k):
            calls.append(1)
            raise requests.Timeout()

        monkeypatch.setattr(faa.requests, "get", get)
        now = datetime.now(timezone.utc)
        for minutes in (0, 1, 2, 4):
            assert faa.status(now + timedelta(minutes=minutes)) is None
        assert len(calls) == 1

    @pytest.mark.it(
        "with Redis down, one process still makes at most one attempt per 5 minutes"
    )
    def test_attempt_cap_redis_down(self, monkeypatch):
        import redis

        class Down:
            def set(self, *a, **k):
                raise redis.ConnectionError()

        from app.services import cache

        monkeypatch.setattr(cache, "redis_client", Down())
        monkeypatch.setattr(faa, "_local_attempt", None)
        clock = [1000.0]
        monkeypatch.setattr(faa.time, "monotonic", lambda: clock[0])
        assert faa.may_attempt() and not faa.may_attempt()
        clock[0] += 299
        assert not faa.may_attempt()
        clock[0] += 2
        assert faa.may_attempt()

    @pytest.mark.it("with Redis down, concurrent requests still make only one attempt")
    def test_attempt_cap_concurrent(self, monkeypatch):
        import threading

        import redis

        class Down:
            def set(self, *a, **k):
                raise redis.ConnectionError()

        from app.services import cache

        monkeypatch.setattr(cache, "redis_client", Down())
        results = []
        with faa._local_lock:  # another request is between its check and claim
            t = threading.Thread(target=lambda: results.append(faa.may_attempt()))
            t.start()
            t.join(0.2)
            assert t.is_alive() and results == []  # waits instead of racing
        t.join(2)
        assert results == [True] and not faa.may_attempt()

    @pytest.mark.it("with Redis down, keeps showing this process's last good feed")
    def test_redis_down_keeps_feed(self, monkeypatch):
        import redis

        class Down:
            def set(self, *a, **k):
                raise redis.ConnectionError()

        from app.services import cache

        monkeypatch.setattr(cache, "redis_client", Down())
        monkeypatch.setattr(faa, "check_cache", lambda k: None)
        monkeypatch.setattr(faa, "cache_response", lambda *a: None)
        monkeypatch.setattr(
            faa.requests, "get", lambda *a, **k: Response(200, LIVE.read_bytes())
        )
        now = datetime.now(timezone.utc)
        first = faa.status(now)
        monkeypatch.setattr(
            faa.requests, "get", lambda *a, **k: pytest.fail("refetched")
        )
        assert first and faa.status(now + timedelta(minutes=1)) == first

    @pytest.mark.it(
        "a request finding another's attempt in progress returns the cached copy"
    )
    def test_concurrent(self, monkeypatch):
        monkeypatch.setattr(
            faa.requests, "get", lambda *a, **k: pytest.fail("fetched twice")
        )
        self.redis.set(faa.ATTEMPT_KEY, "1")
        now = datetime.now(timezone.utc)
        old = feed_at(now - timedelta(minutes=6))
        self.cache[faa.CACHE_KEY] = old
        assert faa.status(now) == old

    @pytest.mark.it(
        "keeps the cached copy when a refresh fails, and None with nothing cached"
    )
    @pytest.mark.parametrize(
        "failure", [requests.Timeout(), Response(503), Response(200, b"<html>")]
    )
    def test_refresh_fails(self, monkeypatch, failure):
        def get(*a, **k):
            if isinstance(failure, Exception):
                raise failure
            return failure

        monkeypatch.setattr(faa.requests, "get", get)
        now = datetime.now(timezone.utc)
        assert faa.status(now) is None
        self.redis.delete(faa.ATTEMPT_KEY)  # a real second attempt, not the cap
        old = feed_at(now - timedelta(minutes=10))
        self.cache[faa.CACHE_KEY] = old
        calls = []
        monkeypatch.setattr(
            faa.requests, "get", lambda *a, **k: calls.append(1) or get()
        )
        assert faa.status(now) == old and calls == [1]
