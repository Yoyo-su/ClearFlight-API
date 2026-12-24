from datetime import datetime, timedelta, timezone

import pytest

from app.services import disruption as dz

"""
The delay light (CF-012 design r4 §1, §3, §7): scoring from synthetic
detector states, so each rule and boundary is checked on its own.
"""

UTC = timezone.utc
NOW = datetime(2026, 12, 24, 18, 0, tzinfo=UTC)  # 12:00 at KDFW (America/Chicago)
DFW = {
    "code": "KDFW",
    "iata": "DFW",
    "country_code": "US",
    "timezone": "America/Chicago",
    "elevation_ft": 100,
}
SIN = {
    "code": "WSSS",
    "iata": "SIN",
    "country_code": "SG",
    "timezone": "Asia/Singapore",
    "elevation_ft": 100,
}
OTHER = {
    "code": "ZZZZ",
    "iata": None,
    "country_code": "GB",
    "timezone": "Europe/London",
    "elevation_ft": 100,
}


def ago(minutes: float) -> datetime:
    return NOW - timedelta(minutes=minutes)


def iso(t: datetime) -> str:
    return t.isoformat()


def state(
    watched=60,
    air=6,
    ground=1,
    blind_last=0,
    surface=True,
    circles=0,
    taxi=(),
    go_arounds=0,
    movements=0,
    now=NOW,
):
    """A state watched for `watched` min with a poll every 30 s; the last
    `blind_last` min of polls see nothing."""
    polls = []
    for i in range(int(watched * 2) + 1):
        t = now - timedelta(seconds=30 * i)
        blind = (now - t) < timedelta(minutes=blind_last)
        polls.append(
            {
                "t": iso(t),
                "air": [] if blind else [f"a{j}" for j in range(min(air, 5))],
                "ground": 0 if blind else ground,
            }
        )
    return {
        "window": {
            "from": iso(now - timedelta(minutes=watched)),
            "to": iso(now),
            "polls": len(polls),
        },
        "windows": [],
        "coverage": [
            {
                "hour": iso(now),
                "polls": 50,
                "observed": 3 if surface else 0,
                "ground_near": 0,
                "low_air_near": 0,
                "airborne": 50,
            }
        ],
        "movements": [
            {
                "kind": "departure",
                "method": "inferred",
                "id": f"m{i}",
                "time_to": iso(now - timedelta(minutes=1 + i % 50)),
            }
            for i in range(movements)
        ],
        "signs": {
            "polls": sorted(polls, key=lambda p: p["t"]),
            "circles": [
                {"id": f"c{i}", "t": iso(now - timedelta(minutes=5))}
                for i in range(circles)
            ],
            "taxi": [
                {"id": f"t{i}", "t": iso(now - timedelta(minutes=5 + i)), "minutes": m}
                for i, m in enumerate(taxi)
            ],
            "go_arounds": [
                {"id": f"g{i}", "t": iso(now - timedelta(minutes=5))}
                for i in range(go_arounds)
            ],
            "ac": {},
        },
    }


def feed(*items, age=1):
    return {"fetched_at": iso(ago(age)), "items": list(items), "updated": None}


GDP = {
    "airport": "DFW",
    "kind": "delay_programme",
    "reason": "wx",
    "detail": "average 34 minutes",
}
STOP = {
    "airport": "DFW",
    "kind": "ground_stop",
    "reason": "wx",
    "detail": "until 9:45 am",
}


def by_kind(result):
    return {s["kind"]: s for s in result["signs"]}


@pytest.fixture(autouse=True)
def no_traffic_rows(monkeypatch):
    """Traffic figures only where a test sets them."""
    monkeypatch.setattr(dz, "typical_traffic", lambda: {})


@pytest.mark.describe("Light")
class TestLight:
    @pytest.mark.it(
        "is grey and scoreless when not watched, with the FAA item still shown"
    )
    def test_not_watched(self):
        r = dz.evaluate(None, NOW, DFW, feed(GDP))
        assert (r["level"], r["score"], r["grey_reason"]) == (
            "grey",
            None,
            "not_watched",
        )
        assert by_kind(r)["faa"]["status"] == "present"

    @pytest.mark.it("is green when something was measured and nothing found")
    def test_green(self):
        r = dz.evaluate(state(), NOW, OTHER, None)
        assert (r["level"], r["score"]) == ("green", 0)
        assert r["window"]["watched_minutes"] == 60

    @pytest.mark.it(
        "is grey, never green, when nothing is measurable however long it was watched"
    )
    def test_not_visible(self):
        r = dz.evaluate(state(watched=240, air=0, ground=0), NOW, OTHER, None)
        assert (r["level"], r["grey_reason"]) == ("grey", "not_visible")

    @pytest.mark.it("is grey after hours of good data followed by a blind half hour")
    def test_blind_after_good(self):
        r = dz.evaluate(state(watched=240, blind_last=30), NOW, OTHER, None)
        assert r["level"] == "grey"

    @pytest.mark.it("is grey when watched under 15 min")
    def test_short(self):
        r = dz.evaluate(state(watched=10), NOW, OTHER, None)
        assert (r["level"], r["grey_reason"]) == ("grey", "not_watched")

    @pytest.mark.it("adds points: 1-2 amber, 3+ red")
    @pytest.mark.parametrize(
        "circles, level, score",
        [(1, "green", 0), (2, "amber", 1), (3, "amber", 1), (4, "amber", 2)],
    )
    def test_levels(self, circles, level, score):
        r = dz.evaluate(state(circles=circles), NOW, OTHER, None)
        assert (r["level"], r["score"]) == (level, score)

    @pytest.mark.it("an FAA ground stop with local data measured is red")
    def test_faa_red(self):
        r = dz.evaluate(state(), NOW, DFW, feed(STOP))
        assert (r["level"], r["score"]) == ("red", 3)


@pytest.mark.describe("Signs")
class TestSigns:
    @pytest.mark.it(
        "circling needs 15 min watched and airborne aircraft in 80% of the last 20 min"
    )
    @pytest.mark.parametrize(
        "k, status",
        [
            ({}, "absent"),
            ({"watched": 14}, "unknown"),
            ({"blind_last": 5}, "unknown"),
            ({"air": 4}, "unknown"),
        ],
    )
    def test_circling_measurable(self, k, status):
        assert (
            by_kind(dz.evaluate(state(**k), NOW, OTHER, None))["circling"]["status"]
            == status
        )

    @pytest.mark.it("taxi-out: median 25+ min is +1, 40+ is +2, with at least 3 timed")
    @pytest.mark.parametrize(
        "taxi, status, points",
        [
            ((10, 12, 14), "absent", 0),
            ((24, 25, 30), "present", 1),
            ((39, 40, 50), "present", 2),
            ((30, 30), "unknown", 0),
        ],
    )
    def test_taxi(self, taxi, status, points):
        s = by_kind(dz.evaluate(state(taxi=taxi), NOW, OTHER, None))["taxi_out"]
        assert (s["status"], s["points"]) == (status, points)

    @pytest.mark.it("taxi-out is unknown without ground visibility")
    @pytest.mark.parametrize("k", [{"surface": False}, {"ground": 0}])
    def test_taxi_ground(self, k):
        s = by_kind(dz.evaluate(state(taxi=(30, 30, 30), **k), NOW, OTHER, None))[
            "taxi_out"
        ]
        assert s["status"] == "unknown"

    @pytest.mark.it("once scored, 2+ go-arounds in the last 30 min score +1 (§8.3)")
    @pytest.mark.parametrize("n, status, points", [(1, "absent", 0), (2, "present", 1)])
    def test_go_arounds(self, monkeypatch, n, status, points):
        monkeypatch.setattr(dz, "GO_AROUNDS_SCORED", True)
        s = by_kind(dz.evaluate(state(go_arounds=n), NOW, OTHER, None))["go_arounds"]
        assert (s["status"], s["points"], s["scored"]) == (status, points, True)

    @pytest.mark.it(
        "go-arounds are shown but neither score nor count as a measurement (v0.1)"
    )
    def test_go_arounds_unscored(self, monkeypatch):
        assert dz.GO_AROUNDS_SCORED is False  # until the owner decides (§3a)
        r = dz.evaluate(state(go_arounds=3), NOW, OTHER, None)
        s = by_kind(r)["go_arounds"]
        assert (s["status"], s["points"], s["scored"], r["level"]) == (
            "present",
            0,
            False,
            "green",
        )
        monkeypatch.setattr(dz, "circling", lambda *a: dz.sign("circling", "unknown"))
        assert dz.evaluate(state(), NOW, OTHER, None)["level"] == "grey"

    @pytest.mark.it(
        "FAA: one item scores, the strongest; non-US is not applicable; stale is unknown"
    )
    def test_faa(self):
        assert (
            by_kind(dz.evaluate(state(), NOW, DFW, feed(GDP, STOP)))["faa"]["points"]
            == 3
        )
        assert (
            by_kind(dz.evaluate(state(), NOW, SIN, feed(STOP)))["faa"]["status"]
            == "not_applicable"
        )
        assert (
            by_kind(dz.evaluate(state(), NOW, DFW, feed(STOP, age=15)))["faa"]["status"]
            == "unknown"
        )


@pytest.mark.describe("Very low traffic")
class TestLowTraffic:
    @pytest.fixture(autouse=True)
    def dfw_row(self, monkeypatch):
        monkeypatch.setattr(
            dz,
            "typical_traffic",
            lambda: {"KDFW": {"movements_per_year": 743203, "year": 2024}},
        )

    def sign(self, **k):
        return by_kind(dz.evaluate(state(**k), k.get("now", NOW), DFW, None))[
            "low_traffic"
        ]

    @pytest.mark.it(
        "is present (+1) under 25% of the typical rate, counting estimated movements"
    )
    def test_present(self):
        s = self.sign(movements=20)  # about 108 expected in 60 min
        assert (s["status"], s["points"], s["counted"]) == ("present", 1, 20)
        assert self.sign(movements=30)["status"] == "absent"

    @pytest.mark.it("alone makes the light amber, never red")
    def test_alone_amber(self):
        r = dz.evaluate(state(movements=0), NOW, DFW, None)
        assert (r["level"], r["score"]) == ("amber", 1)

    @pytest.mark.it(
        "needs 45 daytime minutes in the last 60: unknown at 06:10 local (dawn)"
    )
    def test_dawn(self):
        dawn = datetime(2026, 12, 24, 12, 10, tzinfo=UTC)  # 06:10 CST
        s = by_kind(dz.evaluate(state(now=dawn, movements=0), dawn, DFW, None))[
            "low_traffic"
        ]
        assert s["status"] == "unknown"

    @pytest.mark.it("needs visibility over those same daytime minutes")
    def test_visibility(self):
        assert self.sign(movements=0, blind_last=15)["status"] == "unknown"

    @pytest.mark.it("needs at least 10 expected movements")
    def test_floor(self, monkeypatch):
        monkeypatch.setattr(
            dz,
            "typical_traffic",
            lambda: {"KDFW": {"movements_per_year": 50000, "year": 2024}},
        )
        assert self.sign(movements=0)["status"] == "unknown"

    @pytest.mark.it("is unknown without a published figure")
    def test_no_row(self, monkeypatch):
        monkeypatch.setattr(dz, "typical_traffic", lambda: {})
        assert self.sign(movements=0)["status"] == "unknown"

    @pytest.mark.it(
        "starts the daytime span exactly at 06:00 local, whatever the seconds"
    )
    def test_daytime_seconds(self):
        from zoneinfo import ZoneInfo

        start = datetime(2026, 12, 24, 11, 45, 45, tzinfo=UTC)  # 05:45:45 CST
        end = datetime(2026, 12, 24, 12, 30, tzinfo=UTC)
        spans = dz.daytime_minutes(start, end, ZoneInfo("America/Chicago"))
        assert spans == [(datetime(2026, 12, 24, 12, 0, tzinfo=UTC), end)]

    @pytest.mark.it(
        "is grey once the window hasn't been polled for 90 s, whatever the store says"
    )
    @pytest.mark.parametrize("age_s, grey", [(89, False), (90, True), (300, True)])
    def test_window_closed(self, age_s, grey):
        r = dz.evaluate(state(), NOW + timedelta(seconds=age_s), OTHER, None)
        assert (r["level"] == "grey") is grey
        if grey:
            assert r["grey_reason"] == "not_watched" and r["window"] is None

    @pytest.mark.it("circling is unknown without a field elevation")
    def test_no_elevation(self):
        r = dz.evaluate(state(circles=4), NOW, {**OTHER, "elevation_ft": None}, None)
        assert by_kind(r)["circling"]["status"] == "unknown"

    @pytest.mark.it("splits a period into daytime spans")
    def test_daytime_minutes(self):
        from zoneinfo import ZoneInfo

        spans = dz.daytime_minutes(
            datetime(2026, 12, 24, 11, 30, tzinfo=UTC),
            datetime(2026, 12, 24, 12, 30, tzinfo=UTC),
            ZoneInfo("America/Chicago"),
        )
        assert spans == [
            (
                datetime(2026, 12, 24, 12, 0, tzinfo=UTC),
                datetime(2026, 12, 24, 12, 30, tzinfo=UTC),
            )
        ]
