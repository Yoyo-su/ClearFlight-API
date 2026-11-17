"""P5' sample-airport screen (plan v1.2, proposal r4 §5-§6): triage only.

Takes one light adsb.lol snapshot per large scheduled catalogue airport at
10:00, 13:00 and 17:00 local time over the next 24 hours, one request at a
time, at least 3 s apart. Each snapshot records coverage and callsign-mix
measures as one JSON line. Classes are decided later from 15-minute probes,
never from these snapshots.

Usage: python scripts/p5_screen.py OUT.jsonl [--hours 24] [--limit N]
"""

import argparse
import json
import math
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.services.airport_catalogue import get_catalogue  # noqa: E402

LOCAL_HOURS = (10, 13, 17)
RADIUS_NM = 10
MIN_GAP_S = 3.0
UA = "ClearFlight-API dev validation (non-commercial; github.com/Yoyo-su/ClearFlight-API)"
PLAIN = re.compile(r"[A-Z]{3}0*\d{1,4}")


def distance_nm(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 3440.065 * math.asin(min(1.0, math.sqrt(h)))


OUTAGE_AFTER = 5
OUTAGE_RECHECK_S = 600


def healthy(client) -> bool:
    try:
        return (
            client.get("https://api.adsb.lol/v2/point/51.4707/-0.4599/1").status_code
            == 200
        )
    except httpx.HTTPError:
        return False


def schedule(airports, start: datetime, hours: float):
    """(utc time, airport) at each LOCAL_HOURS slot within [start, start + hours)."""
    end = start + timedelta(hours=hours)
    out = []
    for a in airports:
        tz = ZoneInfo(a.timezone)
        local_day = start.astimezone(tz).date()
        for day in (local_day, local_day + timedelta(days=1)):
            for h in LOCAL_HOURS:
                t = datetime(day.year, day.month, day.day, h, tzinfo=tz).astimezone(
                    timezone.utc
                )
                if start <= t < end:
                    out.append((t, a))
    return sorted(out, key=lambda x: (x[0], x[1].code))


def measure(a, body: dict) -> dict:
    elev = a.elevation_ft or 0
    ground_near = low_air = considered = plain = no_callsign = 0
    for ac in body.get("ac", []):
        if "lat" not in ac or ac.get("category") == "A7":
            continue
        d = distance_nm(a.latitude, a.longitude, ac["lat"], ac["lon"])
        alt = ac.get("alt_baro")
        if alt == "ground":
            if d <= 4:
                ground_near += 1
        elif isinstance(alt, (int, float)) and alt - elev < 3000 and d <= RADIUS_NM:
            low_air += 1
        if d <= RADIUS_NM and (
            alt == "ground" or (isinstance(alt, (int, float)) and alt - elev < 10000)
        ):
            cs = (ac.get("flight") or "").strip().upper()
            if not cs:
                no_callsign += 1
                continue
            considered += 1
            plain += bool(PLAIN.fullmatch(cs))
    return {
        "ground_near": ground_near,
        "low_air": low_air,
        "with_callsign": considered,
        "plain_callsigns": plain,
        "no_callsign": no_callsign,
        "total": len(body.get("ac", [])),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--hours", type=float, default=24)
    ap.add_argument(
        "--limit", type=int, default=None, help="first N airports only (a dry run)"
    )
    args = ap.parse_args()
    airports = [
        a
        for a in get_catalogue().airports
        if a.type == "large_airport" and a.scheduled and a.icao and a.timezone
    ]
    airports.sort(key=lambda a: a.code)
    if args.limit:
        airports = airports[: args.limit]
    with httpx.Client(timeout=20, headers={"User-Agent": UA}) as probe:
        while not healthy(probe):  # don't start a screen into an outage
            print(
                f"{datetime.now(timezone.utc).isoformat()} adsb.lol not answering; waiting",
                flush=True,
            )
            time.sleep(OUTAGE_RECHECK_S)
    # Resume: an airport needs len(LOCAL_HOURS) good snapshots in total; count those
    # already in OUT and plan only the remainder, earliest slots first.
    done: dict[str, int] = {}
    if args.out.exists():
        for line in args.out.read_text().splitlines():
            row = json.loads(line)
            if "error" not in row:
                done[row["code"]] = done.get(row["code"], 0) + 1
    need = {a.code: len(LOCAL_HOURS) - done.get(a.code, 0) for a in airports}
    plan = []
    for when, a in schedule(airports, datetime.now(timezone.utc), args.hours):
        if need[a.code] > 0:
            plan.append((when, a))
            need[a.code] -= 1
    print(
        f"resume: {sum(1 for v in done.values() if v >= len(LOCAL_HOURS))} airports complete",
        flush=True,
    )
    print(f"{len(airports)} airports, {len(plan)} snapshots planned", flush=True)
    last = 0.0
    failures = 0
    gap = MIN_GAP_S
    with httpx.Client(timeout=20, headers={"User-Agent": UA}) as client, args.out.open(
        "a"
    ) as out:
        for when, a in plan:
            wait = max(
                (when - datetime.now(timezone.utc)).total_seconds(),
                gap - (time.monotonic() - last),
            )
            if wait > 0:
                time.sleep(wait)
            last = time.monotonic()
            row = {
                "code": a.code,
                "slot_utc": when.isoformat(),
                "at": datetime.now(timezone.utc).isoformat(),
            }
            try:
                r = client.get(
                    f"https://api.adsb.lol/v2/point/{a.latitude:.4f}/{a.longitude:.4f}/{RADIUS_NM}"
                )
                if (
                    r.status_code == 429
                ):  # rate limited: back off, and slow down for good
                    gap = min(gap * 2, 60.0)
                    retry = r.headers.get("Retry-After", "")
                    time.sleep(float(retry) if retry.isdigit() else 60.0)
                    print(
                        f"{datetime.now(timezone.utc).isoformat()} 429; spacing now {gap:.0f} s",
                        flush=True,
                    )
                r.raise_for_status()
                row.update(measure(a, r.json()))
            except (httpx.HTTPError, ValueError) as e:
                row["error"] = type(e).__name__
                if isinstance(e, httpx.HTTPStatusError):
                    row["status"] = e.response.status_code
            out.write(json.dumps(row) + "\n")
            out.flush()
            failures = failures + 1 if "error" in row else 0
            if failures >= OUTAGE_AFTER:
                # Provider outage: pause, re-check every 10 min; slots due meanwhile are
                # still attempted (and recorded as errors if it's still down).
                print(
                    f"{datetime.now(timezone.utc).isoformat()} {failures} failures in a row; pausing",
                    flush=True,
                )
                while not healthy(client):
                    time.sleep(OUTAGE_RECHECK_S)
                failures = 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
