"""P5' class measures from probe recordings (proposal r4 §3-§4).

For each OUT/<CODE>/ recorded by scripts/p5_probe.py, replays the polls
through the real detector (scripts/replay_movements.replay, failed fetches
included) and prints the class measures as JSON lines:
observed share, ground fixes per poll (within 4 nm), the share of inferred
movements that span more than one poll (a proxy for the §3 gap rule),
failed-poll rate, flight-number callsign share among movements, coverage
mode. Triage for choosing samples; thresholds are set later (§5).

Usage: python scripts/p5_classify.py OUT
"""

import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from replay_movements import replay  # noqa: E402

from app.services import movements  # noqa: E402

PLAIN = re.compile(r"[A-Z]{3}0*\d{1,4}")


def parse(s: str) -> datetime:
    return datetime.fromisoformat(s)


def measures(code: str, folder: Path) -> dict:
    files = sorted(folder.glob("*.json"))
    log = folder / "failures.log"
    failed = (
        len([x for x in log.read_text().splitlines() if x.strip()])
        if log.exists()
        else 0
    )
    state = replay(code, files)
    ms = state["movements"]
    observed = [m for m in ms if m["method"] == "observed"]
    inferred = [m for m in ms if m["method"] == "inferred"]
    multi_poll = [
        m
        for m in inferred
        if (parse(m["time_to"]) - parse(m["time_from"])).total_seconds() > 45
    ]
    named = [m for m in ms if m.get("callsign")]
    plain = [m for m in named if PLAIN.fullmatch(m["callsign"].strip().upper())]
    cov = state["coverage"]
    polls = sum(b["polls"] for b in cov)
    mode, reason = movements.coverage_mode(state)

    def share(a, b):
        return round(a / b, 2) if b else None

    return {
        "airport": code,
        "polls": len(files),
        "failed": failed,
        "failed_rate": share(failed, len(files) + failed),
        "movements": len(ms),
        "observed_share": share(len(observed), len(ms)),
        "multi_poll_inferred_share": share(len(multi_poll), len(ms)),
        "ground_fixes_per_poll": share(sum(b["ground_near"] for b in cov), polls),
        "plain_callsign_share": share(len(plain), len(named)),
        "coverage_mode": mode,
        "coverage_reason": reason,
    }


def main() -> int:
    out = Path(sys.argv[1])
    for folder in sorted(p for p in out.iterdir() if p.is_dir()):
        print(json.dumps(measures(folder.name, folder)), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
