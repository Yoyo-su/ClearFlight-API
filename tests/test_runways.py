import csv
from pathlib import Path

import pytest

from app.services import airport_import, runways


@pytest.mark.describe("Runway snapshot and geometry")
class TestRunways:
    @pytest.mark.it("KSFO has its four runways (28L/R about 298°, 1/19 about 190°)")
    def test_ksfo(self):
        assert len(runways.for_airport("KSFO")) == 4
        assert runways.aligned("KSFO", 298) and runways.aligned("KSFO", 118)
        assert not runways.aligned("KSFO", 250)  # 1/19 is about 190°
        assert not runways.aligned("KSFO", None)

    @pytest.mark.it("measures distance to the nearest centreline as a segment")
    def test_distance(self):
        # On the 28L/10R centreline midpoint: 0; 0.5 nm north of a runway end: ~0.5.
        mid = (37.619009, -122.375745)
        assert runways.centreline_nm("KSFO", *mid) == pytest.approx(0, abs=0.01)
        wsss = runways.for_airport("WSSS")[0][0]
        d = runways.centreline_nm("WSSS", wsss[0] - 0.5 / 60, wsss[1])
        assert d == pytest.approx(0.5, abs=0.05)
        assert runways.centreline_nm("ZZZZ", 0, 0) is None

    @pytest.mark.it("angle_diff wraps round north")
    @pytest.mark.parametrize(
        "a, b, d", [(350, 10, 20), (10, 350, 20), (0, 180, 180), (90, 90, 0)]
    )
    def test_angle(self, a, b, d):
        assert runways.angle_diff(a, b) == d


@pytest.mark.describe("Runway import")
class TestImport:
    AIRPORTS = [
        {"id": "1", "icao_code": "KAAA", "iata_code": "AAA"},
        {"id": "2", "icao_code": "", "iata_code": "BBB"},
        {"id": "3", "icao_code": "KCCC", "iata_code": ""},
    ]

    def runway(self, ref, closed="0", le_lat="1.0", **k):
        row = {
            "airport_ref": ref,
            "closed": closed,
            "le_ident": "09",
            "he_ident": "27",
            "le_latitude_deg": le_lat,
            "le_longitude_deg": "2.0",
            "he_latitude_deg": "1.0",
            "he_longitude_deg": "2.1",
        }
        return row | k

    @pytest.mark.it(
        "keeps open, located runways of catalogue airports, by ICAO else IATA"
    )
    def test_build(self):
        rows = airport_import.build_runway_rows(
            [
                self.runway("1"),
                self.runway("2"),
                self.runway("3"),
                self.runway("1", closed="1"),
                self.runway("1", le_lat=""),
            ],
            self.AIRPORTS,
            {"KAAA", "BBB"},
        )
        assert [r["code"] for r in rows] == ["BBB", "KAAA"]

    @pytest.mark.it("rejects a snapshot covering too few airports")
    def test_validate(self):
        with pytest.raises(airport_import.SnapshotValidationError):
            airport_import.validate_runways([{"code": "KAAA"}])

    @pytest.mark.it("the committed snapshot covers the validation-set airports")
    def test_snapshot(self):
        with open(runways.RUNWAYS_PATH, newline="") as f:
            codes = {r["code"] for r in csv.DictReader(f)}
        assert {"KSFO", "KDFW", "KJFK", "WSSS", "EGLL", "RJBB", "RKSI"} <= codes
        assert Path(runways.RUNWAYS_PATH).with_suffix(".meta.json").exists()
