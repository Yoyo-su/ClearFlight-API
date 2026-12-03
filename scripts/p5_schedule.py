"""P5' probe scheduler: each airport in its own busy hours, within a daily budget.

Reads a plan JSON:
  {"budget_per_utc_day": 450, "batch_max": 3, "start_offset_min": 15,
   "already_used": {"2026-12-03": 270},
   "airports": [{"code": "ENGM", "busy_utc_hours": [16, 7]}, ...]}   # priority order
For each UTC day from now for --days, it adds one 15-minute probe per airport
per busy hour, in priority order, while the day's planned requests stay within
the budget (each probe is 30 requests). Probes starting at the same time are
batched (at most batch_max, keeping adsb.lol's short-term limit in mind).
It prints the plan, then runs it with scripts/p5_probe.py from the same folder,
saving under OUT/<UTC date>-<HHMM>/. Use --dry-run to print the plan only.

Usage: python p5_schedule.py PLAN.json OUT [--days 2] [--dry-run]
"""

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROBE_REQUESTS = 30


def build_plan(
    plan: dict, now: datetime, days: int
) -> list[tuple[datetime, list[str]]]:
    budget = plan.get("budget_per_utc_day", 450)
    batch_max = plan.get("batch_max", 3)
    offset = timedelta(minutes=plan.get("start_offset_min", 15))
    slots: dict[datetime, list[str]] = {}
    used: dict[str, int] = dict(plan.get("already_used", {}))  # per UTC date
    for day in range(days):
        date = (now + timedelta(days=day)).date()
        for airport in plan["airports"]:
            for hour in airport["busy_utc_hours"]:
                start = (
                    datetime(date.year, date.month, date.day, hour, tzinfo=timezone.utc)
                    + offset
                )
                if start <= now:
                    continue
                key = start.date().isoformat()
                if used.get(key, 0) + PROBE_REQUESTS > budget:
                    continue
                # Same start time: join a batch with room, else start 16 min later.
                while len(slots.get(start, [])) >= batch_max:
                    start += timedelta(minutes=16)
                slots.setdefault(start, []).append(airport["code"])
                used[key] = used.get(key, 0) + PROBE_REQUESTS
    return sorted(slots.items())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("plan", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--days", type=int, default=2)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    plan = json.loads(args.plan.read_text())
    schedule = build_plan(plan, datetime.now(timezone.utc), args.days)
    per_day: dict[str, int] = {}
    for start, codes in schedule:
        per_day[start.date().isoformat()] = per_day.get(
            start.date().isoformat(), 0
        ) + PROBE_REQUESTS * len(codes)
        print(f"{start:%Y-%m-%d %H:%M} UTC  {' '.join(codes)}", flush=True)
    print("requests per UTC day:", per_day, flush=True)
    if args.dry_run:
        return 0
    probe = Path(__file__).resolve().parent / "p5_probe.py"
    for start, codes in schedule:
        wait = (start - datetime.now(timezone.utc)).total_seconds()
        if wait > 0:
            time.sleep(wait)
        out = args.out / f"{start:%Y%m%d-%H%M}"
        cap = PROBE_REQUESTS * len(codes) + 5
        result = subprocess.run(
            [
                sys.executable,
                "-u",
                str(probe),
                str(out),
                *codes,
                "--max-requests",
                str(cap),
            ]
        )
        print(
            f"{datetime.now(timezone.utc):%H:%M} batch {' '.join(codes)} exit {result.returncode}",
            flush=True,
        )
        if result.returncode == 3:
            print("daily quota used up: stopping the schedule", flush=True)
            return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
