"""Live signs of delays, recorded per usable poll (CF-012 design r4 §3-§4).

Called by the movement detector once per usable poll, inside the same
single-flight section and Redis state (P6: nothing is polled for this). It
keeps, under state["signs"]:
- "polls": per-poll visibility for the last hour (up to 5 airborne ids, and
  ground fixes), so each sign's own period can be checked (§3 visibility);
- "ac": per-aircraft working state, cleared at every window break (so no
  circle, parked spell or go-around candidate spans a break) and dropped 15
  min after the aircraft was last seen;
- events for the last hour: "circles", "taxi" (taxi-out minutes) and
  "go_arounds".
Scoring is in app/services/disruption.py.
"""

from datetime import datetime, timedelta

from app.services import runways
from app.services.positions import FeedResult, Target, distance_nm

KEEP = timedelta(hours=1)
FORGET = timedelta(minutes=15)  # per-aircraft state of an aircraft not seen
MAX_FIX_GAP = timedelta(seconds=90)

# Circling (§3)
CIRCLE_MIN_AGL_FT = 2000
CIRCLE_SPAN = timedelta(minutes=10)
CIRCLE_DEG = 360.0
REVERSAL_DEG = 90.0
LIGHT_CATEGORIES = {"A1", "A2", "A7"}  # light, small, rotorcraft: not counted
ATTRIBUTION_RANGE_NM = 25.0

# Taxi-out (§3, r4)
STILL_KT = 3
PARKED = timedelta(minutes=5)
PARKED_LATER = timedelta(minutes=15)  # a still spell that may not be the stand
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
    best_code, best_d = ctx.code, distance_nm(lat, lon, ctx.latitude, ctx.longitude)
    if best_d > ATTRIBUTION_RANGE_NM:
        return False
    for p in getattr(ctx, "scheduled_nearby", ()):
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
    air_ids, ground = [], 0
    for target in result.targets:
        if target.category == "A7":
            continue
        new = target.id not in signs["ac"]
        ac = signs["ac"].setdefault(target.id, {})
        if target.on_ground:
            ground += 1
            if new and not first_of_window:
                _appeared_on_ground(ac, target, t, ctx)
            _ground_fix(ac, target, t, ctx)
            ac.pop("turns", None)
            ac.pop("ga", None)
        elif target.altitude_ft is not None:
            air_ids.append(target.id)
            _circling(signs, ac, target, t, ctx)
            _go_around(signs, ac, target, t, ctx)
        else:
            # No altitude: no evidence either way, so neither a turn nor a
            # go-around may be carried across this fix.
            ac.pop("turns", None)
            ac.pop("ga", None)
        ac["last_t"] = iso(t)
        if target.id in departures and ac.get("parked_end"):
            taxi = (departures[target.id] - parse(ac["parked_end"])).total_seconds()
            signs["taxi"].append({"id": target.id, "t": iso(t), "minutes": taxi / 60})
            ac.pop("parked_end", None)
    signs["polls"].append(
        {"t": iso(t), "air": sorted(air_ids)[:AIR_IDS_PER_POLL], "ground": ground}
    )
    trim(signs, t)


def away_from_runways(code: str, lat: float, lon: float) -> bool:
    """More than 0.15 nm from every runway centreline. Without runway data
    this can't be known, so it is False and no taxi-out is timed."""
    near = runways.centreline_nm(code, lat, lon)
    return near is not None and near > PARKED_RUNWAY_NM


def _appeared_on_ground(ac: dict, target: Target, t: datetime, ctx) -> None:
    """First seen on the ground during the watch, away from the runways: its
    transponder usually comes on at pushback, so the taxi starts here (r4).
    Aircraft present when the watch began aren't timed this way."""
    if away_from_runways(ctx.code, target.latitude, target.longitude):
        ac["parked_end"] = iso(t)


def _ground_fix(ac: dict, target: Target, t: datetime, ctx) -> None:
    last_ground = ac.get("last_ground")
    speed = target.ground_speed_kt
    restart = last_ground is None or t - parse(last_ground) > GROUND_GAP
    if restart:
        if last_ground is not None:
            ac.pop("parked_end", None)  # a ground gap: the taxi can't be timed
        ac.pop("still_since", None)
        # A 5-min stop is the stand only if the aircraft was still when this
        # ground track began; one first seen moving needs a 15-min stop.
        ac["stand_possible"] = speed is not None and speed < STILL_KT
    ac["last_ground"] = iso(t)
    if speed is None:
        # Continuity broken: the spell restarts, and a taxi under way can't
        # be timed (§7: missing speed is not measured).
        ac.pop("still_since", None)
        ac.pop("parked_end", None)
        ac["stand_possible"] = False
        return
    if speed < STILL_KT:
        if not away_from_runways(ctx.code, target.latitude, target.longitude):
            ac.pop("still_since", None)  # holding at a runway is never parking
            ac["stand_possible"] = False
            return
        since = ac.setdefault("still_since", iso(t))
        needed = PARKED if ac.get("stand_possible") else PARKED_LATER
        if t - parse(since) >= needed:
            ac["parked_end"] = iso(t)  # parked; the taxi starts after this
    else:
        if "still_since" in ac:
            ac["stand_possible"] = False  # the next stop isn't the stand
        ac.pop("still_since", None)


def new_turns(t: datetime, track: float) -> dict:
    return {"ref_t": iso(t), "ref_track": track, "inc": [], "opp_from": None}


def _circling(signs: dict, ac: dict, target: Target, t: datetime, ctx) -> None:
    """Signed turn increments between consecutive qualifying fixes, kept for
    10 min; a circle is a net 360° over any span ending now."""
    elev = ctx.elevation_ft
    if (
        elev is None  # height above the field unknown: not measured
        or target.category in LIGHT_CATEGORIES
        or target.track_deg is None
        or target.altitude_ft - elev <= CIRCLE_MIN_AGL_FT
    ):
        ac.pop("turns", None)  # also forgets the reference track
        return
    turns = ac.get("turns")
    if turns is None or t - parse(turns["ref_t"]) > MAX_FIX_GAP:
        ac["turns"] = new_turns(t, target.track_deg)
        return
    d = signed_turn(turns["ref_track"], target.track_deg)
    turns["ref_t"], turns["ref_track"] = iso(t), target.track_deg
    inc = turns["inc"]
    net = sum(i[1] for i in inc)
    if turns["opp_from"] is None and d and net and (d > 0) != (net > 0):
        turns["opp_from"] = len(inc)  # where a reversal may begin
    inc.append([iso(t), d, target.latitude, target.longitude])
    _reversal(turns)
    while inc and t - parse(inc[0][0]) > CIRCLE_SPAN:
        inc.pop(0)
        if turns["opp_from"] is not None:
            turns["opp_from"] -= 1
            if turns["opp_from"] <= 0:
                turns["opp_from"] = None  # the turn before it has expired
    total = 0.0
    for k in range(len(inc) - 1, -1, -1):  # every span ending now
        total += inc[k][1]
        if abs(total) >= CIRCLE_DEG:
            span = inc[k:]
            lat = sum(i[2] for i in span) / len(span)
            lon = sum(i[3] for i in span) / len(span)
            if attribute_circle(lat, lon, ctx):
                signs["circles"].append(
                    {"id": target.id, "t": iso(t), "lat": lat, "lon": lon}
                )
            ac["turns"] = new_turns(t, target.track_deg)
            return


def _reversal(turns: dict) -> None:
    """A net turn of more than 90° against the turn before it clears that
    turn (the reversal is kept: it may become a circle the other way). Turning
    back until the reversal nets to nothing ends it."""
    k, inc = turns["opp_from"], turns["inc"]
    if k is None:
        return
    before = sum(i[1] for i in inc[:k])
    since = sum(i[1] for i in inc[k:])
    if not before or since == 0 or (since > 0) == (before > 0):
        turns["opp_from"] = None
    elif abs(since) > REVERSAL_DEG:
        del inc[:k]
        turns["opp_from"] = None


def _go_around(signs: dict, ac: dict, target: Target, t: datetime, ctx) -> None:
    elev = ctx.elevation_ft
    if elev is None or target.vertical_rate_fpm is None or target.track_deg is None:
        ac.pop("ga", None)
        return
    ga = ac.get("ga")
    if ga is not None and t - parse(ga["t"]) > MAX_FIX_GAP:
        ga = None  # every fix pair at most 90 s apart
    ga = ga or {"desc": 0}
    ga["t"] = iso(t)
    ac["ga"] = ga
    agl = target.altitude_ft - elev
    if cand := ga.get("candidate"):
        if t - parse(cand["t"]) > GA_WITHIN:
            ga.pop("candidate")
        elif (
            agl > GA_CLIMB_AGL_FT
            and target.vertical_rate_fpm > 0
            and runways.angle_diff(target.track_deg, cand["runway"]) <= GA_ALIGN_DEG
        ):
            signs["go_arounds"].append({"id": target.id, "t": iso(t)})
            ac.pop("ga", None)
            return
    ga["desc"] = ga["desc"] + 1 if target.vertical_rate_fpm <= GA_DESCENT_FPM else 0
    if ga["desc"] >= 2 and agl < GA_LOW_AGL_FT and target.distance_nm <= GA_NEAR_NM:
        runway = runways.nearest_heading(ctx.code, target.track_deg, GA_ALIGN_DEG)
        if runway is not None:
            ga["candidate"] = {"t": iso(t), "runway": runway}


def trim(signs: dict, now: datetime) -> None:
    for k in ("polls", "circles", "taxi", "go_arounds"):
        signs[k] = [e for e in signs[k] if now - parse(e["t"]) < KEEP]
    signs["ac"] = {
        k: v
        for k, v in signs["ac"].items()
        if "last_t" not in v or now - parse(v["last_t"]) < FORGET
    }
