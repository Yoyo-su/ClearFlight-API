from datetime import datetime, timedelta, timezone

import pytest

from app.services import movements as mv
from app.services import runways, signs
from app.services.positions import FeedResult, Target

"""
Signs of delays recorded per poll (CF-012 design r3 §3-§4, r4 taxi-out start):
circling, taxi-out and go-arounds on synthetic tracks.
"""

UTC = timezone.utc
T0 = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
HOME = mv.Place("HOME", 0.0, 0.0)
CTX = mv.AirportContext("HOME", 0.0, 0.0, 100, (HOME,))
NM = 1 / 60  # degrees per nm at the equator


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def ac(
    id="abc123",
    ground=False,
    alt=3000,
    track=None,
    vr=0,
    gs=None,
    x_nm=5.0,
    y_nm=0.0,
    category="A3",
    callsign="TST1",
):
    return Target(
        id=id,
        callsign=callsign,
        latitude=y_nm * NM,
        longitude=x_nm * NM,
        altitude_ft=None if ground else alt,
        on_ground=ground,
        ground_speed_kt=gs,
        track_deg=track,
        vertical_rate_fpm=None if ground else vr,
        category=category,
        kind="aircraft",
        position_at=T0,
        distance_nm=(x_nm**2 + y_nm**2) ** 0.5,
    )


def poll(minutes: float, *targets) -> FeedResult:
    t = at(minutes)
    return FeedResult(
        provider="adsblol",
        access="keyless",
        observed_at=t,
        fetched_at=t,
        targets=list(targets),
        dropped=0,
    )


def run(*polls, ctx=CTX, state=None):
    state = state or mv.empty_state()
    for p in polls:
        state = (
            mv.record_failure(state, "busy")
            if p == "busy"
            else mv.detect(state, p, ctx)
        )
    return state


def turning(
    start: float, step_deg: float, n: int, every_s: float = 30, track0=0.0, **k
):
    """n fixes every `every_s` seconds from minute `start`, turning step_deg each."""
    return [
        poll(start + i * every_s / 60, ac(track=(track0 + i * step_deg) % 360, **k))
        for i in range(n)
    ]


@pytest.fixture
def runway_ew(monkeypatch):
    """One east-west runway at HOME (2 nm long), so 090/270 is aligned."""
    monkeypatch.setattr(
        runways,
        "for_airport",
        lambda code: [((0.0, -1 * NM), (0.0, 1 * NM))] if code == "HOME" else [],
    )


@pytest.mark.describe("Circling")
class TestCircling:
    @pytest.mark.it("counts a full turn above 2,000 ft as one circle")
    def test_circle(self):
        state = run(*turning(0, 30, 13))  # 12 increments of 30° in 6 min
        assert [c["id"] for c in state["signs"]["circles"]] == ["abc123"]

    @pytest.mark.it("never counts alternating turns")
    def test_alternating(self):
        polls = [poll(i / 2, ac(track=0 if i % 2 else 60)) for i in range(30)]
        assert run(*polls)["signs"]["circles"] == []

    @pytest.mark.it("a reversal of more than 90° starts again")
    def test_reversal(self):
        p = turning(0, 30, 11)  # +300°
        p += turning(5.5, -50, 3, track0=270)  # -100° (reversal)
        p += turning(7, 30, 11, track0=170)  # +300° after the reversal
        assert run(*p)["signs"]["circles"] == []

    @pytest.mark.it("a fix at or below 2,000 ft above the field clears the turn")
    def test_low_fix_clears(self):
        p = (
            turning(0, 30, 11)
            + [poll(5.5, ac(alt=2100, track=330))]
            + turning(6, 30, 3, track0=0)
        )
        assert run(*p)["signs"]["circles"] == []

    @pytest.mark.it("a gap over 90 s or a missing track clears the turn")
    @pytest.mark.parametrize("gap", ["time", "track"])
    def test_gap(self, gap):
        p = turning(0, 30, 7)  # +180°
        if gap == "time":
            p += turning(5, 30, 7, track0=180)  # 2 min after the last fix
        else:
            p += [poll(3.5, ac(track=None))] + turning(4, 30, 7, track0=180)
        assert run(*p)["signs"]["circles"] == []

    @pytest.mark.it(
        "counts a circle completed within 10 min after an earlier small turn"
    )
    def test_rolling(self):
        p = turning(0, 5, 7, every_s=30)  # 30° over 3 min
        p += turning(3.5, 20, 19, every_s=30, track0=35)  # 360° over 9 min
        assert len(run(*p)["signs"]["circles"]) == 1

    @pytest.mark.it("never counts a turn spread over more than 10 min")
    def test_slow(self):
        p = turning(0, 13, 29, every_s=30)  # 364° over 14 min
        assert run(*p)["signs"]["circles"] == []

    @pytest.mark.it(
        "a fix without altitude, or a low fix, breaks the turn (its track isn't used)"
    )
    @pytest.mark.parametrize("bad", [{"alt": None}, {"alt": 1500}])
    def test_bad_fix_breaks(self, bad):
        p = turning(0, 30, 7)  # +180°
        p += [poll(3.5, ac(track=270, **bad))]  # 90° on from the last good track
        p += turning(
            4, 30, 10, track0=0
        )  # +270°; +90° more only if the bad fix counted
        assert run(*p)["signs"]["circles"] == []

    @pytest.mark.it(
        "a reversal interrupted by a small turn back still clears the turn before it"
    )
    def test_interrupted_reversal(self):
        p = turning(0, 30, 11)  # +300°, ending on 300
        p += [
            poll(5.5, ac(track=240)),
            poll(6, ac(track=250)),
            poll(6.5, ac(track=190)),
        ]
        p += turning(7, 34, 6, track0=224)  # +170°: net +60° since the reversal
        assert run(*p)["signs"]["circles"] == []

    @pytest.mark.it(
        "records no circles without a field elevation (height above it unknown)"
    )
    def test_no_elevation(self):
        ctx = mv.AirportContext("HOME", 0.0, 0.0, None, (HOME,))
        assert run(*turning(0, 30, 13), ctx=ctx)["signs"]["circles"] == []

    @pytest.mark.it("counts a circle the other way after a reversal")
    def test_reverse_circle(self):
        p = turning(0, 30, 11)  # +300°
        p += turning(5.5, -60, 6, track0=240)  # six turns of -60°: exactly -360°
        assert len(run(*p)["signs"]["circles"]) == 1

    @pytest.mark.it("counts a full turn after a small opposite turn within 10 min")
    def test_opposite_prefix(self):
        p = turning(0, -30, 2)  # -30°
        p += turning(1, 30, 13, track0=330)  # +30° ... +360°
        assert len(run(*p)["signs"]["circles"]) == 1

    @pytest.mark.it("ignores light aircraft")
    def test_light(self):
        assert run(*turning(0, 30, 13, category="A1"))["signs"]["circles"] == []

    @pytest.mark.it("gives a circle nearer another scheduled airport to that airport")
    def test_attribution(self):
        other = mv.Place("NEXT", 0.0, 8 * NM)
        ctx = mv.AirportContext("HOME", 0.0, 0.0, 100, (HOME,), (other,))
        assert run(*turning(0, 30, 13, x_nm=7), ctx=ctx)["signs"]["circles"] == []
        assert len(run(*turning(0, 30, 13, x_nm=3), ctx=ctx)["signs"]["circles"]) == 1

    @pytest.mark.it("a window break clears the turn")
    def test_window_break(self):
        p = turning(0, 30, 7) + ["busy"] + turning(3.5, 30, 7, track0=210)
        assert run(*p)["signs"]["circles"] == []


@pytest.fixture
def runway_north(monkeypatch):
    """One east-west runway 1 nm north of HOME: taxiing at y=0 is away from it."""
    monkeypatch.setattr(
        runways,
        "for_airport",
        lambda code: [((1 * NM, -1 * NM), (1 * NM, 1 * NM))] if code == "HOME" else [],
    )


@pytest.mark.describe("Taxi-out")
class TestTaxiOut:
    @pytest.fixture(autouse=True)
    def runway(self, runway_north):
        pass

    def depart(self, start: float, minutes: float, **k):
        """Appears on the ground at `start` (moving), taxis, then takes off."""
        p = [
            poll(start + i / 2, ac(ground=True, gs=12, x_nm=0.5, **k))
            for i in range(int(minutes * 2) + 1)
        ]
        p.append(
            poll(start + minutes + 0.5, ac(alt=400, vr=1500, track=90, x_nm=0.6, **k))
        )
        return p

    @pytest.mark.it(
        "times a departure from its first ground fix during the watch to take-off"
    )
    def test_appeared(self):
        state = run(poll(0), *self.depart(1, 20))
        assert [e["minutes"] for e in state["signs"]["taxi"]] == [20.0]

    @pytest.mark.it("doesn't time an aircraft already there when the watch began")
    def test_present_at_start(self):
        assert run(*self.depart(0, 20))["signs"]["taxi"] == []

    @pytest.mark.it("doesn't time an aircraft that appears on a runway")
    def test_appears_on_runway(self, runway_ew):
        state = run(
            poll(0),
            *self.depart(
                1,
                3,
            ),
        )
        assert state["signs"]["taxi"] == []

    @pytest.mark.it(
        "times from the end of a parked spell (still 5+ min, away from runways)"
    )
    def test_parked(self):
        p = [
            poll(i / 2, ac(ground=True, gs=0, x_nm=0.5)) for i in range(13)
        ]  # 6 min still
        p += [
            poll(6.5 + i / 2, ac(ground=True, gs=12, x_nm=0.5)) for i in range(17)
        ]  # 8 min taxi
        p.append(poll(15, ac(alt=400, vr=1500, track=90, x_nm=0.6)))
        assert [e["minutes"] for e in run(*p)["signs"]["taxi"]] == [8.5]

    @pytest.mark.it("a queue stop near a runway stays inside the taxi-out")
    def test_queue(self, monkeypatch):
        monkeypatch.setattr(
            runways,
            "centreline_nm",
            lambda code, lat, lon: 0.05 if lon > 0.8 * NM else 1.0,
        )
        p = [poll(0)] + [
            poll(1 + i / 2, ac(ground=True, gs=12, x_nm=0.5)) for i in range(6)
        ]
        p += [
            poll(4 + i / 2, ac(ground=True, gs=0, x_nm=0.9)) for i in range(41)
        ]  # 20 min queue
        p.append(poll(24.5, ac(alt=400, vr=1500, track=90, x_nm=1.0)))
        assert [e["minutes"] for e in run(*p)["signs"]["taxi"]] == [
            23.0
        ]  # to the last ground fix

    @pytest.mark.it("a later 15-min stop away from runways restarts the taxi-out")
    def test_long_stop(self):
        p = [poll(0)] + [
            poll(1 + i / 2, ac(ground=True, gs=12, x_nm=0.5)) for i in range(4)
        ]
        p += [
            poll(3 + i / 2, ac(ground=True, gs=0, x_nm=0.5)) for i in range(33)
        ]  # 16 min still
        p += [poll(19.5 + i / 2, ac(ground=True, gs=12, x_nm=0.5)) for i in range(10)]
        p.append(poll(24.5, ac(alt=400, vr=1500, track=90, x_nm=0.6)))
        assert [e["minutes"] for e in run(*p)["signs"]["taxi"]] == [5.0]

    @pytest.mark.it(
        "a 6-min taxiway stop doesn't restart the taxi-out of an aircraft first seen moving"
    )
    def test_short_stop(self):
        p = [poll(0)] + [
            poll(1 + i / 2, ac(ground=True, gs=12, x_nm=0.5)) for i in range(4)
        ]
        p += [
            poll(3 + i / 2, ac(ground=True, gs=0, x_nm=0.5)) for i in range(13)
        ]  # 6 min still
        p += [poll(9.5 + i / 2, ac(ground=True, gs=12, x_nm=0.5)) for i in range(4)]
        p.append(poll(11.5, ac(alt=400, vr=1500, track=90, x_nm=0.6)))
        assert [e["minutes"] for e in run(*p)["signs"]["taxi"]] == [10.0]

    @pytest.mark.it(
        "never times a taxi-out without runway data (can't tell a queue from a stand)"
    )
    def test_no_runway_data(self, monkeypatch):
        monkeypatch.setattr(runways, "for_airport", lambda code: [])
        assert run(poll(0), *self.depart(1, 20))["signs"]["taxi"] == []

    @pytest.mark.it(
        "an aircraft already taxiing when the watch began needs a 15-min stop to be parked"
    )
    def test_moving_at_start(self):
        p = [poll(i / 2, ac(ground=True, gs=12, x_nm=0.5)) for i in range(4)]
        p += [
            poll(2 + i / 2, ac(ground=True, gs=0, x_nm=0.5)) for i in range(13)
        ]  # 6 min still
        p += [poll(8.5 + i / 2, ac(ground=True, gs=12, x_nm=0.5)) for i in range(4)]
        p.append(poll(10.5, ac(alt=400, vr=1500, track=90, x_nm=0.6)))
        assert run(*p)["signs"]["taxi"] == []

    @pytest.mark.it(
        "after a ground gap, an aircraft seen moving again needs a 15-min stop"
    )
    def test_moving_after_gap(self):
        p = [poll(0)] + [
            poll(1 + i / 2, ac(ground=True, gs=0, x_nm=0.5)) for i in range(2)
        ]
        p += [poll(1.5 + i / 2) for i in range(1, 8)]  # 3.5 min not seen
        p += [poll(5.5 + i / 2, ac(ground=True, gs=12, x_nm=0.5)) for i in range(2)]
        p += [
            poll(6.5 + i / 2, ac(ground=True, gs=0, x_nm=0.5)) for i in range(13)
        ]  # 6 min still
        p += [poll(13 + i / 2, ac(ground=True, gs=12, x_nm=0.5)) for i in range(4)]
        p.append(poll(15, ac(alt=400, vr=1500, track=90, x_nm=0.6)))
        assert run(*p)["signs"]["taxi"] == []

    @pytest.mark.it("a fix without ground speed during the taxi means no timing")
    def test_speed_lost(self):
        p = [poll(0)] + self.depart(1, 20)
        p[10] = poll(5.5, ac(ground=True, gs=None, x_nm=0.5))
        assert run(*p)["signs"]["taxi"] == []

    @pytest.mark.it("a stop that began at a runway isn't parking, even if it ends away")
    def test_stop_at_runway(self):
        p = [poll(0)] + [
            poll(1 + i / 2, ac(ground=True, gs=12, x_nm=0.5)) for i in range(2)
        ]
        p += [
            poll(2 + i / 2, ac(ground=True, gs=2, y_nm=0.9, x_nm=0.5))
            for i in range(29)
        ]  # 14 min
        p += [
            poll(16.5 + i / 2, ac(ground=True, gs=2, y_nm=0.8, x_nm=0.5))
            for i in range(2)
        ]
        p += [
            poll(17.5 + i / 2, ac(ground=True, gs=12, y_nm=0.8, x_nm=0.5))
            for i in range(2)
        ]
        p.append(poll(18.5, ac(alt=400, vr=1500, track=90, x_nm=0.6)))
        taxi = [e["minutes"] for e in run(*p)["signs"]["taxi"]]
        assert taxi == [pytest.approx(17.5, abs=0.6)]  # from its appearance at 1 min

    @pytest.mark.it("keeps taxi minutes unrounded (24 min 58 s is under 25)")
    def test_unrounded(self):
        state = {"signs": signs.empty()}
        state["signs"]["ac"]["abc123"] = {"parked_end": at(0).isoformat()}
        signs.update(state, poll(25, ac()), CTX, False, {"abc123": at(24 + 58 / 60)})
        assert state["signs"]["taxi"][0]["minutes"] == pytest.approx(24 + 58 / 60)

    @pytest.mark.it("a ground gap over 3 min means no timing")
    def test_ground_gap(self):
        p = [poll(0), poll(1, ac(ground=True, gs=12, x_nm=0.5))]
        p += [poll(1 + i / 2) for i in range(1, 8)]  # 3.5 min not seen
        p += [poll(5 + i / 2, ac(ground=True, gs=12, x_nm=0.5)) for i in range(4)]
        p.append(poll(7, ac(alt=400, vr=1500, track=90, x_nm=0.6)))
        assert run(*p)["signs"]["taxi"] == []

    @pytest.mark.it("doesn't time a take-off bridged across a gap (D-019)")
    def test_bridged(self):
        p = [poll(0)] + [
            poll(1 + i / 2, ac(ground=True, gs=12, x_nm=0.5)) for i in range(4)
        ]
        p += [poll(3 + i / 2) for i in range(1, 6)]
        p.append(poll(6, ac(alt=2000, vr=1500, track=90, x_nm=3)))
        state = run(*p)
        assert [m["method"] for m in state["movements"]] == ["inferred"]
        assert state["signs"]["taxi"] == []

    @pytest.mark.it("a window break forgets where the taxi started")
    def test_window_break(self):
        p = [poll(0)] + [
            poll(1 + i / 2, ac(ground=True, gs=12, x_nm=0.5)) for i in range(4)
        ]
        p += ["busy"] + [
            poll(3.5 + i / 2, ac(ground=True, gs=12, x_nm=0.5)) for i in range(4)
        ]
        p.append(poll(5.5, ac(alt=400, vr=1500, track=90, x_nm=0.6)))
        assert run(*p)["signs"]["taxi"] == []


@pytest.mark.describe("Go-arounds")
class TestGoAround:
    def approach(self, *, vr=-700, gap_s=30, track=270, climb_track=270, ground=False):
        """Descends along the runway to 600 ft above the field 1 nm out, then
        climbs away on the same heading (unless told otherwise)."""
        p = [
            poll(0, ac(alt=1300, vr=vr, track=track, x_nm=2.5)),
            poll(gap_s / 60, ac(alt=900, vr=vr, track=track, x_nm=1.8)),
            poll(2 * gap_s / 60, ac(alt=700, vr=vr, track=track, x_nm=1.0)),
        ]
        m = 2 * gap_s / 60
        if ground:
            p.append(poll(m + 0.5, ac(ground=True, gs=60, x_nm=0.2)))
        p += [
            poll(m + 1, ac(alt=1200, vr=1500, track=climb_track, x_nm=-0.5)),
            poll(m + 1.5, ac(alt=1800, vr=1500, track=climb_track, x_nm=-1.5)),
        ]
        return p

    @pytest.mark.it(
        "counts a low, aligned descent followed by a climb on the runway heading"
    )
    def test_go_around(self, runway_ew):
        assert len(run(*self.approach())["signs"]["go_arounds"]) == 1

    @pytest.mark.it("isn't a go-around when it lands in between")
    def test_landed(self, runway_ew):
        assert run(*self.approach(ground=True))["signs"]["go_arounds"] == []

    @pytest.mark.it("isn't a go-around without a steady descent")
    def test_not_descending(self, runway_ew):
        assert run(*self.approach(vr=-100))["signs"]["go_arounds"] == []

    @pytest.mark.it(
        "isn't a go-around across an aircraft fix gap over 90 s (window unbroken)"
    )
    @pytest.mark.parametrize("seen_between, counted", [(True, 1), (False, 0)])
    def test_fix_gap(self, runway_ew, seen_between, counted):
        p = [
            poll(0, ac(alt=1300, vr=-700, track=270, x_nm=2.5)),
            poll(0.5, ac(alt=900, vr=-700, track=270, x_nm=1.8)),
            poll(1, ac(alt=700, vr=-700, track=270, x_nm=1.0)),  # candidate
            # Polls stay 50 s apart; the aircraft is missing from this one
            # unless seen_between, so its own fixes are 100 s apart.
            poll(
                1 + 50 / 60,
                ac(id="other1", alt=5000, x_nm=8),
                *([ac(alt=1000, vr=1500, track=270, x_nm=0.0)] if seen_between else []),
            ),
            poll(1 + 100 / 60, ac(alt=1800, vr=1500, track=270, x_nm=-1.5)),
        ]
        state = run(*p)
        assert state["windows"] == [] and state["window"] is not None
        assert len(state["signs"]["go_arounds"]) == counted

    @pytest.mark.it(
        "isn't a go-around off the runway heading, or climbing away on another"
    )
    @pytest.mark.parametrize(
        "k", [{"track": 0, "climb_track": 0}, {"climb_track": 180}]
    )
    def test_alignment(self, runway_ew, k):
        assert run(*self.approach(**k))["signs"]["go_arounds"] == []

    @pytest.mark.it(
        "judges the climb against the runway heading, not the approach track"
    )
    @pytest.mark.parametrize(
        "track, climb, counted", [(245, 295, True), (295, 320, False)]
    )
    def test_runway_reference(self, runway_ew, track, climb, counted):
        assert (
            len(
                run(*self.approach(track=track, climb_track=climb))["signs"][
                    "go_arounds"
                ]
            )
            == 1
        ) is counted

    @pytest.mark.it("isn't a go-around across a fix without altitude")
    def test_no_altitude(self, runway_ew):
        p = self.approach()
        p.insert(3, poll(1.25, ac(alt=None, vr=0, track=270, x_nm=0.6)))
        assert run(*p)["signs"]["go_arounds"] == []

    @pytest.mark.it("needs a field elevation")
    def test_needs_elevation(self, runway_ew):
        ctx = mv.AirportContext("HOME", 0.0, 0.0, None, (HOME,))
        assert run(*self.approach(), ctx=ctx)["signs"]["go_arounds"] == []

    @pytest.mark.it("needs runway data")
    def test_needs_runways(self, monkeypatch):
        monkeypatch.setattr(runways, "for_airport", lambda code: [])
        assert run(*self.approach())["signs"]["go_arounds"] == []

    @pytest.mark.it("needs the climb within 5 minutes")
    def test_late_climb(self, runway_ew):
        p = self.approach()[:3] + [
            poll(1 + i / 2, ac(alt=700, vr=0, track=270, x_nm=1.0))
            for i in range(1, 11)
        ]
        p.append(poll(6.5, ac(alt=1800, vr=1500, track=270, x_nm=-1.5)))
        assert run(*p)["signs"]["go_arounds"] == []


@pytest.mark.describe("Visibility and retention")
class TestPolls:
    @pytest.mark.it("records up to 5 airborne ids and the ground fixes of each poll")
    def test_poll_record(self):
        targets = [ac(id=f"a{i}") for i in range(7)] + [ac(id="g1", ground=True, gs=0)]
        record = run(poll(0, *targets))["signs"]["polls"][-1]
        assert record == {
            "t": at(0).isoformat(),
            "air": ["a0", "a1", "a2", "a3", "a4"],
            "ground": 1,
        }

    @pytest.mark.it("forgets an aircraft's working state 15 min after it was last seen")
    def test_forget(self):
        state = run(poll(0, ac()), poll(0.5))
        assert "abc123" in state["signs"]["ac"]
        state = run(*[poll(1 + i / 2) for i in range(29)], state=state)  # to 15 min
        assert "abc123" not in state["signs"]["ac"]

    @pytest.mark.it("keeps polls and events for 1 hour")
    def test_trim(self):
        state = run(*turning(0, 30, 13))
        state = run(poll(66), state=state)
        assert state["signs"]["circles"] == [] and len(state["signs"]["polls"]) == 1
