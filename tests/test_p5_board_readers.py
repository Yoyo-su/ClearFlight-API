"""scripts/p5_compare.py board readers for P5' (sfo, dfw, changi): parsing,
merging captures and the declared coverage, on synthetic captures."""

import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "p5_compare.py"
spec = importlib.util.spec_from_file_location("p5_compare_readers", SCRIPT)
p5 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p5)

C0 = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


def capture(root: Path, name: str, when: datetime, *pages) -> Path:
    d = root / name
    d.mkdir(parents=True)
    (d / "captured_utc.txt").write_text(when.isoformat().replace("+00:00", "Z") + "\n")
    for i, page in enumerate(pages):
        (d / f"r{i}.json").write_text(json.dumps(page))
    return d


# -- SFO


def sfo_row(fid, kind="Departure", sched=C0, aod=None, block=None, **extra):
    def iso(t):
        return t.astimezone(timezone(timedelta(hours=-8))).isoformat() if t else None

    number = fid.split("/")[1]
    return {"flight_id": fid, "flight_kind": kind, "airline": {"iata_code": fid.split("/")[0]},
            "flight_number": number, "scheduled_aod_time": iso(sched), "actual_aod_time": iso(aod),
            "actual_in_off_block_time": iso(block), "remark": "On time",
            "code_shares": [{"marketing_airline": {"iata_code": "KQ"}, "marketing_flight_number": "7268"}],
            "aircraft_transport_type": {"icao_code": "A321"}, **extra}  # fmt: skip


def test_sfo_reads_times_types_and_codeshares(tmp_path):
    t = C0 - timedelta(hours=3)
    capture(tmp_path, "c1", C0, {"data": [
        sfo_row("UA/15/D/x", sched=t, aod=t + timedelta(minutes=20), block=t + timedelta(minutes=5)),
        sfo_row("UA/15/D/x", sched=t, aod=t + timedelta(minutes=20), is_code_share=True, flight_number="7268"),
        sfo_row("B6/16/A/x", kind="Arrival", sched=t, block=t + timedelta(minutes=9)),
        sfo_row("AS/17/D/x", sched=t + timedelta(hours=1)),
        sfo_row("AS/18/D/x", sched=t, remark="Cancelled"),
    ]})  # fmt: skip
    rows = {r["flight"]: r for r in p5.sfo(str(tmp_path), "SFO")["rows"]}
    assert set(rows) == {"UA15/KQ7268", "B616/KQ7268", "AS17/KQ7268"}
    ua = rows["UA15/KQ7268"]
    assert (ua["kind"], ua["time"], ua["time_type"], ua["type"]) == (
        "departure",
        t + timedelta(minutes=20),
        p5.SFO_AOD["departure"],
        "A321",
    )
    assert p5.board_numbers(ua) == {15, 7268}
    b6 = rows["B616/KQ7268"]
    assert (b6["kind"], b6["time"], b6["time_type"]) == (
        "arrival",
        t + timedelta(minutes=9),
        "onblock",
    )
    assert rows["AS17/KQ7268"]["time_type"] == "dep_scheduled"


def test_merge_keeps_the_latest_actual_time_and_ignores_later_scheduled_only(tmp_path):
    t = C0 - timedelta(hours=2)
    capture(tmp_path, "c1", C0, {"data": [sfo_row("UA/1/D/x", sched=t, aod=t)]})
    capture(tmp_path, "c2", C0 + timedelta(hours=1), {"data": [
        sfo_row("UA/1/D/x", sched=t),  # actual time dropped again: keep c1's
        sfo_row("UA/2/D/x", sched=t, aod=t),
    ]})  # fmt: skip
    capture(tmp_path, "c3", C0 + timedelta(hours=2), {"data": [
        sfo_row("UA/2/D/x", sched=t, aod=t + timedelta(minutes=4)),  # corrected later
    ]})  # fmt: skip
    rows = {r["flight"]: r for r in p5.sfo(str(tmp_path), "SFO")["rows"]}
    assert (
        rows["UA1/KQ7268"]["time"] == t
        and rows["UA1/KQ7268"]["time_type"] != "dep_scheduled"
    )
    assert rows["UA2/KQ7268"]["time"] == t + timedelta(minutes=4)


def test_merge_seen_only_scheduled_stays_scheduled(tmp_path):
    t = C0 - timedelta(hours=1)
    capture(tmp_path, "c1", C0, {"data": [sfo_row("UA/1/D/x", sched=t)]})
    capture(
        tmp_path,
        "c2",
        C0 + timedelta(hours=1),
        {"data": [sfo_row("UA/9/D/x", sched=C0)]},
    )
    rows = {r["flight"]: r for r in p5.sfo(str(tmp_path), "SFO")["rows"]}
    assert rows["UA1/KQ7268"]["time_type"] == "dep_scheduled"


def spread(start: datetime, hours: int, kind="Departure"):
    """A row every 30 min from start, scheduled only."""
    return [sfo_row(f"UA/{i}/{kind[0]}/x", kind=kind, sched=start + timedelta(minutes=30 * i))
            for i in range(2 * hours + 1)]  # fmt: skip


def test_coverage_of_one_capture(tmp_path):
    capture(tmp_path, "c1", C0, {"data": spread(C0 - timedelta(hours=4), 12)})
    cov = p5.sfo(str(tmp_path), "SFO")["coverage"]
    # [C - 4h + MAX_DELAY, C - LAG]
    assert cov == {"departure": (C0 - timedelta(hours=2), C0 - timedelta(minutes=30))}


def test_coverage_joins_captures_an_hour_apart(tmp_path):
    for k in range(4):
        when = C0 + timedelta(hours=k)
        capture(
            tmp_path, f"c{k}", when, {"data": spread(when - timedelta(hours=4), 12)}
        )
    cov = p5.sfo(str(tmp_path), "SFO")["coverage"]
    assert cov["departure"] == (
        C0 - timedelta(hours=2),
        C0 + timedelta(hours=2, minutes=30),
    )


def test_coverage_breaks_at_a_gap_and_keeps_the_longest_run(tmp_path):
    for k, h in enumerate((0, 1, 2, 5)):  # 3 h gap: spans don't meet
        when = C0 + timedelta(hours=h)
        capture(
            tmp_path, f"c{k}", when, {"data": spread(when - timedelta(hours=4), 12)}
        )
    cov = p5.sfo(str(tmp_path), "SFO")["coverage"]
    assert cov["departure"] == (
        C0 - timedelta(hours=2),
        C0 + timedelta(hours=1, minutes=30),
    )


def test_coverage_starts_no_earlier_than_the_earliest_row(tmp_path):
    first = C0 - timedelta(hours=1)  # board starts later than BACK would allow
    capture(tmp_path, "c1", C0 + timedelta(hours=2), {"data": spread(first, 8)})
    cov = p5.sfo(str(tmp_path), "SFO")["coverage"]
    assert cov["departure"][0] == first + p5.MAX_DELAY


def test_coverage_ends_before_the_latest_row_less_max_early(tmp_path):
    capture(
        tmp_path, "c1", C0, {"data": spread(C0 - timedelta(hours=4), 4)}
    )  # rows end at C
    cov = p5.sfo(str(tmp_path), "SFO")["coverage"]
    assert cov["departure"][1] == C0 - p5.MAX_EARLY


def test_coverage_is_per_movement_kind(tmp_path):
    capture(tmp_path, "c1", C0, {"data": spread(C0 - timedelta(hours=4), 12)})
    assert "arrival" not in p5.sfo(str(tmp_path), "SFO")["coverage"]


def test_single_capture_folder_is_read_directly(tmp_path):
    d = capture(tmp_path, "c1", C0, {"data": [sfo_row("UA/1/D/x", sched=C0)]})
    assert len(p5.sfo(str(d), "SFO")["rows"]) == 1


# -- DFW


def dfw_row(number, arrival=False, sched=C0, actual=None, status="Scheduled", cs=None):
    return {"id": f"{number}{arrival}", "arrival": arrival, "operatingAirlineFlightNumber": number,
            "codeShareFlightNumber": cs or number, "status": status,
            "scheduledTimestamp": int(sched.timestamp()),
            "actualTimestamp": int(actual.timestamp()) if actual else None}  # fmt: skip


def test_dfw_reads_epoch_times_and_skips_cancelled(tmp_path):
    t = C0 - timedelta(hours=2)
    capture(tmp_path, "c1", C0, {"data": {"flights": [
        dfw_row("AA4075", sched=t, actual=t + timedelta(minutes=7), status="Departed"),
        dfw_row("AA12", arrival=True, sched=t),
        dfw_row("AA13", sched=t, status="Canceled"),
    ]}})  # fmt: skip
    rows = {r["flight"]: r for r in p5.dfw(str(tmp_path), "DFW")["rows"]}
    assert set(rows) == {"AA4075", "AA12"}
    assert (
        rows["AA4075"]["time"],
        rows["AA4075"]["time_type"],
        rows["AA4075"]["type"],
    ) == (t + timedelta(minutes=7), p5.DFW_ACTUAL["departure"], None)
    assert (rows["AA12"]["kind"], rows["AA12"]["time_type"]) == (
        "arrival",
        "arr_scheduled",
    )


def test_dfw_keeps_a_distinct_codeshare_number(tmp_path):
    capture(tmp_path, "c1", C0, {"data": {"flights": [dfw_row("AA1", cs="BA9")]}})
    (row,) = p5.dfw(str(tmp_path), "DFW")["rows"]
    assert row["flight"] == "AA1/BA9" and p5.board_numbers(row) == {1, 9}


# -- Changi


def changi_page(*flights):
    return {"data": {"getFlights": {"flights": list(flights)}}}


def changi_row(number, direction="DEP", sched="2026-12-08 20:00", offblock=None, actual=None,
               status="Departed", slaves=()):  # fmt: skip
    date, time = sched.split()
    return {"flight_number": number, "direction": direction, "scheduled_date": date, "scheduled_time": time,
            "offblock_timestamp": offblock, "actual_timestamp": actual, "flight_status": status,
            "slave_flights": list(slaves), "aircraft_type": "A359"}  # fmt: skip


def test_changi_reads_local_times_offblock_and_arrival_actuals(tmp_path):
    capture(tmp_path, "c1", C0 + timedelta(hours=6), changi_page(
        changi_row("SQ154", offblock="2026-12-08 20:12", slaves=["LX9084", "A31221"]),
        changi_row("TR42", sched="2026-12-08 20:05"),  # no off-block yet
        changi_row("QF2", direction="ARR", actual="2026-12-08 19:49", status="Landed"),
        changi_row("SQ9", status="Cancelled"),
    ))  # fmt: skip
    rows = {r["flight"]: r for r in p5.changi(str(tmp_path), "SIN")["rows"]}
    assert set(rows) == {"SQ154/LX9084/A31221", "TR42", "QF2"}
    sq = rows["SQ154/LX9084/A31221"]
    assert (sq["time"], sq["time_type"], sq["type"]) == (
        C0 + timedelta(minutes=12),
        "offblock",
        "A359",
    )
    assert p5.board_numbers(sq) == {154, 9084, 1221}
    assert (rows["TR42"]["time"], rows["TR42"]["time_type"]) == (
        C0 + timedelta(minutes=5),
        "dep_scheduled",
    )
    qf = rows["QF2"]
    assert (qf["kind"], qf["time"], qf["time_type"]) == (
        "arrival",
        C0 - timedelta(minutes=11),
        p5.CHANGI_ARR_ACTUAL,
    )


def test_changi_coverage_is_its_pages_schedule_span(tmp_path):
    def local(t):
        return (t + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M")

    first, last = C0 - timedelta(hours=6), C0 + timedelta(hours=3)
    rows = [changi_row(f"SQ{i}", sched=local(first + timedelta(minutes=30 * i)))
            for i in range(int((last - first) / timedelta(minutes=30)) + 1)]  # fmt: skip
    capture(tmp_path, "c1", C0 + timedelta(hours=1), changi_page(*rows))
    cov = p5.changi(str(tmp_path), "SIN")["coverage"]
    # no BACK: from the earliest row + MAX_DELAY; to capture - LAG
    assert cov["departure"] == (first + p5.MAX_DELAY, C0 + timedelta(minutes=30))


def test_coverage_keeps_the_longest_run_wherever_it_is(tmp_path):
    for k, h in enumerate((0, 3, 4, 5)):  # 1.5 h run, then a 3.5 h run
        when = C0 + timedelta(hours=h)
        capture(
            tmp_path, f"c{k}", when, {"data": spread(when - timedelta(hours=4), 12)}
        )
    cov = p5.sfo(str(tmp_path), "SFO")["coverage"]
    assert cov["departure"] == (
        C0 + timedelta(hours=1),
        C0 + timedelta(hours=4, minutes=30),
    )


def test_coverage_uses_back_when_the_board_lists_older_rows(tmp_path):
    # DFW-style: a few rows scheduled long before the board's window (delayed
    # flights) don't make the capture complete back to them.
    old = [dfw_row("AA900", sched=C0 - timedelta(hours=9))]
    rows = [
        dfw_row(f"AA{i}", sched=C0 - timedelta(hours=4) + timedelta(minutes=30 * i))
        for i in range(25)
    ]
    capture(tmp_path, "c1", C0, {"data": {"flights": old + rows}})
    cov = p5.dfw(str(tmp_path), "DFW")["coverage"]
    assert cov["departure"][0] == C0 - timedelta(hours=4, minutes=30) + p5.MAX_DELAY


def test_sfo_coverage_uses_back_when_the_board_lists_older_rows(tmp_path):
    old = [sfo_row("UA/900/D/x", sched=C0 - timedelta(hours=9))]
    capture(tmp_path, "c1", C0, {"data": old + spread(C0 - timedelta(hours=4), 12)})
    cov = p5.sfo(str(tmp_path), "SFO")["coverage"]
    assert cov["departure"][0] == C0 - timedelta(hours=4) + p5.MAX_DELAY
