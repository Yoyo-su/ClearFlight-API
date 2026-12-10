"""P5 comparison, CF-011 design §9 as amended 2026-11-15 (identity by flight
number, then airline + aircraft type + movement). Fixed before the fresh
recordings it is applied to.

With --rules=r4, the P5' identity rules of docs/movement-confidence-proposal.md
§5 apply instead (no airline tables or aliases), with worst-case false and the
3-hour coincidence check. The hour checks are per hour; P5 itself is judged on
an airport's combined hours.

Usage:
  p5_compare.py [--rules=r4] BOARD_KIND DETECTED.json RECORDING_DIR BOARD_DIR AIRPORT_IATA HOUR_START_UTC
    BOARD_KIND: heathrow | jfk | kansai | sfo | dfw | changi
    DETECTED.json: movements from scripts/replay_movements.py --json
    RECORDING_DIR: the raw adsb.lol polls (aircraft type `t` by hex, offline only)
    BOARD_DIR: the captured board files (sfo, dfw, changi: one capture by
      scripts/p5_board_capture.mjs, or a folder of them, merged)
Prints the result as JSON.
"""

import glob
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

HOUR = timedelta(hours=1)
SLACK = timedelta(minutes=45)
M = lambda n: timedelta(minutes=n)  # noqa: E731
TOL = {
    "airborne": (M(-5), M(5)),
    "landed": (M(-5), M(5)),
    "offblock": (M(0), M(45)),
    "onblock": (M(-30), M(0)),
    "dep_unknown": (M(-5), M(45)),  # time type not stated: either departure tolerance
    "arr_unknown": (M(-30), M(5)),  # either arrival tolerance
    "dep_scheduled": (M(-15), M(75)),
    "arr_scheduled": (M(-60), M(30)),
}
ALIASES = {"SHT": "BAW"}  # callsign prefix -> board airline (BA Shuttle flies as BA)
# IATA -> ICAO airline codes for boards that give IATA only (fixed table, §9).
IATA_TO_ICAO = {
    "AA": "AAL",
    "DL": "DAL",
    "UA": "UAL",
    "B6": "JBU",
    "AS": "ASA",
    "WN": "SWA",
    "NK": "NKS",
    "F9": "FFT",
    "SY": "SCX",
    "HA": "HAL",
    "AC": "ACA",
    "WS": "WJA",
    "AM": "AMX",
    "Y4": "VOI",
    "BA": "BAW",
    "VS": "VIR",
    "AF": "AFR",
    "KL": "KLM",
    "LH": "DLH",
    "LX": "SWR",
    "OS": "AUA",
    "SN": "BEL",
    "IB": "IBE",
    "AZ": "ITY",
    "TP": "TAP",
    "EI": "EIN",
    "SK": "SAS",
    "AY": "FIN",
    "TK": "THY",
    "EK": "UAE",
    "EY": "ETD",
    "QR": "QTR",
    "SV": "SVA",
    "MS": "MSR",
    "RJ": "RJA",
    "LY": "ELY",
    "ET": "ETH",
    "KQ": "KQA",
    "AT": "RAM",
    "AI": "AIC",
    "CX": "CPA",
    "JL": "JAL",
    "NH": "ANA",
    "KE": "KAL",
    "OZ": "AAR",
    "CI": "CAL",
    "BR": "EVA",
    "CA": "CCA",
    "MU": "CES",
    "CZ": "CSN",
    "SQ": "SIA",
    "QF": "QFA",
    "NZ": "ANZ",
    "LA": "LAN",
    "AV": "AVA",
    "CM": "CMP",
    "AR": "ARG",
    "G3": "GLO",
    "CU": "CUB",
    "BW": "BWA",
    "UX": "AEA",
    "VY": "VLG",
    "PD": "POE",
    "MX": "MXY",
    "XP": "CXP",
    "DE": "CFG",
    "LO": "LOT",
    "PR": "PAL",
    "VN": "HVN",
    "GA": "GIA",
    "TG": "THA",
    "MH": "MAS",
    "5X": "UPS",
    "FX": "FDX",
    "K4": "CKS",
    "PO": "PAC",
    "CV": "CLX",
    # Kansai (added 2026-11-15, before the RJBB hour): low-cost and regional carriers
    "MM": "APJ",
    "RS": "ASV",
    "7C": "JJA",
    "LJ": "JNA",
    "ZE": "ESR",
    "BX": "ABL",
    "TW": "TWB",
    "IT": "TTW",
    "XJ": "TAX",
    "TR": "TGW",
    "VZ": "TVJ",
    "MQ": "SFJ",
    "FM": "CSH",
    "GK": "JJP",
    "BC": "SKY",
    "7G": "SFJ",
    "HX": "CRK",
    "UO": "HKE",
    "FD": "AIQ",
    "Z2": "APG",
    "5J": "CEB",
    "D7": "XAX",
    "VJ": "VJC",
    "HO": "DKH",
    "9C": "CQH",
    "OM": "MGL",
    "NX": "AMU",
    "KA": "HDA",
    "NU": "JTA",
    "IJ": "SJO",
    "RF": "EOK",
    "OD": "MXD",
}


def utc(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=timezone.utc)


def instant(s: str) -> datetime:
    """An ISO time with its own offset, converted to UTC (utc() above replaces
    the zone instead, which the Heathrow reader relies on); no offset means UTC."""
    t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)


def number_id(callsign: str | None) -> str | None:
    """ICAO prefix + flight number without leading zeros, or None."""
    if not callsign:
        return None
    m = re.fullmatch(r"([A-Z]{3})0*(\d{1,4})", callsign.strip().upper())
    return f"{m.group(1)}{m.group(2)}" if m else None


# -- Boards: each entry {flight, id, airline, type, kind, time, time_type, status}


def heathrow(board_dir: str, iata: str) -> list[dict]:
    keys = {"departure": {"Departed": "airborne"}, "arrival": {"Landed": "landed"}}
    out = []
    for kind, name in (("departure", "departures"), ("arrival", "arrivals")):
        port_type = "ORIGIN" if kind == "departure" else "DESTINATION"
        for f in json.load(open(os.path.join(board_dir, f"{name}.flights.json"))):
            s = f["flightService"]
            if s.get("codeShareStatus", "").startswith("CODESHARE_MARKETING"):
                continue
            statuses = s["aircraftMovement"].get("aircraftMovementStatus", [])
            text = " ".join(x.get("message", "") for x in statuses)
            if "cancel" in text.lower():
                continue
            port = next(
                p for p in s["aircraftMovement"]["route"]["portsOfCall"]
                if p["portOfCallType"] == port_type and p["airportFacility"]["iataIdentifier"] == iata
            )  # fmt: skip
            sched = utc(port["operatingTimes"]["scheduled"]["utc"])
            offset = utc(port["operatingTimes"]["scheduled"]["local"]) - sched
            when, ttype = sched, (
                "dep_scheduled" if kind == "departure" else "arr_scheduled"
            )
            for st in statuses:
                for item in st.get("statusData", []):
                    t = keys[kind].get(item.get("localisationKey"))
                    if t and re.fullmatch(r"\d{2}:\d{2}", item.get("data", "")):
                        h, mnt = map(int, item["data"].split(":"))
                        local = (sched + offset).replace(hour=h, minute=mnt)
                        for shift in (timedelta(days=-1), timedelta(days=1)):
                            if abs(local + shift - sched - offset) < abs(
                                local - sched - offset
                            ):
                                local += shift
                        when, ttype = local - offset, t
            icao = s["icaoFlightIdentifier"]
            out.append(
                {"flight": icao, "id": number_id(icao), "airline": icao[:3],
                 "type": (s.get("aircraftTransport") or {}).get("icaoTypeCode"),
                 "kind": kind, "time": when, "time_type": ttype, "status": text[:60]}
            )  # fmt: skip
    return out


def jfk(board_dir: str, iata: str) -> list[dict]:
    """JFK flight tracker lists. Times are local gate times ("Departed",
    "Arrived": type not stated, so the wider tolerances); codeshare rows of one
    movement (same scheduled time, other airport, terminal and gate) collapse."""
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("America/New_York")

    def local(date: str, hhmm: str) -> datetime:
        t = datetime.strptime(f"{date} {hhmm}", "%Y-%m-%d %I:%M %p").replace(tzinfo=tz)
        return t.astimezone(timezone.utc)

    groups: dict[tuple, list] = {}
    for f in sorted(glob.glob(os.path.join(board_dir, "*.json"))):
        page = json.load(open(f))
        kind = "departure" if page["tab"] == "DEPARTURES" else "arrival"
        for row in page["flights"]:
            other = (
                row.get("destinationAirportCode")
                if kind == "departure"
                else row.get("originAirportCode")
            )
            key = (
                kind,
                row["dateScheduled"],
                row["timeScheduled"],
                other,
                row.get("terminal"),
                row.get("gate"),
            )
            if row not in groups.setdefault(key, []):
                groups[key].append(row)
    out = []
    done = {"departure": "Departed", "arrival": "Arrived"}
    for (kind, date, sched_text, other, _, _), rows in groups.items():
        if all(r["status"] == "Cancelled" for r in rows):
            continue
        sched = local(date, sched_text)
        when, ttype = sched, (
            "dep_scheduled" if kind == "departure" else "arr_scheduled"
        )
        for r in rows:
            if r["status"] == done[kind] and r.get("timeRevised"):
                t = local(r.get("dateRevised") or date, r["timeRevised"])
                for shift in (timedelta(days=-1), timedelta(days=1)):
                    if abs(t + shift - sched) < abs(t - sched):
                        t += shift
                when, ttype = t, (
                    "dep_unknown" if kind == "departure" else "arr_unknown"
                )
        ids = {
            f"{IATA_TO_ICAO[r['airlineCode']]}{int(r['flightNumber'])}"
            for r in rows
            if r["airlineCode"] in IATA_TO_ICAO
        }
        flights = "/".join(
            sorted(f"{r['airlineCode']}{r['flightNumber']}" for r in rows)
        )
        out.append(
            {"flight": flights, "id": None, "ids": ids, "airline": None, "type": None,
             "kind": kind, "time": when, "time_type": ttype, "status": rows[0]["status"],
             "unmapped": sorted({r["airlineCode"] for r in rows if r["airlineCode"] not in IATA_TO_ICAO})}
        )  # fmt: skip
    return out


def kansai(board_dir: str, iata: str) -> list[dict]:
    """Kansai boards pasted by the owner (V5) into RJBB-board*.txt as pipe rows:
    flights (operating first, then codeshares) | other city | scheduled | revised | status.
    Local JST; "DEPARTED"/"ARRIVED" times don't state their type (wider tolerances)."""
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("Asia/Tokyo")
    date = os.environ.get("BOARD_DATE", "2026-11-16")

    def local(hhmm: str) -> datetime:
        return (
            datetime.strptime(f"{date} {hhmm}", "%Y-%m-%d %H:%M")
            .replace(tzinfo=tz)
            .astimezone(timezone.utc)
        )

    out = []
    for path in sorted(glob.glob(os.path.join(board_dir, "RJBB-board*.txt"))):
        kind = None
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line.startswith("## "):
                kind = "departure" if "DEPARTURES" in line else "arrival"
                continue
            if not line or line.startswith("#"):
                continue
            flights, _, sched, revised, status = (line.split("|") + [""] * 5)[:5]
            if "CANCEL" in status.upper():
                continue  # never operated: not a board movement
            done = status == ("DEPARTED" if kind == "departure" else "ARRIVED")
            if done and revised:
                when, ttype = local(revised), (
                    "dep_unknown" if kind == "departure" else "arr_unknown"
                )
            else:
                when, ttype = local(sched), (
                    "dep_scheduled" if kind == "departure" else "arr_scheduled"
                )
            ids = set()
            for code in flights.split():
                m = re.fullmatch(r"([A-Z0-9]{2})(\d{1,4})", code)
                if m and m.group(1) in IATA_TO_ICAO:
                    ids.add(f"{IATA_TO_ICAO[m.group(1)]}{int(m.group(2))}")
            out.append(
                {"flight": flights, "id": None, "ids": ids, "airline": None, "type": None, "kind": kind,
                 "time": when, "time_type": ttype, "status": status,
                 "unmapped": sorted({c[:2] for c in flights.split() if c[:2] not in IATA_TO_ICAO})}
            )  # fmt: skip
    return out


# -- P5' boards (r4): several captures by scripts/p5_board_capture.mjs, merged.
# A capture is a folder with captured_utc.txt and the board's saved answers;
# BOARD_DIR is one capture or a folder of them. Each capture is taken as
# complete, per movement kind, over
#   [max(captured - BACK, earliest scheduled) + MAX_DELAY,
#    min(captured - LAG, latest scheduled - MAX_EARLY)]
# BACK: how far back the board lists flights; MAX_DELAY / MAX_EARLY: a flight
# moving more than this after / before its schedule may sit outside the
# capture; LAG: actual times reach the board within this. The declared
# coverage is the longest stretch the captures' spans cover without a gap.
# A flight seen only without an actual time stays a scheduled-only row, which
# makes the coincidence check unmeasurable wherever it falls.
MAX_DELAY = timedelta(hours=2)
MAX_EARLY = timedelta(hours=1)
LAG = timedelta(minutes=30)


def captures(board_dir: str) -> list[tuple[datetime, str]]:
    dirs = [board_dir] if os.path.exists(os.path.join(board_dir, "captured_utc.txt")) else sorted(
        os.path.dirname(p) for p in glob.glob(os.path.join(board_dir, "*", "captured_utc.txt"))
    )  # fmt: skip
    return sorted(
        (instant(open(os.path.join(d, "captured_utc.txt")).read().strip()), d) for d in dirs
    )


def answers(capture_dir: str) -> list:
    return [
        json.load(open(p))
        for p in sorted(
            glob.glob(os.path.join(capture_dir, "r*.json")),
            key=lambda p: int(os.path.basename(p)[1:-5]),
        )
    ]


def merged(board_dir: str, read_one, back: timedelta | None) -> dict:
    """read_one(capture_dir) -> [(key, row, scheduled)]. A flight's row comes
    from the latest capture that has it with an actual time, else the latest."""
    best: dict = {}
    spans: dict[str, list] = {}
    for when, d in captures(board_dir):
        by_kind: dict[str, list[datetime]] = {}
        for key, row, sched in read_one(d):
            by_kind.setdefault(row["kind"], []).append(sched)
            actual = not row["time_type"].endswith("scheduled")
            old = best.get(key)
            if old is None or actual or not old[0]:
                best[key] = (actual, row)
        for kind, scheds in by_kind.items():
            lo = min(scheds) if back is None else max(when - back, min(scheds))
            hi = min(when - LAG, max(scheds) - MAX_EARLY)
            if lo + MAX_DELAY < hi:
                spans.setdefault(kind, []).append((lo + MAX_DELAY, hi))
    coverage = {}
    for kind, ss in spans.items():
        runs: list[list] = []
        for a, b in sorted(ss):
            if runs and a <= runs[-1][1]:
                runs[-1][1] = max(runs[-1][1], b)
            else:
                runs.append([a, b])
        a, b = max(runs, key=lambda r: r[1] - r[0])
        coverage[kind] = (a, b)
    return {"rows": [r for _, r in best.values()], "coverage": coverage}


def designators(*codes) -> str:
    return "/".join(dict.fromkeys(c.strip().upper() for c in codes if c and c.strip()))


def sfo(board_dir: str, iata: str) -> dict:
    """flysfo.com flight-status feed: one entry per marketing flight (codeshare
    entries carry is_code_share). actual_aod_time ("arrival or departure") and
    the block times are local with offset. Lists from four hours back, by
    scheduled time."""
    del iata

    def read_one(d):
        out = []
        for page in answers(d):
            for f in page.get("data", []):
                if f.get("is_code_share") or "cancel" in (f.get("remark") or "").lower():
                    continue
                kind = "departure" if f["flight_kind"] == "Departure" else "arrival"
                sched = instant(f["scheduled_aod_time"])
                if f.get("actual_aod_time"):
                    when, ttype = instant(f["actual_aod_time"]), SFO_AOD[kind]
                elif f.get("actual_in_off_block_time"):
                    when, ttype = instant(f["actual_in_off_block_time"]), (
                        "offblock" if kind == "departure" else "onblock"
                    )
                else:
                    when, ttype = sched, f"{kind[:3]}_scheduled"
                code = (f.get("airline") or {}).get("iata_code") or ""
                flight = designators(
                    f"{code}{f['flight_number']}",
                    *(
                        f"{(c.get('marketing_airline') or {}).get('iata_code') or ''}{c.get('marketing_flight_number') or ''}"
                        for c in f.get("code_shares") or []
                    ),
                )
                out.append(
                    (f["flight_id"],
                     {"flight": flight, "id": None, "airline": None, "kind": kind, "time": when, "time_type": ttype,
                      "type": (f.get("aircraft_transport_type") or {}).get("icao_code"), "status": f.get("remark")},
                     sched)
                )  # fmt: skip
        return out

    return merged(board_dir, read_one, timedelta(hours=4))


def dfw(board_dir: str, iata: str) -> dict:
    """api.dfwairport.mobi flights feed (epoch seconds): operating flights only,
    no aircraft type. Lists roughly from 4 h 45 min back by best-known time;
    BACK is set shorter."""
    del iata

    def read_one(d):
        out = []
        for page in answers(d):
            for f in (page.get("data") or {}).get("flights", []):
                if f.get("isDeleted") or f.get("status") == "Canceled":
                    continue
                kind = "arrival" if f["arrival"] else "departure"
                sched = datetime.fromtimestamp(f["scheduledTimestamp"], timezone.utc)
                if f.get("actualTimestamp"):
                    when = datetime.fromtimestamp(f["actualTimestamp"], timezone.utc)
                    ttype = DFW_ACTUAL[kind]
                else:
                    when, ttype = sched, f"{kind[:3]}_scheduled"
                out.append(
                    (f["id"],
                     {"flight": designators(f.get("operatingAirlineFlightNumber"), f.get("codeShareFlightNumber")),
                      "id": None, "airline": None, "kind": kind, "time": when, "time_type": ttype, "type": None,
                      "status": f.get("status")},
                     sched)
                )  # fmt: skip
        return out

    return merged(board_dir, read_one, timedelta(hours=4, minutes=30))


def changi(board_dir: str, iata: str) -> dict:
    """Changi GraphQL pages (local SGT, UTC+8), each capture paged back with
    "Show earlier flights", so a capture covers its own pages' schedule span.
    Departures carry only an off-block time; arrivals an actual time."""
    del iata
    sgt = timezone(timedelta(hours=8))

    def local(s: str) -> datetime:
        return datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=sgt).astimezone(timezone.utc)

    def read_one(d):
        out = []
        for page in answers(d):
            for f in ((page.get("data") or {}).get("getFlights") or {}).get("flights", []):
                if "cancel" in (f.get("flight_status") or "").lower():
                    continue
                kind = "departure" if f["direction"] == "DEP" else "arrival"
                sched = local(f"{f['scheduled_date']} {f['scheduled_time']}")
                if kind == "departure" and f.get("offblock_timestamp"):
                    when, ttype = local(f["offblock_timestamp"]), "offblock"
                elif kind == "arrival" and f.get("actual_timestamp"):
                    when, ttype = local(f["actual_timestamp"]), CHANGI_ARR_ACTUAL
                else:
                    when, ttype = sched, f"{kind[:3]}_scheduled"
                out.append(
                    ((kind, f["flight_number"], f["scheduled_date"]),
                     {"flight": designators(f["flight_number"], *(f.get("slave_flights") or [])),
                      "id": None, "airline": None, "kind": kind, "time": when, "time_type": ttype,
                      "type": f.get("aircraft_type"), "status": f.get("flight_status")},
                     sched)
                )  # fmt: skip
        return out

    return merged(board_dir, read_one, None)


# Actual-time types, measured in the dry runs against detections (S23); until
# then the wider "type not stated" tolerances.
SFO_AOD = {"departure": "dep_unknown", "arrival": "arr_unknown"}
DFW_ACTUAL = {"departure": "dep_unknown", "arrival": "arr_unknown"}
CHANGI_ARR_ACTUAL = "arr_unknown"

BOARDS = {"heathrow": heathrow, "jfk": jfk, "kansai": kansai, "sfo": sfo, "dfw": dfw, "changi": changi}

# -- Matching


def identify(d: dict, b: dict) -> int | None:
    if d["kind"] != b["kind"]:
        return None
    if d["id"] is not None and (d["id"] == b["id"] or d["id"] in b.get("ids", ())):
        return 0
    if (
        b["type"]
        and d["type"]
        and d["airline"]
        and ALIASES.get(d["airline"], d["airline"]) == b["airline"]
        and d["type"] == b["type"]
    ):
        return 1
    return None


def match(det: list[dict], board: list[dict]) -> dict[int, tuple[int, int]]:
    pairs = []
    for i, d in enumerate(det):
        for j, b in enumerate(board):
            how = identify(d, b)
            if how is None:
                continue
            lo, hi = TOL[b["time_type"]]
            diff = d["time"] - b["time"]
            if lo <= diff <= hi:
                pairs.append((how, abs(diff), i, j))
    pairs.sort()
    out, used = {}, set()
    for how, _, i, j in pairs:
        if i not in out and j not in used:
            out[i] = (j, how)
            used.add(j)
    return out


# -- Proposal r4 §5 identity rules (owner, 2026-11-16): no curated tables.

PLAIN = re.compile(r"[A-Z]{3}0*(\d{1,4})")
# An airline designator (2 characters with at least one letter, optionally a
# third letter), then the flight number. A bare number isn't a designator.
DESIGNATOR = re.compile(r"(?:[A-Z][A-Z0-9]|[0-9][A-Z])[A-Z]?0*(\d{1,4})")
COINCIDENCE_SHIFT = timedelta(hours=3)


def plain_number(callsign: str | None) -> int | None:
    """The flight number of a plain flight-number callsign (3 letters + digits)."""
    m = PLAIN.fullmatch((callsign or "").strip().upper())
    return int(m.group(1)) if m else None


def board_numbers(b: dict) -> set[int]:
    """Every flight number a board movement is listed under (operating and codeshares)."""
    if "numbers" in b:
        return set(b["numbers"])
    out = set()
    for code in re.split(r"[/\s]+", b["flight"].upper()):
        m = DESIGNATOR.fullmatch(code)
        if m:
            out.add(int(m.group(1)))
    return out


def in_tolerance(d: dict, b: dict, shift: timedelta = timedelta(0)) -> bool:
    lo, hi = TOL[b["time_type"]]
    return d["kind"] == b["kind"] and lo <= d["time"] + shift - b["time"] <= hi


# The widest tolerances: a detection this far from a board row can still match it.
ENV_LO = min(lo for lo, _ in TOL.values())
ENV_HI = max(hi for _, hi in TOL.values())


def norm_type(t: str | None) -> str | None:
    return (t or "").strip().upper() or None


def excluded(b: dict, actual_kinds: set[str]) -> bool:
    """For a movement kind the board gives actual times for, a row with only a
    scheduled time is no evidence for a detection: it can't match one and isn't
    in the found denominator."""
    return b["kind"] in actual_kinds and b["time_type"].endswith("scheduled")


def candidates(board: list[dict], actual_kinds: set[str]) -> list[int]:
    return [j for j, b in enumerate(board) if not excluded(b, actual_kinds)]


def match_r4(
    det: list[dict],
    board: list[dict],
    shift: timedelta = timedelta(0),
    actual_kinds: set[str] = frozenset(),
    typeless_fit: set[int] | None = None,
) -> tuple[dict[int, tuple[int, int]], set[int]]:
    """Returns ({detection: (board row, rule)}, unidentified detections).
    If typeless_fit is given, it collects the unidentified detections that a
    row with no aircraft type fits: with that type known, they might match.

    Rule 1: a plain flight-number callsign matches a board row listed under the
    same number, same movement, time within tolerance, whatever the airline
    prefix; one-to-one, closest time first.
    Rule 2, for every other detection, against the rows rule 1 left unmatched
    (all of them, so the order of detections doesn't matter): it matches on
    aircraft type only if exactly one of those rows fits and that row's type is
    known and equal. A row with no type may fit any type, so it makes the
    detection unidentified, never matched. No fitting row: unmatched (counts as
    false). Several: unidentified. No detection type: unidentified. If two
    detections each fit only the same row, neither is confirmed: unidentified."""
    rows = candidates(board, actual_kinds)
    numbers = {j: board_numbers(board[j]) for j in rows}
    pairs = sorted(
        (abs(d["time"] + shift - board[j]["time"]), i, j)
        for i, d in enumerate(det)
        if (n := plain_number(d["callsign"])) is not None
        for j in rows
        if n in numbers[j] and in_tolerance(d, board[j], shift)
    )
    out: dict[int, tuple[int, int]] = {}
    used: set[int] = set()
    for _, i, j in pairs:
        if i not in out and j not in used:
            out[i] = (j, 0)
            used.add(j)
    left = [j for j in rows if j not in used]
    unid: set[int] = set()
    claims: dict[int, list[int]] = {}
    for i, d in enumerate(det):
        if plain_number(d["callsign"]) is not None:
            continue
        dtype = norm_type(d["type"])
        if dtype is None:
            unid.add(i)
            continue
        fits = [
            j
            for j in left
            if in_tolerance(d, board[j], shift)
            and norm_type(board[j]["type"]) in (None, dtype)
        ]
        if len(fits) == 1 and norm_type(board[fits[0]]["type"]) == dtype:
            claims.setdefault(fits[0], []).append(i)
        elif fits:
            unid.add(i)
            if typeless_fit is not None and any(
                norm_type(board[j]["type"]) is None for j in fits
            ):
                typeless_fit.add(i)
    for j, claimants in claims.items():
        if len(claimants) == 1:
            out[claimants[0]] = (j, 1)
        else:
            unid.update(claimants)
    return out, unid


def coincidence(
    det: list[dict],
    board: list[dict],
    hour: list[int],
    actual_kinds: set[str],
    coverage: dict[str, tuple[datetime, datetime]],
) -> dict:
    """Both rules again with the hour's detections shifted 3 h each way: every
    match there is coincidental. Upper bound (owner, 2026-12-10): a shifted
    detection that a row with no aircraft type fits counts as coincidental too,
    since with the type known it might match; a board with no aircraft types
    at all is exempt (rule 2 can't match on it in the recorded hour either).
    A direction is measurable only if, for each
    movement kind among the detections, the board reader declared its capture
    complete over the whole range a shifted detection could match (shifted
    times widened by the tolerances), and no row of that kind in that range is
    excluded for lacking an actual time. The check needs both directions."""
    sub = [det[i] for i in hour]
    typed_board = any(norm_type(b["type"]) for b in board)
    out = {}
    for name, shift in (("+3h", COINCIDENCE_SHIFT), ("-3h", -COINCIDENCE_SHIFT)):
        possible: set[int] = set()
        matched, _ = match_r4(sub, board, shift, actual_kinds, possible)
        if not typed_board:
            possible = set()
        measurable = bool(sub)
        for kind in {d["kind"] for d in sub}:
            times = [d["time"] + shift for d in sub if d["kind"] == kind]
            lo, hi = min(times) - ENV_HI, max(times) - ENV_LO
            span = coverage.get(kind)
            if span is None or not (span[0] <= lo and hi <= span[1]):
                measurable = False
            elif any(
                b["kind"] == kind
                and lo <= b["time"] <= hi
                and excluded(b, actual_kinds)
                for b in board
            ):
                measurable = False
        out[name] = {
            "detections": len(sub),
            "matches": len(matched),
            "possible": len(possible),  # typeless rows: might have matched
            "measurable": measurable,
            "rate": (
                round((len(matched) + len(possible)) / len(sub), 3) if sub else None
            ),
        }
    return out


def coincidence_passes(c: dict) -> bool:
    """At most 1% coincidental (matched or possible) in each direction, both
    measurable."""
    return all(
        v["measurable"]
        and (v["matches"] + v.get("possible", 0)) * 100 <= v["detections"]
        for v in c.values()
    )


def hour_checks(c: dict, coinc: dict, actual_for_every_kind: bool) -> dict:
    """§5 thresholds on exact counts; rounded rates are for display only. An
    hour also needs actual board times for every movement kind it lists."""
    return {
        "actual times for every movement kind": actual_for_every_kind,
        "found >= 90%": c["board"] > 0 and c["matched"] * 10 >= c["board"] * 9,
        "false <= 5%": c["detections"] > 0 and c["unmatched"] * 20 <= c["detections"],
        "worst_case_false <= 10%": c["all_detections"] > 0
        and (c["unmatched"] + c["unidentified"]) * 10 <= c["all_detections"],
        "coincidence <= 1%": coincidence_passes(coinc),
    }


def main() -> int:
    args = sys.argv[1:]
    rules = "r4" if "--rules=r4" in args else "2026-11-15"
    args = [a for a in args if a != "--rules=r4"]
    if any(a.startswith("--") for a in args) or len(args) != 6 or args[0] not in BOARDS:
        print(__doc__, file=sys.stderr)
        return 64
    kind, det_path, rec_dir, board_dir, iata, hour = args[:6]
    start = utc(hour)
    end = start + HOUR
    types = {}
    for f in sorted(glob.glob(os.path.join(rec_dir, "*.json"))):
        for a in json.load(open(f)).get("ac", []):
            if a.get("t"):
                types[a["hex"]] = a["t"]
    loaded = BOARDS[kind](board_dir, iata)
    # A reader may declare the span per movement kind its capture is complete
    # for: {"rows": [...], "coverage": {"departure": (from, to), ...}}.
    board = loaded["rows"] if isinstance(loaded, dict) else loaded
    coverage = loaded.get("coverage", {}) if isinstance(loaded, dict) else {}
    board_has_types = any(
        norm_type(b["type"]) if rules == "r4" else b["type"] for b in board
    )
    hour_actual = [
        b for b in board if start <= b["time"] < end and not b["time_type"].endswith("scheduled")
    ]  # fmt: skip
    has_actual = bool(hour_actual)
    actual_kinds = {b["kind"] for b in hour_actual}
    hour_kinds = {b["kind"] for b in board if start <= b["time"] < end}
    # r4 takes every detection that could match a row in the hour.
    env = (ENV_LO, ENV_HI) if rules == "r4" else (-SLACK, SLACK)
    det = []
    for m in json.load(open(det_path)):
        t = utc(m["time_from"]) + (utc(m["time_to"]) - utc(m["time_from"])) / 2
        if start + env[0] <= t < end + env[1]:
            cs = (m.get("callsign") or "").strip().upper() or None
            det.append(
                {
                    **m,
                    "callsign": cs,
                    "time": t,
                    "id": number_id(cs),
                    "airline": cs[:3] if cs else None,
                    "type": types.get(m["id"]),
                }
            )
    if rules == "r4":
        matched, unid_r4 = match_r4(det, board, actual_kinds=actual_kinds)
    else:
        matched, unid_r4 = match(det, board), set()
    used = {j for j, _ in matched.values()}

    def in_hour(t):
        return start <= t < end

    def counted(
        b,
    ):  # scheduled-only flights leave the denominator when the board has actual times
        if rules == "r4":  # per movement kind
            return in_hour(b["time"]) and not excluded(b, actual_kinds)
        return in_hour(b["time"]) and not (
            has_actual and b["time_type"].endswith("scheduled")
        )

    def identified(i):
        d = det[i]
        if rules == "r4":
            return i not in unid_r4
        return d["id"] is not None or (
            board_has_types and d["airline"] is not None and d["type"] is not None
        )

    def figures(method=None):
        bh = [j for j, b in enumerate(board) if counted(b)]
        dh = [
            i
            for i, d in enumerate(det)
            if in_hour(d["time"]) and method in (None, d["method"])
        ]
        unid = [i for i in dh if i not in matched and not identified(i)]
        ident = [i for i in dh if i not in unid]
        found = sum(
            1
            for j in bh
            if j
            in {matched[i][0] for i in matched if method in (None, det[i]["method"])}
        )
        false = sum(1 for i in ident if i not in matched)
        out = {
            "board": len(bh), "matched": found, "found": round(found / len(bh), 3) if bh else None,
            "detections": len(ident), "unmatched": false, "false": round(false / len(ident), 3) if ident else None,
            "unidentified": len(unid),
        }  # fmt: skip
        if rules == "r4":  # §5: (unmatched + unidentified) ÷ all detections
            out["all_detections"] = len(dh)
            out["worst_case_false"] = (
                round((false + len(unid)) / len(dh), 3) if dh else None
            )
        return out

    # §9 (P5-b): a board where under 80% of the hour's movements carry a usable
    # identity (a flight number we can map, or an aircraft type for rule 2) isn't compared.
    hour_board = [b for b in board if counted(b)]

    def has_identity(b):
        if rules == "r4":  # a flight number (rule 1) or an aircraft type (rule 2)
            return bool(board_numbers(b) or norm_type(b.get("type")))
        return bool(b.get("id") or b.get("ids") or (b.get("type") and b.get("airline")))

    with_identity = [b for b in hour_board if has_identity(b)]
    share = len(with_identity) / len(hour_board) if hour_board else 0.0
    if share < 0.8:
        print(json.dumps({"result": "not assessed", "reason": f"board identity coverage {share:.0%} < 80% (§9)",
                          "board": len(hour_board), "with_identity": len(with_identity)}, indent=1))  # fmt: skip
        return 2

    combined = figures()
    rule2_name = "aircraft_type" if rules == "r4" else "airline_type"
    hour_det = [i for i, d in enumerate(det) if in_hour(d["time"])]
    extra = {}
    if rules == "r4":
        coinc = coincidence(det, board, hour_det, actual_kinds, coverage)
        checks = hour_checks(
            combined, coinc, bool(hour_kinds) and hour_kinds <= actual_kinds
        )
        extra = {"coincidence": coinc, "hour_checks": checks,
                 "actual_times_by_kind": {k: k in actual_kinds for k in sorted(hour_kinds)}}  # fmt: skip
    result = {
        "rule": (
            "proposal r4 §5: plain number any prefix, then unique aircraft type"
            if rules == "r4"
            else "§9 2026-11-15: flight number, then airline + aircraft type + movement"
        ),
        **extra,
        "board_identity_coverage": round(share, 3),
        "hour": [start.isoformat(), end.isoformat()],
        "evidence": "actual times" if has_actual else "scheduled-time comparison (weaker evidence)",
        "board_types_available": board_has_types,
        "combined": combined, "observed": figures("observed"), "inferred": figures("inferred"),
        "matched_by": {"flight_number": sum(1 for _, h in matched.values() if h == 0),
                       rule2_name: sum(1 for _, h in matched.values() if h == 1)},
        "missed_board": [
            {"flight": b["flight"], "kind": b["kind"], "time": b["time"].isoformat(), "time_type": b["time_type"], "type": b["type"]}
            for j, b in enumerate(board) if counted(b) and j not in used
        ],
        "unmatched_detections": [
            {"callsign": d["callsign"], "kind": d["kind"], "method": d["method"], "time": d["time"].isoformat(), "type": d["type"],
             "identified": identified(i)}
            for i, d in enumerate(det) if in_hour(d["time"]) and i not in matched
        ],
        "matches": [
            {"callsign": det[i]["callsign"], "flight": board[j]["flight"], "kind": board[j]["kind"],
             "by": "flight_number" if h == 0 else rule2_name,
             "detected": det[i]["time"].isoformat(), "board": board[j]["time"].isoformat(), "time_type": board[j]["time_type"]}
            for i, (j, h) in sorted(matched.items(), key=lambda x: det[x[0]]["time"]) if in_hour(det[i]["time"])
        ],
    }  # fmt: skip
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
