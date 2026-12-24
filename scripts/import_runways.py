"""
Rebuild the runway snapshot (app/data/runways.csv) from OurAirports, for the
airports in the catalogue (CF-012). Run after import_ourairports.py:

    python scripts/import_runways.py
    python scripts/import_runways.py --runways runways.csv --airports airports.csv
"""

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.airport_import import (  # noqa: E402
    OURAIRPORTS_AIRPORTS_URL,
    OURAIRPORTS_RUNWAYS_URL,
    RUNWAY_FIELDS,
    build_runway_rows,
    validate_runways,
)
from scripts.import_ourairports import DATA_DIR, SNAPSHOT_PATH, load_csv  # noqa: E402

RUNWAYS_PATH = DATA_DIR / "runways.csv"
META_PATH = DATA_DIR / "runways.meta.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--runways", help="local runways.csv instead of downloading")
    parser.add_argument("--airports", help="local airports.csv instead of downloading")
    args = parser.parse_args()
    with open(SNAPSHOT_PATH, newline="", encoding="utf-8") as f:
        codes = {r["icao"] or r["iata"] for r in csv.DictReader(f)}
    rows = build_runway_rows(
        load_csv(args.runways, OURAIRPORTS_RUNWAYS_URL),
        load_csv(args.airports, OURAIRPORTS_AIRPORTS_URL),
        codes,
    )
    validate_runways(rows)
    with open(RUNWAYS_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=RUNWAY_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    meta = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": {
            "runways": args.runways or OURAIRPORTS_RUNWAYS_URL,
            "airports": args.airports or OURAIRPORTS_AIRPORTS_URL,
        },
        "row_count": len(rows),
        "airports": len({r["code"] for r in rows}),
    }
    META_PATH.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n")
    print(f"Wrote {len(rows)} runways at {meta['airports']} airports to {RUNWAYS_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
