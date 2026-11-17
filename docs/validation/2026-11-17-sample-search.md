# P5′ sample-airport search (plan v1.2, proposal r4 §5–§6): in progress

**Status:** started 2026-11-17. The coverage screen is waiting for adsb.lol, which had been unreachable since at least 02:30 UTC (API and website both timing out; other hosts fine). Board sources dry-run so far are listed below.

## Method
1. **Screen** (`scripts/p5_screen.py`, triage only): one adsb.lol snapshot (10 nm) per large scheduled catalogue airport (1,152) at 10:00, 13:00 and 17:00 local, one request at a time and at least 3 s apart (3,456 snapshots over 24 h). It records ground fixes within 4 nm, low airborne traffic, the flight-number callsign share and the traffic volume. It doesn't start, or it pauses, while adsb.lol isn't answering.
2. **Probe** the shortlist: 15-minute recordings at busy local hours, which give the class measures (proposal §3).
3. **Board dry runs** for candidates with at least 80% flight-number callsigns: access, identity, time type and coverage (rows per hour, not first and last rows).

## Board sources (dry runs)
| Source | Airports | Access | Identity | Actual times | Notes |
|---|---|---|---|---|---|
| **Avinor flight data** (`asrv.avinor.no/XmlFeed/v1.0`) | Avinor's 43 Norwegian airports (OSL, BGO, TRD, SVG, …) | keyless, free | IATA flight ID, airline, codeshares on request | status `D` / `A` with a UTC time to the second | type not stated, so gate tolerances; no aircraft type; attribution required: "Flight data from Avinor", linked to avinor.no; asks for polling no more often than every 3 min (we capture once after the hour) |
| **Hong Kong Airport** flight info (`hongkongairport.com/flightinfo-rest/rest/flights/past`) | VHHH | keyless | flight number with the airline **ICAO** code, codeshares, operating flight first | "Dep HH:MM", "At gate HH:MM", "Landed HH:MM" | full day (20–38 departures per scheduled hour); a `cargo=true` variant covers cargo flights, which passenger boards miss; departure time type not stated |
| **JFK flight tracker** (public page, time-window filter) | KJFK | page capture | IATA flight numbers, codeshare rows | "Departed" / "Arrived" gate times | complete lists confirmed (2026-11-15); recordings run to the hour's end plus 45 min |
| Heathrow board feed | EGLL | page capture | ICAO flight IDs, aircraft type | runway times | EGLL can't be a sample (41% flight-number callsigns) |
| Kansai | RJBB | **blocked** to automation | n/a | n/a | not usable; ODPT has no Kansai dataset |

Keyed official APIs worth a one-time registration by the owner, if the keyless sources don't fill the classes: Schiphol Public Flight API, Swedavia, Finavia. They haven't been dry-run; their details will be checked on their own pages first.

## Screen and probe results
(pending adsb.lol)
