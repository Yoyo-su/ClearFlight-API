# ClearFlight API reference

The backend is a FastAPI app (`app/main.py`). Interactive OpenAPI docs are served at `/docs` when it runs (http://localhost:8000/docs locally). The response models are in `app/api/models.py`. The contract decisions are D-005 to D-009 in [DECISIONS.md](DECISIONS.md).

## GET /health
Liveness check: `{"status": "ok"}` (`GET /` returns the same).

## GET /v1/airports/{code}/conditions
Observed weather conditions at an airport, from the latest METAR report. `code` is an IATA (3 letters) or ICAO (4 characters) code, in any case.

example: `/v1/airports/LHR/conditions`. This illustrative, abridged response is based on a recorded report with 1.3 km visibility in mist and overcast at 200 ft:
```json
{
  "airport": {"code": "EGLL", "icao": "EGLL", "iata": "LHR", "name": "London Heathrow Airport",
              "city": "London", "country": "United Kingdom", "country_code": "GB",
              "timezone": "Europe/London"},
  "observation": {"source": "Aviation Weather Center", "station": "EGLL",
                  "observed_at": "2026-10-30T07:20:00Z", "fetched_at": "2026-10-30T07:55:02Z",
                  "age_minutes": 35, "raw_text": "METAR EGLL 300720Z 07004KT ... BR OVC002 10/10 Q1029",
                  "wind_speed_kt": 4, "visibility_m": 1304, "sky_condition": "clouds",
                  "ceiling_ft": 200, "weather_phenomena": ["BR"], "...": "..."},
  "conditions": {"version": "0.1", "score": 8, "level": "severe",
                 "factors": [{"name": "visibility", "value": 1304, "unit": "m", "score": 8,
                              "detail": "1.3 km"}, "..."],
                 "explanation": "Observed conditions index 8/10 (severe), mainly from visibility of 1.3 km and a cloud ceiling at 200 ft.",
                 "disclaimer": "Experimental index of the weather reported at the airport. It is not a forecast and does not predict delays, cancellations or flight safety."},
  "data_status": "current",
  "unavailable_reason": null,
  "last_observed_at": "2026-10-30T07:20:00Z",
  "current_until": "2026-10-30T08:50:00Z",
  "stale_until": "2026-10-30T10:20:00Z"
}
```
**`data_status`:**
- `current`: observed within `METAR_CURRENT_MAX_MINUTES` (90). Scored if the inputs are adequate.
- `stale`: observed within `METAR_STALE_MAX_MINUTES` (180). The observation is shown, but not scored.
- `unavailable` (`200`, never `404` for a known airport), with `observation: null` and an `unavailable_reason`:
  - `no_metar_station`: the airport has no ICAO code;
  - `no_report`: the station has no current report;
  - `observation_too_old`: older than the stale limit; `last_observed_at` gives its time.

**`current_until` / `stale_until`** (D-008): when the observation stops being current (it loses its score) and when it expires (its values should no longer be shown). The backend computes them from its configured thresholds, so a client keeping a response on screen can age it without knowing the thresholds. They're `null` when there's no observation.

**Conditions index v0.1 (D-007):** an experimental 0–10 severity of the *observed* conditions; higher is more severe. It is not a forecast and does not predict delays, cancellations or flight safety. The index is the highest of four components:

| Score | Wind (kt, higher of speed and gust) | Visibility | Ceiling (lowest BKN/OVC) |
|---|---|---|---|
| 0 | < 10 | ≥ 8 km | none, or > 3000 ft |
| 2 | 10–19 | | |
| 3 | | 4.8–8 km | 1000–3000 ft |
| 4 | 20–29 | | |
| 6 | 30–39 | 1.6–4.8 km | 500–999 ft |
| 8 | 40–49 | 0.8–1.6 km | 200–499 ft |
| 10 | ≥ 50 | < 800 m | < 200 ft |

Visibility arrives from the provider in statute miles rounded to 0.01. Band comparisons allow 10 m for that rounding, so a reported 8000 m (sent as 4.97 SM = 7998 m) scores 0. When the provider's "6+" comes from a metric `9999` or `CAVOK` report, it is reported as 10,000 m, "at least"; any other "6+" stays at 6 statute miles, "at least".

- **Reported weather:**
  - thunderstorm 8 (heavy 10);
  - hail, squall, funnel cloud, volcanic ash, dust or sandstorm 10;
  - freezing rain or drizzle 8;
  - snow, ice pellets or snow pellets 3 / 5 / 8 (light / moderate / heavy);
  - rain, drizzle, showers, snow grains, ice crystals or unknown precipitation 1 / 3 / 5;
  - blowing snow, sand or dust 3;
  - mist, haze, fog and smoke 0 (visibility covers them);
  - weather "in the vicinity" (VC) is capped at 5;
  - an unrecognised code makes the weather factor unknown (see below). It is named in the factor detail and recorded for later scoring.
- **Levels:** low 0–2, moderate 3–5, high 6–7, severe 8–10, or `unknown`.
- **When there's no score:** a score needs a `current` observation with known wind speed, visibility, ceiling and weather. Otherwise the level is `unknown` and the explanation names what's missing or couldn't be interpreted. The one exception: if the known components already reach 10, the score is 10, because the missing one can't change it. Examples are dense fog with the sky obscured, or a gust of 50 kt or more when the sustained speed is missing.
- **Unrecognised weather codes** are logged and counted in Redis, once per observation, with the last example report. List them with `docker compose exec clearflightapi python scripts/unrecognised_weather.py` so the scoring table can be extended.

**Errors** (body `{"detail": "...", "reason": "..."}`):
- `400` `invalid_code`;
- `404` `airport_not_found`;
- `502` `provider_error`;
- `503` `rate_limited`, with `Retry-After` (the server's own METAR request budget is used up);
- `504` `provider_timeout`.

`429` (a per-client rate limit, plan §4) isn't implemented yet; the server-wide METAR budget returns `503`.

**Known limitations (v0.1):**
- The index bands are heuristic and not yet validated with travellers (CF-007).
- A garbled report whose wind, visibility and cloud fields still parse is scored normally; the provider's quality flags aren't used.
- The METAR request budget is per server process.
- A provider timeout can make a lookup take up to about 21 s.

## GET /v1/airports/{code}/forecast
The airport's official forecast (TAF) from the NOAA Aviation Weather Center, as an hourly outlook for the next 12 hours (CF-008; [design](cf-008-design.md), D-011). Codes and errors are as for `/conditions` (400, 404, 502, 503 with `Retry-After`, 504), plus **502 `invalid_forecast`** when the provider's TAF fails validation.

**Response:**
- `airport`;
- `forecast`: `source`, `station`, `issued_at`, `valid_from`, `valid_to`, `raw_text`; null when there's no forecast;
- `hours`: one per hour from the current hour, cut at `valid_to`. Each has:
  - `start` and `end`;
  - `status`: `forecast`, `not_yet_valid` or `unknown`;
  - `prevailing`: `{conditions, changing}`, or null when not yet valid;
  - `possible`: TEMPO/PROB states that could be worse than the prevailing one, each `{label, probability, temporary, conditions}`;
- `data_status`: `available` or `unavailable`;
- `unavailable_reason`: `no_metar_station`, `no_forecast` or `forecast_expired`;
- `disclaimer`.

`conditions` has the same shape as on `/conditions`, with forecast wording and the forecast disclaimer.

**How the outlook is built:**
- The raw TAF decides which elements each change group states: an omitted element is inherited, while one that is stated but unreadable is unknown.
- An hour scores the worst of every state that may apply in it: during a BECMG transition both the old and new states, including overlapping transitions (marked `changing`).
- TAFs are cached for 30 minutes per station, and an empty provider response for 30 minutes as `no_forecast`.

**Known limitations:** temperature, icing, turbulence and wind-shear groups aren't used. A TAF whose raw groups don't line up with AWC's decoded periods shows as unknown.

## GET /v1/airports/{code}/aircraft
Live aircraft positions reported within 25 nm of the airport (CF-009; [design](cf-009-design.md), D-012).
- **Source:** adsb.lol by default (ODbL 1.0, attribution in `source`), with `ADSBLOL_API_KEY` sent as `x-api-key` when set (`source.access` is then `account`, otherwise `keyless`). adsb.lol allows 500 requests a day per IP without a key and 1,000 with an ad-hoc key; a 429 whose `x-ratelimit-remaining` reads 0 is the daily quota, reported as `quota_exhausted` / `daily_budget` with `retry_at`; any other 429 (adsb.lol also has a short-term limit) is a 503 `rate_limited` with `Retry-After` (1–300 s, else 60 s) and no cooldown. The daily one has `retry_at` (from `Retry-After`, else the reset header, else 00:00 UTC). After a quota 429, no instance calls adsb.lol with that key until `retry_at` (a shared cooldown, scoped per key by a one-way fingerprint). **One key per deployment:** every instance sharing Redis must use the same key; rotate by switching all instances together. During a mixed-key rotation, a request can briefly (≤5 s) get the other key's quota error, then recovers (D-015). OpenSky is development/educational use only and runs only with `OPENSKY_EDUCATIONAL_USE=true`.
- **Codes and errors:** as for `/conditions` (400, 404, 502, 503 with `Retry-After`, 504), plus **502 `provider_auth_failed`** when OpenSky authentication fails.
- **Caching:** results are cached and shared for 30 s per airport, and fetched only while someone asks (no background polling).

**Response:**
- `airport`;
- `area`: `latitude`, `longitude`, `radius_nm`;
- `source`: `provider`, `name`, `attribution_url`, `access`, `privacy_filter`;
- `observed_at`, `fetched_at`;
- `aircraft`: `id` (ICAO hex), `callsign`, position, `altitude_ft`, `on_ground`, `ground_speed_kt`, `track_deg`, `vertical_rate_fpm`, `category`, `kind` (`aircraft` or `unclassified`), `position_at`, **`expires_at`** (never show a position after this), `distance_nm`;
- counts: `withheld` (privacy), `excluded` (surface vehicles and towers), `dropped` (invalid or expired);
- `data_status` and `unavailable_reason`, `retry_at`, `disclaimer`.

**States:**
- `available`;
- `no_aircraft`: only with a fresh feed, nothing dropped or withheld, and airborne traffic seen in the area in the last 24 h;
- `coverage_unknown`: `no_coverage_evidence`, `stale_feed`, `unusable_data` or `busy`;
- `quota_exhausted`: `daily_budget` (OpenSky's credit budget, or adsb.lol's daily request quota) or `budget_unavailable`, with `retry_at`;
- `unavailable`: `no_location` or `provider_disabled`.

**Privacy:** aircraft flagged LADD/PIA are withheld; registration, owner and type are never returned. OpenSky can't flag them (`privacy_filter: "unavailable"`).

**Known limitations:**
- Coverage depends on volunteer receivers.
- OpenSky can't classify surface vehicles, so they appear as `unclassified`.
- A full Redis wipe can't be told apart from a new day; the first OpenSky response's header then restores the count.

## GET /v1/airports/{code}/movements
Recent departures and arrivals detected near the airport **while someone had its live map open** (CF-011; [design](cf-011-design.md), D-014). Not an official departures board.
- **Data:** read from the movement store only; no provider call. Movements are detected from each fresh `/aircraft` fetch, so an airport nobody viewed has none.
- **Errors:** 400 invalid code, 404 unknown airport.

**Response:**
- `airport`, `source` (as `/aircraft`, or null when positions are disabled);
- No validation or completeness claim (D-018): `observed` movements are shown as observed and `inferred` ones as estimated, and the list may be incomplete. (Until 2026-12-23 a `validation` field said `experimental`.)
- `movements`, newest first, at most 100, none older than 6 h: `kind` (`departure` or `arrival`), `method` (`observed`: seen on the ground and in the air at consecutive polls; `inferred`: the moment itself wasn't seen, either because the aircraft was seen only low and close, climbing or descending, or because it was seen on the ground and in the air up to 10 minutes apart, across missed or failed polls), `id` (ICAO hex), `callsign`, `time_from` and `time_to` (the movement happened between them), `distance_nm` from the airport;
- `watched`: windows of consecutive usable polls, `from`, `to` and `ended_by` (null for the open window; otherwise `gap`, `provider_error`, `quota_exhausted`, `busy`, `unusable`, `store_error`, `detector_error` or `state_lost`). Movements outside these windows aren't known;
- `coverage_mode`: `surface` (ground fixes seen), `airborne_only` (only inferred movements are possible) or `unknown`, with `coverage_reason` `not_enough_watching`, `no_low_traffic_seen` or `no_recent_data`;
- `data_status`: `available` or `unavailable`, with `unavailable_reason` `not_watched` or `store_unavailable`;
- `disclaimer`.

**Rules (D-014, D-017, D-019):** attributed to the nearest catalogue airport within 4 nm, dropped when a second airport is within 1 nm of that distance; observed transitions need fixes within 90 s in one window; movements inferred from the air alone need a known field elevation and over 200 fpm, with departures first seen under 3,000 ft above the field within 4 nm and arrivals last seen under 1,500 ft within 3.5 nm, never at a window's edge; a departure without a callsign takes the first one that aircraft sends within 5 minutes, unless it is seen on the ground first; an inferred arrival needs 2 absent polls and is withdrawn if the aircraft reappears airborne within 10 minutes, unless it was seen on the ground since; an aircraft remembered as airborne (up to 15 minutes, across failed polls) is never first seen; a ground fix and an airborne fix up to 10 minutes apart, across missed or failed polls, give an inferred movement attributed at the ground fix, spanning the gap, with the earlier fix's callsign if the newer has none and the earlier was airborne; one movement per aircraft and kind per 10 minutes; helicopters are excluded.

## GET /v1/airports/{code}/disruption
The delay light: signs of delays seen now (CF-012, D-020, [design r4](cf-012-design.md)). It reads the movement store and, for US airports, the cached FAA NAS status feed; it never polls positions, so local signs exist only while the airport's live map is open.

**Response:**
- `airport` (as `/conditions`);
- `level`: `green` ("no signs of delays"), `amber` (score 1-2), `red` (score 3+) or `grey`; `score`: the points total, **null when grey**; `grey_reason`: `not_watched` (no open watched window, or under 15 min) or `not_visible` (watched, but no local sign could be measured); `version`: the rules' version (`v0.1`);
- `signs`: `kind` (`circling`, `taxi_out`, `go_arounds`, `low_traffic`, `faa`), `status` (`present`, `absent`, `unknown`, `not_applicable`), `points`, `basis` (what was seen), and `scored` (go-arounds only: `false` in v0.1, so they are shown but add no points);
- `window`: the open watched window's start and `watched_minutes`, or null; `faa`: the FAA item in force (`kind` `ground_stop`, `delay_programme`, `delay` of 15+ min, or a whole-airport `closure` with its `start` and `end`; null otherwise) with `reason`, `detail` and `fetched_at`, shown even when the light is grey; the FAA feed is fetched at most once every 5 minutes; `as_of`; `disclaimer`.

**Rules (heuristic v0.1, design r4 §3):** only the current watched window counts (a failed poll starts a new one), and each sign needs airborne (or ground) aircraft in at least 80% of the polls of its own period. Circling: distinct aircraft (not light aircraft) completing a 360° turn above 2,000 ft, attributed to the nearest scheduled airport, in the last 20 min: 2-3 +1, 4+ +2. Taxi-out: median of at least 3 timed departures in the last 30 min (from appearing on the ground away from runways, or leaving a parking spell, to the last ground fix of an observed take-off): 25+ min +1, 40+ +2. Go-arounds: an aligned descent below 800 ft within 3 nm, then a climb above 1,500 ft on the same heading within 5 min, with no ground fix; 2+ in the last 30 min +1. FAA: the strongest item only, +3 for a stop or closure, +2 otherwise; unknown if the feed is over 15 min old. Very low traffic: under 25% of the published yearly average for the daytime minutes watched (needs 45 of the last 60 and 10 expected): +1, never red alone. The light is grey unless at least one local sign was measured.

**Errors:** 400 invalid code, 404 unknown airport.

## GET /v1/airports/{code}/nearby-conditions
Observed conditions at reporting stations within **50 nm** of the airport (CF-010; [design](cf-010-design.md) §4, D-013). The airport itself is excluded; its own conditions come from `/conditions`.
- **Data:** one AWC METAR bounding-box query per airport, validated (station pattern, coordinates), de-duplicated (the latest observation per station) and filtered by true distance.
- **Errors:** as for `/conditions` (400, 404, 502, 503, 504).

**Response:**
- `airport`, `area`;
- `stations`: `station`, `name`, `latitude`, `longitude`, `distance_nm`, `observed_at`, `current_until`, `stale_until`, `data_status` (`current` or `stale`), `conditions` (the observed index, D-007), sorted by distance;
- `complete`: false when AWC's 400-record cap was reached;
- `dropped`, `fetched_at`;
- `data_status`: `available` or `unavailable`;
- `unavailable_reason`: `no_stations` or `unusable_data`;
- `source`.

Stale stations are unscored, and expired ones are dropped.

**Caching:** 10 minutes per airport; 60 s when every station is already stale (the D-007 stale-CDN rule); 5 minutes when there are no stations.

## GET /v1/map/radar
The latest RainViewer radar frame for the map (CF-010 §5). **Only with `RAINVIEWER_EDUCATIONAL_USE=true`** (personal/educational use only); otherwise `enabled: false`, `unavailable_reason: "provider_disabled"`, and nothing is fetched.

**Response:**
- `enabled`;
- `data_status` and `unavailable_reason`: `provider_disabled`, `invalid_index` or `no_frames`;
- `frame`: `time`, `tile_url` (a `{z}/{x}/{y}` template on `tilecache.rainviewer.com` only), and `current_until` (frame time + 20 min);
- `attribution` and `attribution_url`.

**Index handling:** the index is validated before anything reaches the browser (exact tile host, path pattern, plausible times). It's cached for 5 minutes, with single-flight, a 60 s back-off after a failure, and a cap of 6 fetches per minute per process. Tiles stop at zoom 7, so at airport zoom the radar is coarse.

## GET /v1/airports/search
Searches the local airport catalogue (OurAirports data, no provider call) by IATA or ICAO code, name or city. Matching ignores case and accents.

Parameters: `q` (2–64 characters, required), `limit` (1–25, default 10).

example: `/v1/airports/search?q=heathrow` returns
```json
{
  "query": "heathrow",
  "count": 1,
  "results": [
    {
      "code": "EGLL", "icao": "EGLL", "iata": "LHR",
      "name": "London Heathrow Airport", "city": "London",
      "country": "United Kingdom", "country_code": "GB",
      "type": "large_airport", "timezone": "Europe/London",
      "latitude": 51.470748, "longitude": -0.459909
    }
  ]
}
```
- Results are ordered: exact IATA/ICAO code first; then airports with scheduled airline service before those without; within each group, name or city starting with `q`, then a word starting with `q`, then any other match; then larger airports, then by name.
- `code` is the ICAO code, or the IATA code when the airport has no ICAO code. `icao`, `iata`, `city`, `country` and `timezone` can be `null`.
- `timezone` is an IANA zone ID. A few remote airports have none (`null`); the API never substitutes a fixed offset.
- No match returns `200` with an empty `results` list. A missing, too short or too long `q`, or an invalid `limit`, returns `400`.

The catalogue covers large, medium and small airports with an IATA or ICAO code (about 11,000). It is a committed snapshot in `app/data/airports.csv`; see [Updating the airport catalogue](DEVELOPMENT.md#updating-the-airport-catalogue).

## GET /airport (deprecated)
Legacy prototype route: airport metadata and weather from AviationStack and WeatherStack. Replaced by `/v1/airports/{code}/conditions`; it will be removed in CF-006, before public deployment. It currently fails against the AviationStack trial, which returns each airport twice.

example: `/airport/KJFK` or `/airport/JFK`
