"""scripts/p5_compare.py --rules=r4: proposal r4 §5 identity rules, worst-case
false and the coincidence check, on synthetic boards and detections."""

import importlib.util
import itertools
import json
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "p5_compare.py"
spec = importlib.util.spec_from_file_location("p5_compare", SCRIPT)
p5 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p5)

H = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)


def at(minutes: float) -> datetime:
    return H + timedelta(minutes=minutes)


def det(callsign, minutes, kind="departure", type_=None, method="observed"):
    return {"callsign": callsign, "time": at(minutes), "kind": kind, "type": type_,
            "method": method, "id": p5.number_id(callsign),
            "airline": callsign[:3] if callsign else None}  # fmt: skip


def board(flight, minutes, kind="departure", type_=None, time_type="airborne"):
    return {"flight": flight, "time": at(minutes), "kind": kind, "type": type_,
            "time_type": time_type, "id": None, "airline": None, "status": ""}  # fmt: skip


@pytest.mark.parametrize(
    "flight, numbers",
    [
        ("B6156/QR4024", {156, 4024}),  # airline code ending in a digit
        ("D7532", {532}),
        ("BAW1", {1}),
        ("SQ0012", {12}),
        ("JL123 BA7011", {123, 7011}),
        ("BAW35LF", set()),  # an ATC callsign carries no flight number
        ("156", set()),  # a bare number isn't a designator
        ("B6 0156", set()),
        ("3K123", {123}),
    ],
)
def test_board_numbers(flight, numbers):
    assert p5.board_numbers({"flight": flight}) == numbers


def test_plain_number():
    assert p5.plain_number("EDV5150") == 5150
    assert p5.plain_number("ual0012 ") == 12
    assert p5.plain_number("BAW35LF") is None
    assert p5.plain_number("N123AB") is None
    assert p5.plain_number(None) is None


def test_rule1_matches_whatever_the_airline_prefix():
    d = [det("EDV5150", 10)]
    b = [board("DL5150/AF1234", 11)]
    matched, unid = p5.match_r4(d, b)
    assert matched == {0: (0, 0)} and unid == set()
    # Witness: the 2026-11-15 rule (prefix tables) can't match it.
    assert p5.match(d, [{**b[0], "id": "DAL5150", "ids": {"DAL5150"}}]) == {}


def test_rule1_needs_same_movement_and_tolerance():
    b = [board("AA100", 10)]
    assert p5.match_r4([det("AAL100", 10, kind="arrival")], b)[0] == {}
    assert p5.match_r4([det("AAL100", 16)], b)[0] == {}  # airborne: ±5 min
    assert p5.match_r4([det("AAL100", 15)], b)[0] == {0: (0, 0)}


def test_rule1_one_to_one_closest_time_first():
    d = [det("AAL100", 10), det("AAL100", 13)]
    b = [board("AA100", 12)]
    matched, _ = p5.match_r4(d, b)
    assert matched == {1: (0, 0)}  # 1 min away beats 2 min away


def test_rule2_unique_type_matches():
    d = [det("BAW35LF", 10, type_="A320")]
    b = [board("BA1", 11, type_="A320"), board("BA2", 12, type_="B77W")]
    assert p5.match_r4(d, b) == ({0: (0, 1)}, set())


def test_rule2_several_fitting_is_unidentified():
    d = [det("BAW35LF", 10, type_="A320")]
    b = [board("BA1", 11, type_="A320"), board("BA2", 12, type_="A320")]
    assert p5.match_r4(d, b) == ({}, {0})


def test_rule2_no_fitting_flight_is_unmatched_not_unidentified():
    d = [det("BAW35LF", 10, type_="A320")]
    b = [board("BA2", 12, type_="B77W")]
    assert p5.match_r4(d, b) == ({}, set())


def test_rule2_without_detection_type_is_unidentified():
    d = [det("BAW35LF", 10), det(None, 10)]
    assert p5.match_r4(d, [board("BA1", 11, type_="A320")]) == ({}, {0, 1})


def test_rule2_board_without_types_cannot_confirm():
    d = [det("BAW35LF", 10, type_="A320")]
    assert p5.match_r4(d, [board("BA1", 11)]) == ({}, {0})


def test_rule2_ambiguity_is_not_hidden_by_an_earlier_rule2_match():
    # Two A320 rows left by rule 1; the 10:04 detection fits both, so it is
    # unidentified even though the 10:00 detection fits only the first.
    d = [det("BAW35LF", 0, type_="A320"), det("BAW77", 4, type_="A320")]
    d[1]["callsign"] = "BAW77XY"
    b = [board("BA1", 0, type_="A320"), board("BA2", 8, type_="A320")]
    assert p5.match_r4(d, b) == ({0: (0, 1)}, {1})
    # Same result in the other detection order.
    assert p5.match_r4(d[::-1], b) == ({1: (0, 1)}, {0})


def test_rule2_two_detections_claiming_one_row_are_both_unidentified():
    d = [det("BAW35LF", 10, type_="A320"), det("BAW36LF", 11, type_="A320")]
    assert p5.match_r4(d, [board("BA1", 11, type_="A320")]) == ({}, {0, 1})


def test_rule2_blank_types_count_as_unknown():
    d = [det("BAW35LF", 10, type_="A320")]
    assert p5.match_r4(d, [board("BA1", 11, type_="")]) == ({}, {0})
    assert p5.match_r4(
        [det("BAW35LF", 10, type_="")], [board("BA1", 11, type_="A320")]
    ) == ({}, {0})
    assert p5.match_r4(d, [board("BA1", 11, type_=" ")]) == ({}, {0})
    assert p5.match_r4(d, [board("BA1", 11, type_=" a320 ")]) == ({0: (0, 1)}, set())


def test_actual_only_board_ignores_scheduled_rows():
    d = [det("AAL100", 10)]
    b = [board("AA100", 10, time_type="dep_scheduled")]
    assert p5.match_r4(d, b)[0] == {0: (0, 0)}
    assert p5.match_r4(d, b, actual_kinds={"departure"}) == ({}, set())  # false
    # Only the kind with actual times loses its scheduled rows.
    assert p5.match_r4(d, b, actual_kinds={"arrival"})[0] == {0: (0, 0)}


def test_rule2_counts_only_flights_rule1_left():
    # Rule 1 takes BA1 first, so BA2 is the only A320 left: a unique match.
    d = [det("BAW35LF", 10, type_="A320"), det("BAW1", 11, type_="A320")]
    b = [board("BA1", 11, type_="A320"), board("BA2", 12, type_="A320")]
    assert p5.match_r4(d, b) == ({1: (0, 0), 0: (1, 1)}, set())


def day_board(kind="departure", time_type="airborne", type_=None):
    """Rows every 30 min from 05:00 to 15:00: covers the hour ±3 h and tolerances."""
    return [board(f"ZZ{9000 + k}", -300 + 30 * k, kind=kind, time_type=time_type, type_=type_)
            for k in range(21)]  # fmt: skip


FULL = {"departure": (at(-300), at(300)), "arrival": (at(-300), at(300))}


def coinc(d, b, coverage=FULL, actual_kinds=frozenset()):
    return p5.coincidence(d, b, list(range(len(d))), set(actual_kinds), coverage)


def test_coincidence_counts_shifted_matches():
    d = [det("AAL100", 10), det("DAL200", 20)]
    b = day_board() + [board("XX100", 10 + 180)]  # XX100 three hours later
    c = coinc(d, b)
    assert c["+3h"] == {"detections": 2, "matches": 1, "possible": 0, "measurable": True,
                        "rate": 0.5}  # fmt: skip
    assert c["-3h"]["matches"] == 0 and c["-3h"]["measurable"]
    assert not p5.coincidence_passes(c)


def test_coincidence_passes_only_when_both_directions_are_measurable():
    d = [det("AAL100", 10)]
    assert p5.coincidence_passes(coinc(d, day_board()))
    later_only = {k: (at(0), at(300)) for k in FULL}  # capture complete from 10:00
    c = coinc(d, day_board(), later_only)
    assert c["+3h"]["measurable"] and not c["-3h"]["measurable"]
    assert not p5.coincidence_passes(c)


def test_coincidence_match_outside_the_old_window_still_counts():
    # dep_scheduled tolerance reaches 75 min: 10:10 + 3 h matches a 12:00 row.
    d = [det("AAL100", 10)]
    b = day_board() + [board("XX100", 120, time_type="dep_scheduled")]
    c = coinc(d, b)
    assert c["+3h"]["matches"] == 1 and not p5.coincidence_passes(c)


def test_coincidence_without_declared_coverage_is_not_measurable():
    # Rows at both ends don't prove the capture between them is complete.
    c = coinc([det("AAL100", 10)], day_board(), coverage={})
    assert not c["+3h"]["measurable"] and not p5.coincidence_passes(c)


def unresolved(flight, minutes, possible_from, kind="departure", type_=None):
    """Listed, never seen moving: it may have gone any time from possible_from."""
    return {
        **board(
            flight, minutes, kind=kind, type_=type_, time_type=f"{kind[:3]}_scheduled"
        ),
        "possible_from": at(possible_from),
    }


ACTUAL = {"departure", "arrival"}


def verdict(c, way="+3h"):
    return (c[way]["matches"], c[way]["possible"], c[way]["measurable"])


def test_coincidence_unresolved_row_with_the_same_number_is_possible():
    # A scheduled-only row at 13:10 on a kind with actual times: it might have
    # moved then, so the shifted AAL100 might match it. Counts, so it fails.
    d = [det("AAL100", 10)]
    b = day_board() + [board("XX100", 190, time_type="dep_scheduled")]
    c = coinc(d, b, actual_kinds={"departure"})
    assert c["+3h"] == {"detections": 1, "matches": 0, "possible": 1, "measurable": True,
                        "rate": 1.0}  # fmt: skip
    assert not p5.coincidence_passes(c)


def test_coincidence_unrelated_unresolved_row_does_not_count():
    # Owner 2026-12-20: a delayed flight no detection could match changes nothing.
    d = [det("AAL100", 10)]
    c = coinc(d, day_board() + [unresolved("XX900", -200, -260)], actual_kinds=ACTUAL)
    assert verdict(c) == verdict(c, "-3h") == (0, 0, True)
    assert p5.coincidence_passes(c)


def test_coincidence_unresolved_row_counts_in_every_window_after_possible_from():
    d = [det("AAL100", 10)]
    for start, plus, minus in ((-260, 1, 1), (0, 1, 0), (260, 0, 0)):
        late = unresolved("XX100", -200, start)
        c = coinc(d, day_board() + [late], actual_kinds=ACTUAL)
        assert (c["+3h"]["possible"], c["-3h"]["possible"]) == (plus, minus), start


def test_coincidence_unresolved_row_uses_the_widest_tolerance():
    # Shifted detection at 13:10; the widest tolerance lets it match a row up to
    # 60 min later, and the row's eventual time type isn't known.
    d = [det("AAL100", 10)]
    edge = 190 - p5.ENV_LO.total_seconds() / 60
    for start, possible in ((edge, 1), (edge + 1, 0)):
        c = coinc(
            d, day_board() + [unresolved("XX100", 200, start)], actual_kinds=ACTUAL
        )
        assert c["+3h"]["possible"] == possible


@pytest.mark.parametrize(
    "type_, kind, possible",
    [("A320", "departure", 1), ("B77W", "departure", 0), (None, "departure", 1), ("A320", "arrival", 0)],
)  # fmt: skip
def test_coincidence_unresolved_row_by_aircraft_type(type_, kind, possible):
    d = [det("BAW35LF", 10, type_="A320")]
    b = day_board(type_="B77W") + [unresolved("XX900", -200, -260, kind, type_)]
    assert coinc(d, b, actual_kinds=ACTUAL)["+3h"]["possible"] == possible


def test_coincidence_unresolved_row_on_a_board_without_types():
    # Rule 2 can't match on such a board, whenever the flight moved.
    d = [det("BAW35LF", 10, type_="A320")]
    c = coinc(d, day_board() + [unresolved("XX900", -200, -260)], actual_kinds=ACTUAL)
    assert verdict(c) == (0, 0, True)


def test_coincidence_unresolved_row_can_free_a_match_for_another_detection():
    # AAL100 holds XX100 until YY100 moves closer to it. XX100 is then left over
    # and makes the second A320 ambiguous, so the first one gets XX1 to itself:
    # a match gained by a detection YY100 itself could never match.
    d = [
        det("BAW35LF", 0, type_="A320"),
        det("BAW36LF", 45, type_="A320"),
        det("AAL100", 59),
    ]
    rows = [board("XX1", 185, type_="A320", time_type="dep_unknown"),
            board("XX100", 220, type_="A320", time_type="dep_unknown")]  # fmt: skip
    late = unresolved("YY100", 0, 241, type_="B77W")
    moved = {**late, "time": at(243), "time_type": "dep_unknown"}
    assert moved["time"] >= late["possible_from"]
    before, _ = p5.match_r4(d, rows, p5.COINCIDENCE_SHIFT, ACTUAL)
    after, _ = p5.match_r4(d, rows + [moved], p5.COINCIDENCE_SHIFT, ACTUAL)
    assert (set(before), set(after)) == ({2}, {0, 2})
    assert verdict(coinc(d, rows + [late], actual_kinds=ACTUAL)) == (1, 2, True)


def test_coincidence_unresolved_row_without_possible_from_may_have_moved_any_time():
    # Codex 2026-12-20: scheduled 10:00, it may still have left at 13:10.
    d = [det("AAL100", 10)]
    late = board("XX100", 0, time_type="dep_scheduled")
    c = coinc(d, day_board() + [late], actual_kinds=ACTUAL)
    assert verdict(c) == verdict(c, "-3h") == (0, 1, True)


def test_coincidence_matched_detection_is_not_also_possible():
    # AAL100 already matches XX100; an unresolved YY100 could take the match,
    # but it is one coincidental detection either way.
    d = [det("AAL100", 10)]
    b = day_board() + [board("XX100", 190), unresolved("YY100", 190, 100)]
    c = coinc(d, b, actual_kinds=ACTUAL)
    assert verdict(c) == (1, 0, True) and c["+3h"]["rate"] == 1.0


@pytest.mark.parametrize("way, shift", [("+3h", 180), ("-3h", -180)])
def test_coincidence_possible_bounds_every_way_the_flights_could_have_moved(way, shift):
    """Brute force: whatever times the unresolved flights moved at, the matches
    never exceed matches + possible."""
    rng = random.Random(20261220 + shift)
    delta = timedelta(minutes=shift)
    actual_types = {
        "departure": ["airborne", "offblock", "dep_unknown"],
        "arrival": ["landed", "onblock", "arr_unknown"],
    }
    created = 0
    for _ in range(300):
        types = ["A320", "B738", None]
        kinds = rng.choice([["departure"], ["arrival"], ["departure", "arrival"]])
        d = [det(rng.choice(["AAL1", "DAL2", "BAW35LF", "BAW36LF", None]), rng.randrange(0, 60, 5),
                 rng.choice(kinds), rng.choice(types)) for _ in range(rng.randint(1, 4))]  # fmt: skip
        fixed = []
        for _ in range(rng.randint(0, 3)):
            kind = rng.choice(kinds)
            fixed.append(board(rng.choice(["XX1", "XX2", "XX1/YY2", "ZZ9"]), shift + rng.randrange(-40, 70, 5),
                               kind, rng.choice(types), rng.choice(actual_types[kind])))  # fmt: skip
        late = []
        for _ in range(rng.randint(1, 2)):
            row = unresolved(rng.choice(["XX1", "XX2", "ZZ8"]), 0, shift + rng.choice([-240, 20, 50]),
                             rng.choice(kinds), rng.choice(types))  # fmt: skip
            if rng.random() < 0.25:
                del row["possible_from"]
            late.append(row)
        c = p5.coincidence(d, fixed + late, list(range(len(d))), ACTUAL, FULL)[way]
        ends = [rng.choice(actual_types[b["kind"]]) for b in late]
        most = 0
        for when in itertools.product(
            [None, *range(shift - 40, shift + 80, 10)], repeat=len(late)
        ):
            rows = [{**b, "time": at(m), "time_type": e} for b, m, e in zip(late, when, ends)
                    if m is not None and at(m) >= b.get("possible_from", at(m))]  # fmt: skip
            most = max(most, len(p5.match_r4(d, fixed + rows, delta, ACTUAL)[0]))
        assert most <= c["matches"] + c["possible"], (d, fixed, late)
        created += c["matches"] < most
    assert created > 30  # the flights' times really did create matches


def test_coincidence_counts_typeless_fits_as_possible_on_a_typed_board():
    # Round 3: the shifted A320 is fitted only by a row with no type. With the
    # type known it might match, so it counts against the 1% (owner: upper bound).
    d = [det("BAW35LF", 10, type_="A320")]
    b = day_board(type_="B77W") + [board("XX1", 190, type_=None)]
    c = coinc(d, b)
    assert (c["+3h"]["matches"], c["+3h"]["possible"], c["+3h"]["rate"]) == (0, 1, 1.0)
    assert not p5.coincidence_passes(c)
    # With the type filled in it is a real coincidental match: same verdict.
    b[-1]["type"] = "A320"
    c = coinc(d, b)
    assert (c["+3h"]["matches"], c["+3h"]["possible"]) == (1, 0)
    assert not p5.coincidence_passes(c)


def test_coincidence_board_without_types_is_exempt_from_possible():
    # No row has a type: rule 2 can't match on this board in the hour either.
    d = [det("BAW35LF", 0, type_="A320")]  # +3h lands on the 13:00 row
    c = coinc(d, day_board())
    assert c["+3h"]["possible"] == 0 and p5.coincidence_passes(c)


def test_coincidence_ambiguity_among_typed_rows_is_not_possible():
    d = [det("BAW35LF", 10, type_="A320")]
    b = day_board(type_="B77W") + [
        board("XX1", 188, type_="A320"),
        board("XX2", 192, type_="A320"),
    ]
    c = coinc(d, b)
    assert (c["+3h"]["matches"], c["+3h"]["possible"]) == (0, 0)
    assert p5.coincidence_passes(c)


def test_coincidence_needs_rows_of_the_detected_movement_kind():
    c = coinc(
        [det("AAL100", 10)], day_board(kind="arrival"), {"arrival": FULL["arrival"]}
    )
    assert not c["+3h"]["measurable"] and not c["-3h"]["measurable"]
    assert not p5.coincidence_passes(c)


def counts(board_, matched, ident, unmatched, unid):
    return {"board": board_, "matched": matched, "detections": ident,
            "unmatched": unmatched, "unidentified": unid, "all_detections": ident + unid}  # fmt: skip


PASSING_COINC = {
    k: {"detections": 100, "matches": 1, "measurable": True} for k in ("+3h", "-3h")
}


@pytest.mark.parametrize(
    "c, failing",
    [
        (counts(10, 9, 20, 1, 0), set()),  # exact boundaries pass
        (counts(209, 188, 20, 1, 0), {"found >= 90%"}),  # 89.95% rounds to 0.900
        (counts(10, 9, 2001, 101, 0), {"false <= 5%"}),  # 5.05% rounds to 0.050
        (
            counts(10, 9, 1890, 90, 111),
            {"worst_case_false <= 10%"},
        ),  # 201 of 2001 rounds to 0.100
    ],
)
def test_hour_checks_use_exact_counts(c, failing):
    checks = p5.hour_checks(c, PASSING_COINC, True)
    assert {k for k, ok in checks.items() if not ok} == failing


def test_hour_checks_need_actual_times_for_every_kind():
    checks = p5.hour_checks(counts(10, 9, 20, 1, 0), PASSING_COINC, False)
    assert not checks["actual times for every movement kind"]


def test_hour_checks_coincidence_boundary():
    over = {
        k: {"detections": 99, "matches": 1, "measurable": True} for k in ("+3h", "-3h")
    }
    assert not p5.hour_checks(counts(10, 9, 20, 1, 0), over, True)["coincidence <= 1%"]


def run_main(tmp_path, monkeypatch, capsys, dets, flights, polls=(), coverage=FULL):
    det_path = tmp_path / "det.json"
    det_path.write_text(json.dumps(dets))
    rec = tmp_path / "rec"
    rec.mkdir()
    (rec / "p.json").write_text(json.dumps({"ac": list(polls)}))
    loaded = {"rows": flights, "coverage": coverage}
    monkeypatch.setitem(p5.BOARDS, "fake", lambda _dir, _iata: loaded)
    monkeypatch.setattr(sys, "argv", ["p5_compare.py", "--rules=r4", "fake", str(det_path),
                                      str(rec), str(tmp_path), "XXX", H.isoformat()])  # fmt: skip
    assert p5.main() == 0
    return json.loads(capsys.readouterr().out)


def movement(id_, callsign, minutes, kind="departure", method="observed"):
    t = at(minutes).isoformat()
    return {"kind": kind, "method": method, "id": id_, "callsign": callsign,
            "time_from": t, "time_to": t}  # fmt: skip


def test_main_figures_and_checks(tmp_path, monkeypatch, capsys):
    dets = [
        movement("a1", "AAL100", 10),  # rule 1 match
        movement("a2", "EDV200", 20),  # rule 1, cross-prefix
        movement("a3", "UAL999", 30),  # numbered, no board flight: false
        movement("a4", "N123AB", 40),  # no plain number, type from the feed
        movement("a5", None, 50),  # no callsign, no type: unidentified
    ]
    flights = [
        board("AA100", 10),
        board("DL200", 20),
        board("ZZ300", 45, type_="C172"),
    ] + day_board()
    out = run_main(tmp_path, monkeypatch, capsys, dets, flights,
                   polls=[{"hex": "a4", "t": "C172"}])  # fmt: skip
    c = out["combined"]
    assert (c["board"], c["matched"]) == (
        5,
        3,
    )  # 2 ZZ rows of the day board fall in the hour
    assert (c["detections"], c["unmatched"], c["unidentified"]) == (4, 1, 1)
    assert c["false"] == 0.25 and c["worst_case_false"] == 0.4
    assert out["matched_by"] == {"flight_number": 2, "aircraft_type": 1}
    assert {k: v["matches"] for k, v in out["coincidence"].items()} == {
        "+3h": 0,
        "-3h": 0,
    }
    assert out["hour_checks"] == {"actual times for every movement kind": True,
                                  "found >= 90%": False, "false <= 5%": False,
                                  "worst_case_false <= 10%": False, "coincidence <= 1%": True}  # fmt: skip
    assert out["actual_times_by_kind"] == {"departure": True}


def test_main_one_kind_with_actuals_keeps_the_other_kinds_rows(
    tmp_path, monkeypatch, capsys
):
    dets = [movement("a1", "AAL100", 10)]
    flights = [board("AA100", 10), board("BA1", 20, kind="arrival", time_type="arr_scheduled"),
               board("BA2", 30, kind="arrival", time_type="arr_scheduled")]  # fmt: skip
    out = run_main(tmp_path, monkeypatch, capsys, dets, flights)
    assert (out["combined"]["board"], out["combined"]["matched"]) == (3, 1)
    assert out["actual_times_by_kind"] == {"arrival": False, "departure": True}
    assert not out["hour_checks"]["actual times for every movement kind"]


def test_main_takes_detections_across_the_widest_tolerance(
    tmp_path, monkeypatch, capsys
):
    # A scheduled 10:50 departure (no actual times on this board) detected at
    # 11:50: +60 min is inside the 75 min tolerance, outside the old 45 min cutoff.
    dets = [movement("a1", "AAL100", 110)]
    flights = [board("AA100", 50, time_type="dep_scheduled")]
    out = run_main(tmp_path, monkeypatch, capsys, dets, flights)
    assert out["combined"]["matched"] == 1


def test_main_without_r4_keeps_the_old_rule(tmp_path, monkeypatch, capsys):
    dets = [movement("a2", "EDV200", 20)]
    flights = [{**board("DL200", 20), "ids": {"DAL200"}}]
    det_path = tmp_path / "det.json"
    det_path.write_text(json.dumps(dets))
    rec = tmp_path / "rec"
    rec.mkdir()
    monkeypatch.setitem(p5.BOARDS, "fake", lambda _d, _i: flights)
    monkeypatch.setattr(sys, "argv", ["p5_compare.py", "fake", str(det_path), str(rec),
                                      str(tmp_path), "XXX", H.isoformat()])  # fmt: skip
    assert p5.main() == 0
    out = json.loads(capsys.readouterr().out)
    assert out["combined"]["matched"] == 0 and "coincidence" not in out
    assert set(out["combined"]) == {"board", "matched", "found", "detections", "unmatched",
                                    "false", "unidentified"}  # fmt: skip


@pytest.mark.parametrize(
    "argv",
    [
        ["--rules=R4", "jfk", "a", "b", "c", "XXX", H.isoformat()],
        ["--rules", "jfk", "a", "b", "c", "XXX", H.isoformat()],
        ["--r4", "jfk", "a", "b", "c", "XXX", H.isoformat()],
        ["--rules=r4", "bogus", "a", "b", "c", "XXX", H.isoformat()],
    ],
)
def test_main_rejects_bad_arguments(monkeypatch, argv):
    monkeypatch.setattr(sys, "argv", ["p5_compare.py", *argv])
    assert p5.main() == 64


def test_main_legacy_keeps_whitespace_board_types(tmp_path, monkeypatch, capsys):
    # Legacy mode treats a " " board type as a type, as before r4 (no normalising).
    dets = [movement("a1", "BAW35LF", 20)]
    flights = [{**board("BA9", 20, type_=" "), "airline": "BAW"}]
    det_path = tmp_path / "det.json"
    det_path.write_text(json.dumps(dets))
    rec = tmp_path / "rec"
    rec.mkdir()
    (rec / "p.json").write_text(json.dumps({"ac": [{"hex": "a1", "t": "A320"}]}))
    monkeypatch.setitem(p5.BOARDS, "fake", lambda _d, _i: flights)
    monkeypatch.setattr(sys, "argv", ["p5_compare.py", "fake", str(det_path), str(rec),
                                      str(tmp_path), "XXX", H.isoformat()])  # fmt: skip
    assert p5.main() == 0
    out = json.loads(capsys.readouterr().out)
    assert out["board_types_available"] is True
    assert (out["combined"]["unmatched"], out["combined"]["unidentified"]) == (1, 0)
