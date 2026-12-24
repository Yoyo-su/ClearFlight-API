"""Live signs of delays, recorded per usable poll (CF-012 design r3 §3-§4).

Called by the movement detector once per usable poll, inside the same
single-flight section and Redis state (P6: nothing is polled for this). It
keeps, under state["signs"]:
- "polls": per-poll visibility for the last hour (up to 5 airborne ids, and
  ground fixes), so each sign's own period can be checked (§3 visibility);
- "ac": per-aircraft working state, cleared at every window break, so no
  circle, parked spell or go-around candidate spans a break;
- events for the last hour: "circles", "taxi" (taxi-out minutes) and
  "go_arounds".
Scoring is in app/services/disruption.py.
"""

from datetime import datetime, timedelta

from app.services import runways
from app.services.positions import FeedResult, Target, distance_nm

KEEP = timedelta(hours=1)
MAX_FIX_GAP = timedelta(seconds=90)

# Circling (§3)
CIRCLE_MIN_AGL_FT = 2000
CIRCLE_SPAN = timedelta(minutes=10)
CIRCLE_DEG = 360.0
REVERSAL_DEG = 90.0
LIGHT_CATEGORIES = {"A1", "A2", "A7"}  # light, small, rotorcraft: not counted
ATTRIBUTION_RANGE_NM = 25.0

# Taxi-out (§3)
STILL_KT = 3
PARKED = timedelta(minutes=5)
PARKED_LATER = timedelta(minutes=15)  # a still spell that isn't the first
PARKED_RUNWAY_NM = 0.15  # hold-short lines and queues sit within ~0.1 nm (r4)
GROUND_GAP = timedelta(minutes=3)

# Go-arounds (§3a)
GA_DESCENT_FPM = -300
GA_LOW_AGL_FT = 800
GA_NEAR_NM = 3.0
GA_CLIMB_AGL_FT = 1500
GA_WITHIN = timedelta(minutes=5)
GA_ALIGN_DEG = 30.0
AIR_IDS_PER_POLL = 5


def iso(t: datetime) -> str:
    return t.isoformat()


def parse(t: str) -> datetime:
    return datetime.fromisoformat(t)


def empty() -> dict:
    return {"polls": [], "ac": {}, "circles": [], "taxi": [], "go_arounds": []}


def signed_turn(a: float, b: float) -> float:
    """Change in track from a to b, -180..180 (positive = right turn)."""
    return (b - a + 540) % 360 - 180


def attribute_circle(lat: float, lon: float, ctx) -> bool:
    """True if the nearest airport with scheduled service (or this airport)
    within range is the viewed one."""
    places = list(getattr(ctx, "scheduled_nearby", ())) or []
    best_code, best_d = ctx.code, distance_nm(lat, lon, ctx.latitude, ctx.longitude)
    if best_d > ATTRIBUTION_RANGE_NM:
        return False
    for p in places:
        d = distance_nm(lat, lon, p.latitude, p.longitude)
        if d < best_d:
            best_code, best_d = p.code, d
    return best_code == ctx.code


def update(
    state: dict,
    result: FeedResult,
    ctx,
    first_of_window: bool,
    departures: dict[str, datetime],
) -> None:
    """Record one usable poll. `departures`: aircraft id -> take-off time for
    observed departures recorded at this poll (taxi-out end)."""
    signs = state.setdefault("signs", empty())
    t = result.observed_at
    if first_of_window:
        signs["ac"] = {}  # nothing spans a window break
    elev = ctx.elevation_ft
    air_ids, ground = [], 0
    present = set()
    for target in result.targets:
        if target.category == "A7":
            continue
        present.add(target.id)
        ac = signs["ac"].setdefault(target.id, {})
        if target.on_ground:
            ground += 1
            if "last_t" not in ac and not first_of_window:
                _appeared_on_ground(ac, target, t, ctx)
            _ground_fix(ac, target, t, ctx)
            ac.pop("turns", None)
            ac.pop("ga", None)
        elif target.altitude_ft is not None:
            air_ids.append(target.id)
            _circling(signs, ac, target, t, ctx, elev)
            _go_around(signs, ac, target, t, ctx, elev)
        ac["last_t"] = iso(t)
        ac["last_track"] = target.track_deg
        if target.id in departures and ac.get("parked_end"):
            taxi = (departures[target.id] - parse(ac["parked_end"])).total_seconds()
            signs["taxi"].append(
                {"id": target.id, "t": iso(t), "minutes": round(taxi / 60, 1)}
            )
            ac.pop("parked_end", None)
    signs["polls"].append(
        {"t": iso(t), "air": sorted(air_ids)[:AIR_IDS_PER_POLL], "ground": ground}
    )
    trim(signs, t)


def _appeared_on_ground(ac: dict, target: Target, t: datetime, ctx) -> None:
    """First seen on the ground during the watch, away from the runways: its
    transponder usually comes on at pushback, so the taxi starts here (r4).
    Aircraft present when the watch began aren't timed this way."""
    near = runways.centreline_nm(ctx.code, target.latitude, target.longitude)
    if near is None or near > PARKED_RUNWAY_NM:
        ac["parked_end"] = iso(t)
        if (target.ground_speed_kt or 0) >= STILL_KT:
            ac["had_still"] = True  # already taxiing: a later stop isn't the stand


def _ground_fix(ac: dict, target: Target, t: datetime, ctx) -> None:
    last_ground = ac.get("last_ground")
    if last_ground and t - parse(last_ground) > GROUND_GAP:
        for k in ("parked_end", "still_since", "had_still"):
            ac.pop(k, None)  # a ground gap: the taxi can't be timed
    gap = last_ground and t - parse(last_ground) > GROUND_GAP
    ac["last_ground"] = iso(t)
    speed = target.ground_speed_kt
    if speed is None or gap:
        ac.pop("still_since", None)  # continuity broken: the spell restarts
        if speed is None:
            return
    if speed < STILL_KT:
        since = ac.setdefault("still_since", iso(t))
        spell = t - parse(since)
        needed = PARKED_LATER if ac.get("had_still") else PARKED
        near = runways.centreline_nm(ctx.code, target.latitude, target.longitude)
        if spell >= needed and (near is None or near > PARKED_RUNWAY_NM):
            ac["parked_end"] = iso(t)  # parked; the taxi starts after this
    else:
        if "still_since" in ac:
            ac["had_still"] = True
        ac.pop("still_since", None)


def _circling(signs: dict, ac: dict, target: Target, t: datetime, ctx, elev) -> None:
    if (
        target.category in LIGHT_CATEGORIES
        or target.track_deg is None
        or target.altitude_ft - (elev or 0) <= CIRCLE_MIN_AGL_FT
    ):
        ac.pop("turns", None)
        return
    last_t, last_track = ac.get("last_t"), ac.get("last_track")
    if (
        last_t is None
        or last_track is None
        or t - parse(last_t) > MAX_FIX_GAP
        or "turns" not in ac
    ):
        ac["turns"] = {"inc": [], "rev": 0.0}
        if last_t is None or last_track is None or t - parse(last_t) > MAX_FIX_GAP:
            return
    turns = ac["turns"]
    d = signed_turn(last_track, target.track_deg)
    net = sum(i[1] for i in turns["inc"])
    if net and d and (d > 0) != (net > 0):
        turns["rev"] += abs(d)
        if turns["rev"] > REVERSAL_DEG:
            turns["inc"], turns["rev"] = [], 0.0  # a reversal: start again
    else:
        turns["rev"] = 0.0
    turns["inc"].append([iso(t), d, target.latitude, target.longitude])
    turns["inc"] = [i for i in turns["inc"] if t - parse(i[0]) <= CIRCLE_SPAN]
    if abs(sum(i[1] for i in turns["inc"])) >= CIRCLE_DEG:
        lat = sum(i[2] for i in turns["inc"]) / len(turns["inc"])
        lon = sum(i[3] for i in turns["inc"]) / len(turns["inc"])
        if attribute_circle(lat, lon, ctx):
            signs["circles"].append(
                {"id": target.id, "t": iso(t), "lat": lat, "lon": lon}
            )
        turns["inc"], turns["rev"] = [], 0.0


def _go_around(signs: dict, ac: dict, target: Target, t: datetime, ctx, elev) -> None:
    if elev is None:
        return
    last_t = ac.get("last_t")
    if (
        target.vertical_rate_fpm is None
        or target.track_deg is None
        or last_t is None
        or t - parse(last_t) > MAX_FIX_GAP
    ):
        ac.pop("ga", None)
        if target.vertical_rate_fpm is None or target.track_deg is None:
            return
    ga = ac.setdefault("ga", {"desc": 0})
    agl = target.altitude_ft - elev
    if cand := ga.get("candidate"):
        if t - parse(cand["t"]) > GA_WITHIN:
            ga.pop("candidate")
        elif (
            agl > GA_CLIMB_AGL_FT
            and target.vertical_rate_fpm > 0
            and runways.angle_diff(target.track_deg, cand["track"]) <= GA_ALIGN_DEG
        ):
            signs["go_arounds"].append({"id": target.id, "t": iso(t)})
            ac.pop("ga", None)
            return
    ga["desc"] = ga["desc"] + 1 if target.vertical_rate_fpm <= GA_DESCENT_FPM else 0
    if (
        ga["desc"] >= 2
        and agl < GA_LOW_AGL_FT
        and target.distance_nm <= GA_NEAR_NM
        and runways.aligned(ctx.code, target.track_deg, GA_ALIGN_DEG)
    ):
        ga["candidate"] = {"t": iso(t), "track": target.track_deg}


def trim(signs: dict, now: datetime) -> None:
    for k in ("polls", "circles", "taxi", "go_arounds"):
        signs[k] = [e for e in signs[k] if now - parse(e["t"]) < KEEP]
    signs["ac"] = {
        k: v
        for k, v in signs["ac"].items()
        if "last_t" not in v or now - parse(v["last_t"]) < KEEP
    }
