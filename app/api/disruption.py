import redis

from app.api.conditions import resolve_airport, utc_now
from app.services import cache, disruption, faa, movements, positions_service
from app.services.positions_providers import ProviderDisabled

DISCLAIMER = (
    "Based on what volunteer receivers and the FAA show now. "
    "Not an official delay forecast."
)


def disruption_query(code: str) -> dict:
    """The delay light for an airport (CF-012 design r4 §5).

    Reads the movement store and the cached FAA feed (US airports only); never
    polls positions.

    Raises:
        ConditionsError: 400 invalid code, 404 unknown airport.
    """
    airport, airport_data = resolve_airport(code)
    info = {
        "code": airport.code,
        "iata": airport.iata,
        "country_code": airport.country_code,
        "timezone": airport.timezone,
        "elevation_ft": airport.elevation_ft,
    }
    feed = faa.status(utc_now()) if airport.country_code == "US" else None
    state = None
    try:
        provider = positions_service.get_provider()
        state = movements.read(
            cache.redis_client, provider.name, airport.code, utc_now()
        )
    except (ProviderDisabled, redis.RedisError):
        state = None  # nothing watched can be read: local signs are unknown
    # Read the clock after the FAA fetch and the store read, which may take a
    # few seconds: the window must still be open now (§3).
    now = utc_now()
    body = disruption.evaluate(state, now, info, feed)
    faa_item = next(s["item"] for s in body["signs"] if s["kind"] == "faa")
    return {
        "airport": airport_data,
        **body,
        "faa": (
            {**faa_item, "fetched_at": feed["fetched_at"]}
            if faa_item and feed
            else None
        ),
        "disclaimer": DISCLAIMER,
    }
