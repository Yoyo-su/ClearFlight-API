"""Delay light and score from live signs of delays (CF-012 design r4 §1, §3).

A pure function of the stored detector state, the time of reading, the FAA
feed and the airport's typical traffic, so it is tested without I/O.
"""

import json
import statistics
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from app.services import faa
from app.services.movements import coverage_mode

VERSION = "v0.1"
TRAFFIC_PATH = Path(__file__).resolve().parent.parent / "data" / "airport-traffic.json"

AIR_VISIBLE_SHARE = 0.8
AIR_VISIBLE_IDS = 5
GROUND_VISIBLE_SHARE = 0.8

CIRCLING_PERIOD = timedelta(minutes=20)
CIRCLING_WATCHED = timedelta(minutes=15)
OPEN_WITHIN = timedelta(seconds=90)  # a window is open if polled this recently
TAXI_PERIOD = timedelta(minutes=30)
TAXI_MIN_MEASURED = 3
TAXI_AMBER_MIN, TAXI_RED_MIN = 25, 40
GA_PERIOD = timedelta(minutes=30)
GA_WATCHED = timedelta(minutes=25)
GA_PRESENT = 2
# §8.3/§3a: the hand review found 3 of 3 real, but the rate bar is met only
# when pooled over all recordings (0.3 per 100 arrivals), not per recording
# (1.9 and 3.2 per 100): information only until the owner decides.
GO_AROUNDS_SCORED = False
TRAFFIC_PERIOD = timedelta(minutes=60)
TRAFFIC_MIN_DAYTIME = timedelta(minutes=45)
TRAFFIC_MIN_EXPECTED = 10
TRAFFIC_LOW_SHARE = 0.25
DAY_START, DAY_END = 6, 23  # local hours
DEFAULT_DAYTIME_SHARE = 0.9

AMBER, RED = 1, 3
LOCAL = ("circling", "taxi_out", "go_arounds", "low_traffic")


def parse(t: str) -> datetime:
    return datetime.fromisoformat(t)


@lru_cache(maxsize=1)
def typical_traffic(path: Path = TRAFFIC_PATH) -> dict:
    data = json.loads(path.read_text())
    return {k: v for k, v in data.items() if not k.startswith("_")}


def sign(kind, status, points=0, basis="", **extra) -> dict:
    return {"kind": kind, "status": status, "points": points, "basis": basis, **extra}


def polls_between(state: dict, start: datetime, end: datetime) -> list[dict]:
    return [
        p
        for p in state.get("signs", {}).get("polls", [])
        if start <= parse(p["t"]) <= end
    ]


def air_visible(polls: list[dict]) -> bool:
    if not polls:
        return False
    seen = sum(1 for p in polls if p["air"])
    ids = {i for p in polls for i in p["air"]}
    return seen / len(polls) >= AIR_VISIBLE_SHARE and len(ids) >= AIR_VISIBLE_IDS


def ground_visible(state: dict, polls: list[dict]) -> bool:
    if not polls or coverage_mode(state)[0] != "surface":
        return False
    return sum(1 for p in polls if p["ground"]) / len(polls) >= GROUND_VISIBLE_SHARE


def events(state: dict, kind: str, start: datetime, end: datetime) -> list[dict]:
    return [
        e for e in state.get("signs", {}).get(kind, []) if start <= parse(e["t"]) <= end
    ]


def circling(state, now, start, watched, elevation_ft=0) -> dict:
    period_start = max(start, now - CIRCLING_PERIOD)
    if elevation_ft is None:
        return sign("circling", "unknown", basis="field elevation unknown")
    if watched < CIRCLING_WATCHED or not air_visible(
        polls_between(state, period_start, now)
    ):
        return sign("circling", "unknown", basis="not measurable here now")
    n = len({e["id"] for e in events(state, "circles", period_start, now)})
    points = 2 if n >= 4 else 1 if n >= 2 else 0
    return sign(
        "circling",
        "present" if points else "absent",
        points,
        f"{n} aircraft circling nearby in the last 20 min",
        count=n,
    )


def taxi_out(state, now, start) -> dict:
    period_start = max(start, now - TAXI_PERIOD)
    timed = [e["minutes"] for e in events(state, "taxi", period_start, now)]
    if (
        not ground_visible(state, polls_between(state, period_start, now))
        or len(timed) < TAXI_MIN_MEASURED
    ):
        return sign("taxi_out", "unknown", basis="not measurable here now")
    median = statistics.median(timed)
    points = 2 if median >= TAXI_RED_MIN else 1 if median >= TAXI_AMBER_MIN else 0
    return sign(
        "taxi_out",
        "present" if points else "absent",
        points,
        f"taxi-out about {round(median)} min over {len(timed)} departures in the last 30 min",
        median_minutes=round(median, 1),  # scored unrounded
        count=len(timed),
    )


def go_arounds(state, now, start, watched) -> dict:
    period_start = max(start, now - GA_PERIOD)
    if watched < GA_WATCHED or not air_visible(polls_between(state, period_start, now)):
        return sign(
            "go_arounds",
            "unknown",
            basis="not measurable here now",
            scored=GO_AROUNDS_SCORED,
        )
    n = len(events(state, "go_arounds", period_start, now))
    present = n >= GA_PRESENT
    return sign(
        "go_arounds",
        "present" if present else "absent",
        1 if present and GO_AROUNDS_SCORED else 0,
        f"{n} go-around{'s' if n != 1 else ''} in the last 30 min"
        + ("" if GO_AROUNDS_SCORED else " (shown for information, not scored yet)"),
        count=n,
        scored=GO_AROUNDS_SCORED,
    )


def daytime_minutes(start: datetime, end: datetime, tz: ZoneInfo) -> list[tuple]:
    """The parts of [start, end] between 06:00 and 23:00 local, minute by minute."""
    spans, t = [], start
    while t < end:
        # Step on whole minutes, so a span starts exactly at 06:00 local.
        nxt = min(end, t.replace(second=0, microsecond=0) + timedelta(minutes=1))
        if DAY_START <= t.astimezone(tz).hour < DAY_END:
            if spans and spans[-1][1] == t:
                spans[-1] = (spans[-1][0], nxt)
            else:
                spans.append((t, nxt))
        t = nxt
    return spans


def low_traffic(state, now, start, airport: dict) -> dict:
    row = typical_traffic().get(airport["code"])
    if row is None or not airport.get("timezone"):
        return sign("low_traffic", "unknown", basis="no published traffic figure")
    spans = daytime_minutes(
        max(start, now - TRAFFIC_PERIOD), now, ZoneInfo(airport["timezone"])
    )
    minutes = sum((b - a).total_seconds() for a, b in spans) / 60
    polls = [p for a, b in spans for p in polls_between(state, a, b)]
    rate = (
        row["movements_per_year"]
        * row.get("daytime_share", DEFAULT_DAYTIME_SHARE)
        / 365
        / ((DAY_END - DAY_START) * 60)
    )
    expected = rate * minutes
    if (
        minutes < TRAFFIC_MIN_DAYTIME.total_seconds() / 60
        or expected < TRAFFIC_MIN_EXPECTED
        or not air_visible(polls)
    ):
        return sign("low_traffic", "unknown", basis="not measurable here now")
    counted = sum(
        1
        for m in state["movements"]
        if any(a <= parse(m["time_to"]) <= b for a, b in spans)
    )
    present = counted < TRAFFIC_LOW_SHARE * expected
    return sign(
        "low_traffic",
        "present" if present else "absent",
        1 if present else 0,
        f"{counted} movements seen in {round(minutes)} min; about {round(expected)} typical "
        f"({row['year']}: {row['movements_per_year']:,} a year)",
        counted=counted,
        expected=round(expected, 1),
    )


def faa_sign(feed, airport: dict, now) -> dict:
    code = airport.get("iata") if airport.get("country_code") == "US" else None
    s = faa.strongest(feed, code, now)
    item = s["item"]
    basis = {
        "present": f"FAA: {item and item['kind'].replace('_', ' ')} ({item and item['detail']})",
        "absent": "FAA: no programme in force",
        "unknown": "FAA status unavailable",
        "not_applicable": "FAA status only covers US airports",
    }[s["status"]]
    return sign("faa", s["status"], s["points"], basis, item=item)


def evaluate(
    state: dict | None, now: datetime, airport: dict, feed: dict | None
) -> dict:
    """The light, score and signs (design §1, §3, §5).

    `state` is the detector state read for the API (an open window is still
    being polled: its last poll is under 90 s old), or None if never watched.
    """
    window = state.get("window") if state else None
    fa = faa_sign(feed, airport, now)
    if window is None:
        local = [sign(k, "unknown", basis="not watched now") for k in LOCAL]
        return result("grey", None, "not_watched", local + [fa], None, now)
    if now - parse(window["to"]) >= OPEN_WITHIN:
        # Not polled for 90 s: the window has ended (§3), whatever the store says.
        local = [sign(k, "unknown", basis="not watched now") for k in LOCAL]
        return result("grey", None, "not_watched", local + [fa], None, now)
    start = parse(window["from"])
    watched = now - start
    local = [
        circling(state, now, start, watched, airport["elevation_ft"]),
        taxi_out(state, now, start),
        go_arounds(state, now, start, watched),
        low_traffic(state, now, start, airport),
    ]
    measured = [
        s
        for s in local
        if s["status"] in ("present", "absent") and s.get("scored", True)
    ]
    win = {
        "from": window["from"],
        "watched_minutes": int(watched.total_seconds() // 60),
    }
    if not measured:
        reason = "not_watched" if watched < CIRCLING_WATCHED else "not_visible"
        return result("grey", None, reason, local + [fa], win, now)
    score = sum(s["points"] for s in local + [fa])
    level = "red" if score >= RED else "amber" if score >= AMBER else "green"
    return result(level, score, None, local + [fa], win, now)


def result(level, score, grey_reason, signs, window, now) -> dict:
    return {
        "level": level,
        "score": score,
        "grey_reason": grey_reason,
        "version": VERSION,
        "signs": signs,
        "window": window,
        "as_of": now.isoformat(),
    }
