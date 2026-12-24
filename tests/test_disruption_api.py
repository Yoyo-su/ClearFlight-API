import json
from datetime import timedelta
from unittest import mock

import fakeredis
import pytest
import redis
from fastapi.testclient import TestClient

from app.main import app
from app.services import cache, faa, positions_service
from app.services import movements as mv
from app.services.positions_providers import ProviderDisabled
from tests.test_disruption import NOW, STOP, feed, state

"""The /disruption endpoint (CF-012 design r4 §5, §7)."""

JFK_STOP = {**STOP, "airport": "JFK"}


@pytest.fixture
def store():
    return fakeredis.FakeStrictRedis(decode_responses=True)


@pytest.fixture
def faa_feed():
    with mock.patch.object(faa, "status", return_value=feed(JFK_STOP)) as status:
        yield status


def save(store, code, st):
    key, _ = mv.keys(positions_service.get_provider().name, code)
    store.set(key, json.dumps(st))


def get(code, store):
    with mock.patch.object(cache, "redis_client", store), mock.patch(
        "app.api.disruption.utc_now", return_value=NOW
    ):
        return TestClient(app).get(f"/v1/airports/{code}/disruption")


@pytest.mark.describe("Disruption endpoint")
class TestEndpoint:
    @pytest.mark.it(
        "is grey and scoreless at an unwatched airport, with the FAA item shown"
    )
    def test_unwatched_us(self, store, faa_feed):
        body = get("KJFK", store).json()
        assert (body["level"], body["score"], body["grey_reason"]) == (
            "grey",
            None,
            "not_watched",
        )
        assert body["faa"]["kind"] == "ground_stop" and body["faa"]["fetched_at"]
        assert body["airport"]["icao"] == "KJFK" and body["version"] == "v0.1"

    @pytest.mark.it("scores a watched airport and returns its window")
    def test_watched(self, store, faa_feed):
        save(store, "KJFK", state(circles=2, movements=30))  # traffic normal
        body = get("KJFK", store).json()
        assert (body["level"], body["score"]) == ("red", 4)  # circling +1, FAA stop +3
        assert body["window"] == {
            "from": state()["window"]["from"].replace("+00:00", "Z"),
            "watched_minutes": 60,
        }

    @pytest.mark.it(
        "reads the clock after the FAA fetch and the store read, so neither extends the window"
    )
    def test_clock_after_fetch(self, store, faa_feed):
        save(store, "KJFK", state(movements=30, now=NOW - timedelta(seconds=88)))
        with mock.patch.object(cache, "redis_client", store), mock.patch(
            "app.api.disruption.utc_now",
            side_effect=[NOW, NOW, NOW + timedelta(seconds=5)],  # FAA, store, light
        ):
            body = TestClient(app).get("/v1/airports/KJFK/disruption").json()
        assert body["level"] == "grey" and body["grey_reason"] == "not_watched"

    @pytest.mark.it("doesn't fetch the FAA feed outside the US")
    def test_non_us(self, store, faa_feed):
        body = get("EGLL", store).json()
        assert body["faa"] is None and not faa_feed.called
        assert {s["kind"]: s["status"] for s in body["signs"]}[
            "faa"
        ] == "not_applicable"

    @pytest.mark.it("is grey when positions are disabled or the store fails")
    @pytest.mark.parametrize(
        "failure", [ProviderDisabled("off"), redis.ConnectionError()]
    )
    def test_unavailable(self, store, faa_feed, failure):
        save(store, "KJFK", state())
        with mock.patch.object(positions_service, "get_provider", side_effect=failure):
            body = get("KJFK", store).json()
        assert body["level"] == "grey"

    @pytest.mark.it("rejects a bad code and an unknown airport")
    def test_errors(self, store, faa_feed):
        assert get("XX", store).status_code == 400
        assert get("ZZZZ", store).status_code == 404

    @pytest.mark.it("says 'signs of delays', never predicts")
    def test_wording(self, store, faa_feed):
        body = get("KJFK", store).json()
        assert "Not an official delay forecast" in body["disclaimer"]
        assert "predict" not in json.dumps(body).lower()
