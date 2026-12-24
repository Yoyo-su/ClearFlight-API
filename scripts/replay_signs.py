"""
Replay recorded polls through the detector and report the share of polls at
each delay light, and every amber or red moment (CF-012 design r4 §7). FAA
status isn't recorded, so it is unknown here; only local signs are replayed.

    python scripts/replay_signs.py CODE FILE...
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services import disruption, movements  # noqa: E402
from app.services.airport_catalogue import get_catalogue  # noqa: E402
from app.services.positions import Area  # noqa: E402
from app.services.positions_providers import AdsbLol  # noqa: E402
from scripts.replay_movements import fetched_at  # noqa: E402


def lights(code: str, files: list[Path]) -> list[tuple]:
    """The light after every usable poll (failed fetches from failures.log
    end the window, as in the app)."""
    airport = get_catalogue().get(code)
    ctx = movements.context_for(code)
    area = Area(ctx.latitude, ctx.longitude, 25.0)
    info = {
        "code": airport.code,
        "iata": airport.iata,
        "country_code": airport.country_code,
        "timezone": airport.timezone,
        "elevation_ft": airport.elevation_ft,
    }
    events = [(fetched_at(p), p) for p in files]
    for log in {p.parent / "failures.log" for p in files}:
        if log.exists():
            for line in log.read_text().split("\n"):
                if line.strip():
                    events.append((fetched_at(Path(line.split()[0])), None))
    state, out = movements.empty_state(), []
    for t, path in sorted(events, key=lambda e: (e[0], e[1] is not None)):
        try:
            if path is None:
                raise ValueError("failed fetch")
            result = AdsbLol.parse(json.loads(path.read_text()), area, t)
        except Exception:  # noqa: BLE001 - an unreadable poll is a failed poll
            state = movements.record_failure(state, "provider_error")
            continue
        state = movements.detect(state, result, ctx)
        r = disruption.evaluate(state, t, info, None)
        out.append((t, r["level"], r["score"], r["signs"]))
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("code")
    parser.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args()
    out = lights(args.code, [f for f in args.files if f.suffix == ".json"])
    share = Counter(level for _, level, _, _ in out)
    print(
        f"{args.code} {out[0][0]:%Y-%m-%d %H:%M}-{out[-1][0]:%H:%M}Z, {len(out)} polls: "
        + ", ".join(
            f"{k} {100 * share[k] / len(out):.0f}%"
            for k in ("green", "amber", "red", "grey")
        )
    )
    for t, level, score, signs in out:
        if level in ("amber", "red"):
            why = "; ".join(s["basis"] for s in signs if s["points"])
            print(f"  {t:%H:%M:%S}Z {level} {score}: {why}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
