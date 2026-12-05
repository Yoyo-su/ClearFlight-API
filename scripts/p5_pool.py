"""Pool P5' probe runs per airport (proposal r4 §3).

Finds every probe folder named by an airport code under ROOT (as written
by scripts/p5_probe.py and scripts/p5_schedule.py), replays each through
the detector, and prints one JSON line per airport: total counts pooled
across runs (not an average of per-run shares), plus the range of the
observed share over runs with at least 5 movements.

Usage: python scripts/p5_pool.py ROOT
"""

import json
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from replay_movements import replay  # noqa: E402

PLAIN = re.compile(r"[A-Z]{3}0*\d{1,4}")
CODE = re.compile(r"[A-Z0-9]{4}")
KEYS = ("moves", "obs", "multi", "named", "plain", "polls", "ground")


def run_counts(folder: Path) -> dict:
    files = sorted(folder.glob("*.json"))
    state = replay(folder.name, files)
    ms = state["movements"]

    def span_s(m):
        return (
            datetime.fromisoformat(m["time_to"])
            - datetime.fromisoformat(m["time_from"])
        ).total_seconds()

    named = [m for m in ms if m.get("callsign")]
    return {
        "moves": len(ms),
        "obs": sum(m["method"] == "observed" for m in ms),
        "multi": sum(m["method"] == "inferred" and span_s(m) > 45 for m in ms),
        "named": len(named),
        "plain": sum(
            bool(PLAIN.fullmatch(m["callsign"].strip().upper())) for m in named
        ),
        "polls": sum(b["polls"] for b in state["coverage"]),
        "ground": sum(b["ground_near"] for b in state["coverage"]),
    }


def pct(a: int, b: int) -> str:
    return f"{100 * a / b:.0f}%" if b else "n/a"


def main() -> int:
    runs = defaultdict(list)
    for folder in sorted(Path(sys.argv[1]).rglob("*")):
        if (
            folder.is_dir()
            and CODE.fullmatch(folder.name)
            and any(folder.glob("*.json"))
        ):
            runs[folder.name].append(run_counts(folder))
    for code, rs in sorted(
        runs.items(), key=lambda kv: -sum(r["moves"] for r in kv[1])
    ):
        total = {k: sum(r[k] for r in rs) for k in KEYS}
        shares = [r["obs"] / r["moves"] for r in rs if r["moves"] >= 5]
        spread = (
            f"{100 * min(shares):.0f}-{100 * max(shares):.0f}%" if shares else "n/a"
        )
        row = {
            "airport": code,
            "runs": len(rs),
            "movements": total["moves"],
            "observed": pct(total["obs"], total["moves"]),
            "observed_range_runs_ge5": spread,
            "multi_poll_inferred": pct(total["multi"], total["moves"]),
            "flight_number_callsigns": pct(total["plain"], total["named"]),
            "ground_fixes_per_poll": (
                round(total["ground"] / total["polls"], 1) if total["polls"] else None
            ),
        }
        print(json.dumps(row))
    return 0


if __name__ == "__main__":
    sys.exit(main())
