"""P5' dry runs (S23): what time does a board's "actual" time mean?

Pairs each detection whose callsign is a plain flight number with the nearest
board row of the same movement under that number within +-2 h, and prints the
offsets (detection minus board, minutes) per board time type. Tolerances are
fixed from these offsets before any validation hour is compared; dry-run data
is never a validation hour.

Usage: p5_time_offsets.py BOARD_KIND DETECTED.json BOARD_DIR
"""

import json
import statistics
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import p5_compare as p5  # noqa: E402

WINDOW = timedelta(hours=2)


def offsets(det: list[dict], board: list[dict]) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    for d in det:
        n = p5.plain_number(d["callsign"])
        if n is None:
            continue
        near = [
            b
            for b in board
            if b["kind"] == d["kind"]
            and n in p5.board_numbers(b)
            and abs(d["time"] - b["time"]) <= WINDOW
        ]
        if not near:
            continue
        b = min(near, key=lambda b: abs(d["time"] - b["time"]))
        minutes = (d["time"] - b["time"]).total_seconds() / 60
        out.setdefault(f"{b['kind']} {b['time_type']}", []).append(round(minutes, 1))
    return out


def main() -> int:
    if len(sys.argv) != 4 or sys.argv[1] not in p5.BOARDS:
        print(__doc__, file=sys.stderr)
        return 64
    kind, det_path, board_dir = sys.argv[1:]
    loaded = p5.BOARDS[kind](board_dir, "")
    det = []
    for m in json.load(open(det_path)):
        t = p5.instant(m["time_from"]) + (p5.instant(m["time_to"]) - p5.instant(m["time_from"])) / 2
        cs = (m.get("callsign") or "").strip().upper() or None
        det.append({**m, "callsign": cs, "time": t})
    result = {}
    for key, xs in sorted(offsets(det, loaded["rows"]).items()):
        xs.sort()
        result[key] = {"n": len(xs), "median": statistics.median(xs), "min": xs[0], "max": xs[-1], "all": xs}
    print(json.dumps({"detections": len(det), "offsets_min": result}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
