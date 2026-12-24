"""P5' class probes (plan v1.2, proposal r4 §5): 15-minute recordings.

Polls each airport exactly as the app does (adsb.lol /v2/point, 25 nm,
every 30 s), round-robin with the requests spread evenly across each
interval. Raw answers are saved as OUT/<CODE>/<UTC stamp>.json and failed
fetches as "<stamp> fetch-failed" lines in OUT/<CODE>/failures.log, the
format scripts/replay_movements.py reads.

Budget-safe (SHRIKE: read the quota first): it refuses to start if
airports x polls exceeds --max-requests, and it stops everything at the
first 429 (adsb.lol's daily quota). ADSBLOL_API_KEY is sent as x-api-key
when set, and never printed.

Host suspends end the recording (exit 4): the monotonic clock stops while the
host sleeps and the wall clock doesn't, so a gap between them of over
MAX_SUSPEND_S means polls were missed. An answer that arrives after such a gap
is not saved, because it belongs to another time (2026-12-12: a frozen KDFW
recording woke 4.5 days later and kept polling into the same folder).

Usage: python scripts/p5_probe.py OUT CODE [CODE ...] [--minutes 15] [--max-requests 350]
"""

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.core.config import settings  # noqa: E402
from app.services.airport_catalogue import get_catalogue  # noqa: E402

INTERVAL_S = 30
RADIUS_NM = 25
MAX_SUSPEND_S = 120
UA = "ClearFlight-API dev validation (non-commercial; github.com/Yoyo-su/ClearFlight-API)"


def suspended_for(wall0: float, mono0: float, wall: float, mono: float) -> float:
    """Seconds the wall clock moved beyond the monotonic clock since the start."""
    return (wall - wall0) - (mono - mono0)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("codes", nargs="+")
    ap.add_argument("--minutes", type=float, default=15)
    ap.add_argument("--max-requests", type=int, default=350)
    args = ap.parse_args()
    catalogue = get_catalogue()
    airports = []
    for code in args.codes:
        a = catalogue.get(code)
        if a is None:
            raise SystemExit(f"unknown airport {code}")
        airports.append(a)
    polls = int(args.minutes * 60 // INTERVAL_S)
    planned = polls * len(airports)
    if planned > args.max_requests:
        raise SystemExit(
            f"{planned} requests planned, over --max-requests {args.max_requests}"
        )
    key = settings.ADSBLOL_API_KEY
    headers = {
        "User-Agent": UA,
        **({"x-api-key": key.get_secret_value()} if key else {}),
    }
    print(
        f"{len(airports)} airports x {polls} polls = {planned} requests ({'key' if key else 'keyless'})",
        flush=True,
    )
    for a in airports:
        (args.out / a.code).mkdir(parents=True, exist_ok=True)
    spacing = INTERVAL_S / len(airports)
    start = time.monotonic()
    wall0, mono0 = time.time(), start
    slowdowns = 0

    def host_gap() -> float:
        return suspended_for(wall0, mono0, time.time(), time.monotonic())

    with httpx.Client(timeout=20, headers=headers) as client:
        for i in range(polls):
            for j, a in enumerate(airports):
                due = start + i * INTERVAL_S + j * spacing
                time.sleep(max(0.0, due - time.monotonic()))
                if host_gap() > MAX_SUSPEND_S:
                    print(
                        f"host suspended for about {host_gap():.0f} s; stopping (exit 4)",
                        flush=True,
                    )
                    return 4
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
                url = f"https://api.adsb.lol/v2/point/{a.latitude:.4f}/{a.longitude:.4f}/{RADIUS_NM}"
                try:
                    r = client.get(url)
                    if r.status_code == 429:
                        info = {
                            k: v
                            for k, v in r.headers.items()
                            if "ratelimit" in k.lower() or k.lower() == "retry-after"
                        }
                        print(f"{stamp} 429 at {a.code}: {info}", flush=True)
                        remaining = (
                            str(r.headers.get("x-ratelimit-remaining", ""))
                            .split(",")[0]
                            .strip()
                        )
                        if remaining in ("", "0"):
                            print(
                                "daily quota used up (or unknown); stopping all probes",
                                flush=True,
                            )
                            return 3
                        # A short-term limit: wait it out and slow down for good.
                        retry = str(r.headers.get("retry-after", "")).strip()
                        time.sleep(
                            int(retry)
                            if retry.isascii() and retry.isdigit() and int(retry) <= 300
                            else 60
                        )
                        slowdowns += 1
                        start += 2 * INTERVAL_S  # shift the schedule after the pause
                        raise httpx.HTTPError("short-term 429")
                    r.raise_for_status()
                    body = r.json()
                    if host_gap() > MAX_SUSPEND_S:
                        print(
                            f"host suspended during the {stamp} request; answer dropped, stopping (exit 4)",
                            flush=True,
                        )
                        return 4
                    (args.out / a.code / f"{stamp}.json").write_text(json.dumps(body))
                except (httpx.HTTPError, ValueError) as e:
                    with (args.out / a.code / "failures.log").open("a") as log:
                        log.write(f"{stamp} fetch-failed {type(e).__name__}\n")
    print(f"done ({slowdowns} short-term 429s)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
