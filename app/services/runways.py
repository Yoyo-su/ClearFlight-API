"""Runway centrelines from the OurAirports snapshot (CF-012 design r3 §3).

Used to tell a parked aircraft from one queuing near a runway, and to check a
go-around flies along a runway. Distances use a local flat projection, which
is accurate to well under 1% within a few miles of an airport.
"""

import csv
import math
from functools import lru_cache
from pathlib import Path

RUNWAYS_PATH = Path(__file__).resolve().parent.parent / "data" / "runways.csv"
NM_PER_DEG_LAT = 60.0

Point = tuple[float, float]  # (lat, lon)


@lru_cache(maxsize=1)
def load(path: Path = RUNWAYS_PATH) -> dict[str, list[tuple[Point, Point]]]:
    runways: dict[str, list[tuple[Point, Point]]] = {}
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            ends = (
                (float(row["le_lat"]), float(row["le_lon"])),
                (float(row["he_lat"]), float(row["he_lon"])),
            )
            runways.setdefault(row["code"], []).append(ends)
    return runways


def for_airport(code: str) -> list[tuple[Point, Point]]:
    return load().get(code, [])


def _xy(p: Point, origin: Point) -> tuple[float, float]:
    """Nautical miles east and north of `origin`."""
    k = math.cos(math.radians(origin[0]))
    return (
        (p[1] - origin[1]) * NM_PER_DEG_LAT * k,
        (p[0] - origin[0]) * NM_PER_DEG_LAT,
    )


def centreline_nm(code: str, lat: float, lon: float) -> float | None:
    """Distance to the nearest runway centreline (as a segment), or None."""
    best = None
    for a, b in for_airport(code):
        (ax, ay), (bx, by) = _xy(a, (lat, lon)), _xy(b, (lat, lon))
        dx, dy = bx - ax, by - ay
        length2 = dx * dx + dy * dy
        t = 0.0 if length2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / length2))
        d = math.hypot(ax + t * dx, ay + t * dy)
        best = d if best is None else min(best, d)
    return best


def headings(code: str) -> list[float]:
    """True headings of every runway direction (both ends), degrees."""
    out = []
    for a, b in for_airport(code):
        x, y = _xy(b, a)
        h = math.degrees(math.atan2(x, y)) % 360
        out += [h, (h + 180) % 360]
    return out


def angle_diff(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


def aligned(code: str, track: float | None, within: float = 30.0) -> bool:
    """The track is within `within` degrees of a runway direction."""
    return track is not None and any(
        angle_diff(track, h) <= within for h in headings(code)
    )


def nearest_heading(
    code: str, track: float | None, within: float = 30.0
) -> float | None:
    """The runway direction closest to `track`, if within `within` degrees."""
    if track is None:
        return None
    best = min(headings(code), key=lambda h: angle_diff(track, h), default=None)
    return best if best is not None and angle_diff(track, best) <= within else None
