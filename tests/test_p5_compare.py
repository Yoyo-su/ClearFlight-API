"""scripts/p5_compare.py --rules=r4: proposal r4 §5 identity rules, worst-case
false and the coincidence check, on synthetic boards and detections."""

import importlib.util
import json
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


def test_coincidence_with_excluded_rows_in_the_window_is_not_measurable():
    # A scheduled-only row at 13:10 on a kind with actual times: the shifted
    # detection can't be compared with it, so +3h isn't measurable (not a pass).
    d = [det("AAL100", 10)]
    b = day_board() + [board("XX100", 190, time_type="dep_scheduled")]
    c = coinc(d, b, actual_kinds={"departure"})
    assert c["+3h"] == {"detections": 1, "matches": 0, "possible": 0, "measurable": False,
                        "rate": 0.0}  # fmt: skip
    assert c["-3h"]["measurable"] and not p5.coincidence_passes(c)


def test_coincidence_unresolved_row_blocks_every_later_window():
    # Listed but never seen moving: it may have gone at any time from
    # possible_from on, so a window far after its schedule isn't measurable.
    d = [det("AAL100", 10)]
    late = {
        **board("XX900", -200, time_type="dep_scheduled"),
        "possible_from": at(-260),
    }
    c = coinc(d, day_board() + [late], actual_kinds={"departure"})
    assert not c["+3h"]["measurable"] and not c["-3h"]["measurable"]
    early = {**late, "possible_from": at(260)}  # could only move after both windows
    c = coinc(d, day_board() + [early], actual_kinds={"departure"})
    assert c["+3h"]["measurable"] and c["-3h"]["measurable"]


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
