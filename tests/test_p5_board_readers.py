"""scripts/p5_compare.py board readers for P5' (sfo, dfw, changi): parsing,
merging captures, the declared coverage and its evidence, on synthetic
captures."""

import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "p5_compare.py"
spec = importlib.util.spec_from_file_location("p5_compare_readers", SCRIPT)
p5 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p5)

C0 = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
MIN = timedelta(minutes=1)


def capture(root: Path, name: str, when: datetime, *pages) -> Path:
    """pages: answers, or (answer, request body) pairs."""
    d = root / name
    d.mkdir(parents=True)
    (d / "captured_utc.txt").write_text(when.isoformat().replace("+00:00", "Z") + "\n")
    for i, page in enumerate(pages):
        answer, request = page if isinstance(page, tuple) else (page, None)
        (d / f"r{i}.json").write_text(json.dumps(answer))
        if request is not None:
            (d / f"r{i}.json.request").write_text(request)
    return d


# -- SFO


def sfo_row(fid, kind="Departure", sched=C0, aod=None, block=None, **extra):
    def iso(t):
        return t.astimezone(timezone(timedelta(hours=-8))).isoformat() if t else None

    return {"flight_id": fid, "flight_kind": kind, "airline": {"iata_code": fid.split("/")[0]},
            "flight_number": fid.split("/")[1], "scheduled_aod_time": iso(sched), "actual_aod_time": iso(aod),
            "actual_in_off_block_time": iso(block), "remark": "On time",
            "code_shares": [{"marketing_airline": {"iata_code": "KQ"}, "marketing_flight_number": "7268"}],
            "aircraft_transport_type": {"icao_code": "A321"}, **extra}  # fmt: skip


def sfo_rows(board_dir):
    return {r["flight"]: r for r in p5.sfo(str(board_dir), "SFO")["rows"]}


def test_sfo_reads_times_types_and_codeshares(tmp_path):
    t = C0 - 3 * HOUR
    capture(tmp_path, "c1", C0, {"data": [
        sfo_row("UA/15/D/x", sched=t, aod=t + 20 * MIN, block=t + 5 * MIN),
        sfo_row("UA/15/D/x", sched=t, aod=t + 20 * MIN, is_code_share=True, flight_number="7268"),
        sfo_row("B6/16/A/x", kind="Arrival", sched=t, block=t + 9 * MIN),
        sfo_row("AS/17/D/x", sched=t + HOUR),
        sfo_row("AS/18/D/x", sched=t, remark="Cancelled"),
    ]})  # fmt: skip
    rows = sfo_rows(tmp_path)
    assert set(rows) == {"UA15/KQ7268", "B616/KQ7268", "AS17/KQ7268"}
    ua = rows["UA15/KQ7268"]
    assert (ua["kind"], ua["time"], ua["time_type"], ua["type"]) == (
        "departure", t + 20 * MIN, p5.SFO_AOD["departure"], "A321")  # fmt: skip
    assert p5.board_numbers(ua) == {15, 7268}
    b6 = rows["B616/KQ7268"]
    assert (b6["kind"], b6["time"], b6["time_type"]) == (
        "arrival",
        t + 9 * MIN,
        "onblock",
    )
    assert rows["AS17/KQ7268"]["time_type"] == "dep_scheduled"


def test_merge_keeps_the_latest_actual_time_and_ignores_later_scheduled_only(tmp_path):
    t = C0 - 2 * HOUR
    capture(tmp_path, "c1", C0, {"data": [sfo_row("UA/1/D/x", sched=t, aod=t)]})
    capture(tmp_path, "c2", C0 + HOUR, {"data": [
        sfo_row("UA/1/D/x", sched=t),  # actual time dropped again: keep c1's
        sfo_row("UA/2/D/x", sched=t, aod=t),
    ]})  # fmt: skip
    capture(
        tmp_path,
        "c3",
        C0 + 2 * HOUR,
        {"data": [sfo_row("UA/2/D/x", sched=t, aod=t + 4 * MIN)]},
    )
    rows = sfo_rows(tmp_path)
    assert rows["UA1/KQ7268"]["time"] == t and "possible_from" not in rows["UA1/KQ7268"]
    assert rows["UA2/KQ7268"]["time"] == t + 4 * MIN


def test_merge_drops_a_flight_a_later_capture_cancels(tmp_path):
    capture(tmp_path, "c1", C0, {"data": [sfo_row("UA/9/D/x", sched=C0 + HOUR)]})
    capture(
        tmp_path,
        "c2",
        C0 + HOUR,
        {"data": [sfo_row("UA/9/D/x", sched=C0 + HOUR, remark="Cancelled")]},
    )
    assert sfo_rows(tmp_path) == {}


def test_merge_keeps_a_flight_reinstated_after_a_cancellation(tmp_path):
    capture(
        tmp_path,
        "c1",
        C0,
        {"data": [sfo_row("UA/9/D/x", sched=C0 + HOUR, remark="Cancelled")]},
    )
    capture(tmp_path, "c2", C0 + HOUR, {"data": [sfo_row("UA/9/D/x", sched=C0 + HOUR)]})
    assert set(sfo_rows(tmp_path)) == {"UA9/KQ7268"}


def test_unresolved_row_could_move_any_time_from_its_schedule(tmp_path):
    # Listed at 16:00 without a time: it may have moved at 14:10 and posted
    # late, so a later listing doesn't narrow when it could have moved.
    s = C0 - 2 * HOUR
    capture(tmp_path, "c1", C0, {"data": [sfo_row("UA/1/D/x", sched=s)]})
    capture(tmp_path, "c2", C0 + HOUR, {"data": [sfo_row("UA/1/D/x", sched=s)]})
    (row,) = p5.sfo(str(tmp_path), "SFO")["rows"]
    assert row["time_type"] == "dep_scheduled"
    assert row["possible_from"] == s - p5.MIN_EARLY
    assert p5.could_move_in(row, s + 10 * MIN, s + 20 * MIN)


def test_unresolved_row_could_move_early_before_its_listing(tmp_path):
    s = C0 + 3 * HOUR  # listed well before it is due
    capture(
        tmp_path, "c1", C0, {"data": [sfo_row("UA/1/A/x", kind="Arrival", sched=s)]}
    )
    (row,) = p5.sfo(str(tmp_path), "SFO")["rows"]
    assert row["possible_from"] == s - p5.MIN_EARLY


def spread(start: datetime, hours: int, kind="Departure"):
    """A scheduled-only row every 30 min from start."""
    return [sfo_row(f"UA/{i}/{kind[0]}/x", kind=kind, sched=start + 30 * i * MIN)
            for i in range(2 * hours + 1)]  # fmt: skip


def sfo_coverage(board_dir):
    return p5.sfo(str(board_dir), "SFO")["coverage"]


def test_coverage_of_one_capture(tmp_path):
    capture(tmp_path, "c1", C0, {"data": spread(C0 - 4 * HOUR, 12)})
    # listed from C - 4h: [+ delay margin, C - lag]
    assert sfo_coverage(tmp_path) == {"departure": (C0 - 2 * HOUR, C0 - 30 * MIN)}


def test_coverage_joins_listings_and_ends_at_the_last_capture(tmp_path):
    for k in range(4):
        when = C0 + k * HOUR
        capture(tmp_path, f"c{k}", when, {"data": spread(when - 4 * HOUR, 12)})
    assert sfo_coverage(tmp_path)["departure"] == (
        C0 - 2 * HOUR,
        C0 + 3 * HOUR - 30 * MIN,
    )


def test_coverage_breaks_at_a_listing_gap(tmp_path):
    for k, h in enumerate((0, 1, 10)):  # listings [-4h, 0], [-3h, 1h], [6h, 10h]
        when = C0 + h * HOUR
        capture(tmp_path, f"c{k}", when, {"data": spread(when - 4 * HOUR, 4)})
    assert sfo_coverage(tmp_path)["departure"] == (C0 - 2 * HOUR, C0)


def test_coverage_keeps_the_longest_run_wherever_it_is(tmp_path):
    for k, h in enumerate((0, 9, 10)):  # listings [-4h, 0], [5h, 10h]
        when = C0 + h * HOUR
        capture(tmp_path, f"c{k}", when, {"data": spread(when - 4 * HOUR, 4)})
    assert sfo_coverage(tmp_path)["departure"] == (C0 + 7 * HOUR, C0 + 9 * HOUR)


def test_coverage_starts_no_earlier_than_the_earliest_row(tmp_path):
    first = C0 - HOUR  # board starts later than BACK would allow
    capture(tmp_path, "c1", C0 + 2 * HOUR, {"data": spread(first, 8)})
    assert sfo_coverage(tmp_path)["departure"][0] == first + p5.MIN_DELAY


def test_sfo_coverage_uses_back_when_the_board_lists_older_rows(tmp_path):
    old = [sfo_row("UA/900/D/x", sched=C0 - 9 * HOUR)]
    capture(tmp_path, "c1", C0, {"data": old + spread(C0 - 4 * HOUR, 12)})
    assert sfo_coverage(tmp_path)["departure"][0] == C0 - 4 * HOUR + p5.MIN_DELAY


def test_coverage_ends_before_the_latest_row_less_the_early_margin(tmp_path):
    capture(tmp_path, "c1", C0, {"data": spread(C0 - 4 * HOUR, 4)})  # rows end at C
    assert sfo_coverage(tmp_path)["departure"][1] == C0 - p5.MIN_EARLY


def test_coverage_is_per_movement_kind(tmp_path):
    capture(tmp_path, "c1", C0, {"data": spread(C0 - 4 * HOUR, 12)})
    assert "arrival" not in sfo_coverage(tmp_path)


def test_delay_margin_grows_with_the_latest_flight_seen(tmp_path):
    late = sfo_row("UA/800/D/x", sched=C0 - 4 * HOUR, aod=C0 - HOUR)  # 3 h late
    capture(tmp_path, "c1", C0, {"data": spread(C0 - 4 * HOUR, 12) + [late]})
    out = p5.sfo(str(tmp_path), "SFO")
    assert out["coverage"]["departure"][0] == C0 - HOUR
    assert out["margins"]["delay"]["departure"] == "3:00:00"


def test_early_margin_grows_with_the_earliest_flight_seen(tmp_path):
    early = sfo_row("UA/800/D/x", sched=C0 + 9 * HOUR, aod=C0 - 4 * HOUR)  # 13 h early
    capture(tmp_path, "c1", C0, {"data": spread(C0 - 4 * HOUR, 12) + [early]})
    # listing ends at C + 9h; less 13 h
    assert sfo_coverage(tmp_path) == {}
    early["actual_aod_time"] = (C0 + 6 * HOUR).isoformat()  # 3 h early
    capture(
        tmp_path / "b",
        "c1",
        C0 + 7 * HOUR,
        {"data": spread(C0 - 4 * HOUR, 13) + [early]},
    )
    assert sfo_coverage(tmp_path / "b")["departure"][1] == C0 + 9 * HOUR - 3 * HOUR


def test_lag_margin_grows_to_bound_a_late_posted_actual_time(tmp_path):
    t = C0 - 50 * MIN  # moved 50 min before c1, which still had no time; c2 has it
    capture(
        tmp_path,
        "c1",
        C0,
        {"data": spread(C0 - 4 * HOUR, 12) + [sfo_row("UA/800/D/x", sched=t)]},
    )
    capture(
        tmp_path,
        "c2",
        C0 + HOUR,
        {"data": spread(C0 - 3 * HOUR, 12) + [sfo_row("UA/800/D/x", sched=t, aod=t)]},
    )
    out = p5.sfo(str(tmp_path), "SFO")
    assert out["margins"]["lag"] == "1:50:00"  # posted by c2 at the latest
    assert out["coverage"]["departure"][1] == C0 + HOUR - 110 * MIN


def test_coverage_ends_at_the_last_capture_listing_the_kind(tmp_path):
    capture(tmp_path, "c1", C0, {"data": spread(C0 - 4 * HOUR, 12)})
    capture(
        tmp_path, "c2", C0 + 3 * HOUR, {"data": spread(C0 - HOUR, 12)}, {"data": []}
    )  # two answers
    assert sfo_coverage(tmp_path)["departure"][1] == C0 - p5.MIN_LAG


def test_capture_with_more_than_one_answer_lists_nothing(tmp_path):
    rows = spread(C0 - 4 * HOUR, 12)
    capture(tmp_path, "c1", C0, {"data": rows[:10]}, {"data": rows[10:]})
    out = p5.sfo(str(tmp_path), "SFO")
    assert out["coverage"] == {} and len(out["rows"]) == len(rows)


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
    t = C0 - 2 * HOUR
    capture(tmp_path, "c1", C0, {"data": {"flights": [
        dfw_row("AA4075", sched=t, actual=t + 7 * MIN, status="Departed"),
        dfw_row("AA12", arrival=True, sched=t),
        dfw_row("AA13", sched=t, status="Canceled"),
    ]}})  # fmt: skip
    rows = {r["flight"]: r for r in p5.dfw(str(tmp_path), "DFW")["rows"]}
    assert set(rows) == {"AA4075", "AA12"}
    assert (rows["AA4075"]["time"], rows["AA4075"]["time_type"], rows["AA4075"]["type"]) == (
        t + 7 * MIN, p5.DFW_ACTUAL["departure"], None)  # fmt: skip
    assert (rows["AA12"]["kind"], rows["AA12"]["time_type"]) == (
        "arrival",
        "arr_scheduled",
    )


def test_dfw_keeps_a_distinct_codeshare_number(tmp_path):
    capture(tmp_path, "c1", C0, {"data": {"flights": [dfw_row("AA1", cs="BA9")]}})
    (row,) = p5.dfw(str(tmp_path), "DFW")["rows"]
    assert row["flight"] == "AA1/BA9" and p5.board_numbers(row) == {1, 9}


def test_merge_keeps_designators_from_every_capture(tmp_path):
    t = C0 - HOUR
    capture(
        tmp_path, "c1", C0, {"data": {"flights": [dfw_row("AA1", cs="BA9", sched=t)]}}
    )
    capture(
        tmp_path,
        "c2",
        C0 + HOUR,
        {"data": {"flights": [dfw_row("AA1", sched=t, actual=t)]}},
    )
    row = p5.dfw(str(tmp_path), "DFW")["rows"][0]
    assert p5.board_numbers(row) == {1, 9} and row["time_type"] != "dep_scheduled"


def test_dfw_coverage_uses_back_when_the_board_lists_older_rows(tmp_path):
    old = [dfw_row("AA900", sched=C0 - 9 * HOUR)]
    rows = [dfw_row(f"AA{i}", sched=C0 - 4 * HOUR + 30 * i * MIN) for i in range(25)]
    capture(tmp_path, "c1", C0, {"data": {"flights": old + rows}})
    cov = p5.dfw(str(tmp_path), "DFW")["coverage"]
    assert cov["departure"][0] == C0 - timedelta(hours=4, minutes=30) + p5.MIN_DELAY


# -- Changi


def changi_page(*flights, next_token="T-next"):
    return {
        "data": {"getFlights": {"next_token": next_token, "flights": list(flights)}}
    }


def changi_request(direction="dep", prev=True, token=None):
    query = (f'query {{ getFlights(direction: "{direction}" ' + (', prev:"true" ' if prev else "")
             + (f', next_token:"{token}"' if token else "") + ', page_size:"20") { flights { flight_number } } }')  # fmt: skip
    return json.dumps({"query": query})


def changi_row(number, direction="DEP", sched="2026-12-08 20:00", offblock=None, actual=None,
               status="Departed", slaves=()):  # fmt: skip
    date, time = sched.split()
    return {"flight_number": number, "direction": direction, "scheduled_date": date, "scheduled_time": time,
            "offblock_timestamp": offblock, "actual_timestamp": actual, "flight_status": status,
            "slave_flights": list(slaves), "aircraft_type": "A359"}  # fmt: skip


def sgt(t: datetime) -> str:
    return (t + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M")


def test_changi_reads_local_times_offblock_and_arrival_actuals(tmp_path):
    capture(tmp_path, "c1", C0 + 6 * HOUR, changi_page(
        changi_row("SQ154", offblock="2026-12-08 20:12", slaves=["LX9084", "A31221"]),
        changi_row("TR42", sched="2026-12-08 20:05"),  # no off-block yet
        changi_row("QF2", direction="ARR", actual="2026-12-08 19:49", status="Landed"),
        changi_row("SQ9", status="Cancelled"),
    ))  # fmt: skip
    rows = {r["flight"]: r for r in p5.changi(str(tmp_path), "SIN")["rows"]}
    assert set(rows) == {"SQ154/LX9084/A31221", "TR42", "QF2"}
    sq = rows["SQ154/LX9084/A31221"]
    assert (sq["time"], sq["time_type"], sq["type"]) == (
        C0 + 12 * MIN,
        "offblock",
        "A359",
    )
    assert p5.board_numbers(sq) == {154, 9084, 1221}
    assert (rows["TR42"]["time"], rows["TR42"]["time_type"]) == (
        C0 + 5 * MIN,
        "dep_scheduled",
    )
    qf = rows["QF2"]
    assert (qf["kind"], qf["time"], qf["time_type"]) == (
        "arrival",
        C0 - 11 * MIN,
        p5.CHANGI_ARR_ACTUAL,
    )


def test_changi_keeps_two_legs_of_one_number_on_one_day(tmp_path):
    capture(tmp_path, "c1", C0, changi_page(
        changi_row("SQ1", sched="2026-12-08 08:00"), changi_row("SQ1", sched="2026-12-08 18:00")))  # fmt: skip
    assert len(p5.changi(str(tmp_path), "SIN")["rows"]) == 2


def changi_pages(first: datetime, n_pages: int, per_page: int = 4):
    """Departure pages going back in time from first, each per_page rows 15
    min apart, newest first, chained by tokens T0, T1, ..."""
    pages = []
    for k in range(n_pages):
        rows = [changi_row(f"SQ{k}{i}", sched=sgt(first - (k * per_page + i) * 15 * MIN), offblock=None)
                for i in range(per_page)]  # fmt: skip
        pages.append(
            (
                changi_page(*rows, next_token=f"T{k}"),
                changi_request(token=f"T{k - 1}" if k else None),
            )
        )
    return pages


def test_changi_coverage_is_the_token_chain(tmp_path):
    first = C0 - HOUR
    anchor = (changi_page(changi_row("XX1", sched=sgt(C0))), changi_request(prev=False))
    capture(tmp_path, "c1", C0 + HOUR, anchor, *changi_pages(first, 5))
    low = first - 19 * 15 * MIN
    cov = p5.changi(str(tmp_path), "SIN")["coverage"]
    assert cov["departure"] == (low + MIN + p5.MIN_DELAY, first - MIN - p5.MIN_EARLY)


def test_changi_coverage_stops_at_a_broken_chain(tmp_path):
    first = C0 + 4 * HOUR
    pages = changi_pages(first, 5, per_page=12)
    page2, _ = pages[2]
    pages[2] = (page2, changi_request(token="lost"))  # page 2 doesn't follow page 1
    capture(tmp_path, "c1", C0 + 6 * HOUR, *pages)
    low = first - 23 * 15 * MIN  # end of page 1
    cov = p5.changi(str(tmp_path), "SIN")["coverage"]
    assert cov["departure"][0] == low + MIN + p5.MIN_DELAY


def test_changi_without_requests_declares_no_coverage(tmp_path):
    pages = [page for page, _ in changi_pages(C0, 5)]
    capture(tmp_path, "c1", C0 + HOUR, *pages)
    out = p5.changi(str(tmp_path), "SIN")
    assert out["coverage"] == {} and len(out["rows"]) == 20


# -- Use in the comparison


def test_unresolved_row_blocks_windows_after_possible_from():
    row = {
        "kind": "departure",
        "time": C0,
        "time_type": "dep_scheduled",
        "possible_from": C0 - 5 * HOUR,
    }
    assert p5.could_move_in(row, C0 + 2 * HOUR, C0 + 3 * HOUR)  # late without limit
    assert not p5.could_move_in(row, C0 - 8 * HOUR, C0 - 6 * HOUR)
    legacy = {k: v for k, v in row.items() if k != "possible_from"}
    assert not p5.could_move_in(legacy, C0 + 2 * HOUR, C0 + 3 * HOUR)
    assert p5.could_move_in(legacy, C0 - HOUR, C0 + HOUR)


@pytest.mark.parametrize("board", ["sfo", "dfw", "changi"])
def test_new_boards_need_r4(monkeypatch, board):
    monkeypatch.setattr(
        sys,
        "argv",
        ["p5_compare.py", board, "d.json", "rec", "b", "X", "2026-12-08T10:00:00Z"],
    )
    assert p5.main() == 64


def test_changi_chain_stops_at_a_repeated_cursor(tmp_path):
    first = C0 + 4 * HOUR
    pages = changi_pages(first, 3, per_page=12)
    page1, _ = pages[1]
    page1["data"]["getFlights"]["next_token"] = "T0"  # points back at itself
    pages[2] = (pages[2][0], changi_request(token="T9"))
    capture(tmp_path, "c1", C0 + 6 * HOUR, *pages)
    cov = p5.changi(str(tmp_path), "SIN")["coverage"]  # returns: no endless loop
    assert cov["departure"][0] == first - 23 * 15 * MIN + MIN + p5.MIN_DELAY


def test_changi_chain_with_two_starts_lists_nothing(tmp_path):
    pages = changi_pages(C0, 3, per_page=12)
    pages.append(
        (changi_page(changi_row("XX1", sched=sgt(C0))), changi_request(token=None))
    )
    capture(tmp_path, "c1", C0 + 6 * HOUR, *pages)
    assert p5.changi(str(tmp_path), "SIN")["coverage"] == {}


def test_changi_revised_cancellation_leaves_missing_evidence(tmp_path):
    # SQ1 listed for 20:00, then cancelled under a revised 20:30: the 20:00
    # row stays without a time, which blocks the windows after it.
    capture(
        tmp_path,
        "c1",
        C0,
        changi_page(changi_row("SQ1", sched="2026-12-08 20:00", status="Scheduled")),
    )
    capture(
        tmp_path,
        "c2",
        C0 + HOUR,
        changi_page(changi_row("SQ1", sched="2026-12-08 20:30", status="Cancelled")),
    )
    (row,) = p5.changi(str(tmp_path), "SIN")["rows"]
    assert row["time_type"] == "dep_scheduled" and p5.could_move_in(row, C0, C0 + HOUR)


def test_lag_bound_follows_a_corrected_actual_time(tmp_path):
    # c1 (16:00) no time; c2 (17:00) shows 15:00; c3 (18:00) corrects to 16:10:
    # the 16:10 time posted by 18:00 at the latest, and c1/c2 didn't show it.
    s = C0 + 3 * HOUR  # 15:00
    caps = [(C0 + 4 * HOUR, None), (C0 + 5 * HOUR, s), (C0 + 6 * HOUR, s + 70 * MIN)]
    for k, (when, aod) in enumerate(caps):
        capture(
            tmp_path, f"c{k}", when, {"data": [sfo_row("UA/1/D/x", sched=s, aod=aod)]}
        )
    out = p5.sfo(str(tmp_path), "SFO")
    assert out["margins"]["lag"] == "1:50:00"
