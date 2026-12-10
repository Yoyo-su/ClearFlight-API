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


def test_rule2_counts_only_flights_rule1_left():
    # Rule 1 takes BA1 first, so BA2 is the only A320 left: a unique match.
    d = [det("BAW35LF", 10, type_="A320"), det("BAW1", 11, type_="A320")]
    b = [board("BA1", 11, type_="A320"), board("BA2", 12, type_="A320")]
    assert p5.match_r4(d, b) == ({1: (0, 0), 0: (1, 1)}, set())


def test_coincidence_counts_shifted_matches():
    d = [det("AAL100", 10), det("DAL200", 20)]
    b = [board("AA100", 10), board("XX100", 10 + 180)]  # XX100 three hours later
    c = p5.coincidence(d, b, [0, 1])
    assert c["+3h"] == {"board_in_window": 1, "matches": 1, "rate": 0.5}
    assert c["-3h"]["rate"] is None  # no board flight there: not measurable
    assert c["max_rate"] == 0.5


def test_coincidence_without_board_either_side_is_not_measurable():
    c = p5.coincidence([det("AAL100", 10)], [board("AA100", 10)], [0])
    assert c["max_rate"] is None


def run_main(tmp_path, monkeypatch, capsys, dets, flights, polls=()):
    det_path = tmp_path / "det.json"
    det_path.write_text(json.dumps(dets))
    rec = tmp_path / "rec"
    rec.mkdir()
    (rec / "p.json").write_text(json.dumps({"ac": list(polls)}))
    monkeypatch.setitem(p5.BOARDS, "fake", lambda _dir, _iata: flights)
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
    flights = [board("AA100", 10), board("DL200", 20), board("ZZ300", 45, type_="C172"),
               board("WN1", 10 - 180), board("WN2", 10 + 180)]  # fmt: skip
    out = run_main(tmp_path, monkeypatch, capsys, dets, flights,
                   polls=[{"hex": "a4", "t": "C172"}])  # fmt: skip
    c = out["combined"]
    assert (c["board"], c["matched"]) == (3, 3)
    assert (c["detections"], c["unmatched"], c["unidentified"]) == (4, 1, 1)
    assert c["false"] == 0.25 and c["worst_case_false"] == 0.4
    assert out["matched_by"] == {"flight_number": 2, "aircraft_type": 1}
    assert out["coincidence"]["max_rate"] == 0.0
    assert out["hour_checks"] == {"found >= 90%": True, "false <= 5%": False,
                                  "worst_case_false <= 10%": False, "coincidence <= 1%": True}  # fmt: skip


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
