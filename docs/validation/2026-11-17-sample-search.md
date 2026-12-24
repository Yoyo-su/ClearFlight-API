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
**Screen (2026-11-17/18), stopped at adsb.lol's keyless quota** (500 requests a day per IP, which wasn't known when the screen was planned; SHRIKE lesson): 1,098 good snapshots, one each for 906 of 1,152 airports. Single 10 nm snapshots proved noisy and are used for triage only.

**Probes** (`scripts/p5_probe.py`, 15 min, 30 polls, 25 nm, as the app polls; measures from `scripts/p5_classify.py`):

| Airport | When (UTC) | Movements | Observed | Multi-poll inferred | Ground fixes/poll | Flight-number callsigns | Board source |
|---|---|---|---|---|---|---|---|
| VHHH | 2026-12-02 09:0x | 16 | 0.81 | 0.12 | 13.5 | 0.94 | HKIA (keyless) |
| ENGM | 2026-12-02 09:0x | 6 | 1.00 | 0.00 | 2.2 | 0.50 | Avinor |
| ENBR | 2026-12-02 09:0x | 4 | 1.00 | 0.00 | 1.2 | 0.50 | Avinor |
| ENVA | 2026-12-02 09:0x | 2 | 1.00 | 0.00 | 0.7 | 0.00 | Avinor |
| RJBB (from the P5 hour) | 2026-11-16 00:00 | 68 | 0.91 | 0.09 | 7.1 | 0.98 | none automated |
| KJFK | 2026-12-02 22:00 | 13 | 0.69 | 0.08 | 27.4 | 0.77 | JFK tracker (page capture) |
| KJFK (from the P5 hour) | 2026-11-15 22:00 | 69 | 0.99 | n/a | 24.4 | 0.92 | JFK tracker |

- **VHHH:** a class D candidate (runway dropouts), with identity coverage well over 80% and a keyless official board.
- **KJFK:** a single 15-min probe (13 movements) differs a lot from the recorded hour (observed 0.69 vs 0.99, callsigns 0.77 vs 0.92). **Single short probes are too noisy to classify an airport.** Classification needs several probes per airport on different days, with intervals reported, before the §5 thresholds are set.
- **Norwegian airports:** too few movements in 15 min mid-morning to judge. Re-probe at a busy bank before deciding; the callsign mix may fall below 80%.

**adsb.lol short-term limit:** a probe at about 14 requests a minute got a 429 after 10 requests while 489 of the 500 daily requests remained. At about 8 a minute, none. Its headers weren't captured that time; the probe now logs them.

## Pooled probes, 2026-12-02 to 12-05 (timezone-scheduled, owner "prioritise based on timezone")
The probes ran in each airport's own busiest UTC hours, taken from its board, and from 2026-12-04 with the ad-hoc key (27 batches, no 429s). Counts are pooled across runs (`scripts/p5_pool.py`): total observed ÷ total movements. The range covers runs with at least 5 movements.

| Airport | Runs | Movements | Observed | Range | Multi-poll inferred | Flight-number callsigns | Ground fixes/poll | Reading |
|---|---|---|---|---|---|---|---|---|
| KJFK | 10 | 158 | 94% | 62–100% | 4% | 90% | 34.4 | **sample candidate, class S** |
| VHHH | 7 | 46 | 54% | 12–83% | 24% | 98% | 10.2 | **sample candidate, class D** |
| ENGM | 11 | 54 | 67% | 38–100% | 20% | 56% | 1.8 | not a sample: callsigns < 80%; thin coverage (about 5 detected per 15 min against about 50 an hour on the board) |
| ENBR | 11 | 30 | 100% | n/a | 0% | 60% | 1.2 | not a sample: callsigns < 80% |
| ENVA | 11 | 21 | 100% | n/a | 0% | 14% | 0.8 | not a sample |
| ENTC, ENZV, ENBO | 5–7 | 2–6 | n/a | n/a | n/a | n/a | ≤ 1.0 | too little traffic seen |

**Findings:**
- Single 15-minute runs vary widely (JFK observed 62–100%; Hong Kong 12–83%), so pooling several runs per airport is necessary.
- Avinor's feed works, but Norwegian airports can't be samples: their callsign mix is below 80%, and adsb.lol sees little of their traffic.
- **Samples so far:** class S, KJFK (1 of 4); class D, VHHH (1 of 4); class A, none. More automatable boards at airports with ≥ 80% flight-number callsigns are needed.

## Board hunt, 2026-12-06 (owner: "go ahead with the board hunt")
One headless page load per public board (as a visitor; no circumvention), recording the JSON feeds the page uses:

| Airport | Feed | Rows | Identity | Actual times | Verdict |
|---|---|---|---|---|---|
| KSFO | `flysfo.com/flysfo/api/flight-status(-update)` | 2,182 (12:00 to 01:00 local) | the **ADS-B callsign itself** (`callsign`), airline ICAO | typed: `actual_aod_time` (wheels; arrival sample 11:49 against 11:58 on-block) and `actual_in_off_block_time`; filled for past flights (about 750) | **strong** source; capture timing matters (partial-day window) |
| KDFW | `api.dfwairport.mobi/flights?scheduledDate=` | 962 | operating airline ICAO, **aircraft registration** (956 of 962) | `actualTimestamp` (374 past flights); type to confirm | **strong**; registration identity needs no curated data |
| WSSS | Changi GraphQL (page-driven, 20 rows a page) | paged | airline, flight number, **aircraft type** | `actual_timestamp` | usable with page-driven capture, like JFK |
| KORD | flight-warehouse autosuggest | 1,277 | airline + number | all actual fields empty in this endpoint | the real status feed is elsewhere; set aside |
| KLAX, KDEN | none | n/a | n/a | n/a | bot-protection challenge: **not used** |
| RKSI, RCTP, RJTT, VTBS, KATL | none on the pages loaded | n/a | n/a | n/a | wrong or interactive pages |

**Official open-data APIs (need a free registered key, so the owner would register):**
- Incheon on Korea's [data.go.kr](https://www.data.go.kr/en/data/15114085/openapi.do) (passenger flight APIs; whether actual times are present is unconfirmed);
- Taoyuan via Taiwan's TDX ([listing](https://data.gov.tw/en/datasets/161169)).

Both were probed first, with no key needed, to see whether the airports would qualify (callsign mix ≥ 80%, coverage) before asking the owner to register. **Owner, 2026-12-10: registering for these keys is difficult**, so RKSI and RCTP have no usable board for now.

## Hunt probes, 2026-12-06/07
Plan `2026-12-06-probe-plan-hunt.json`, run with the key on the timezone schedule: 8 runs per airport (4 slots on each of 2 days), 15 min and 30 polls each. Pooled with `scripts/p5_pool.py` over the hunt runs only (earlier VHHH runs are in the table above, not re-pooled here).

| Airport | Runs | Movements | Observed | Range (runs ≥ 5 movements) | Multi-poll inferred | Flight-number callsigns | Ground fixes/poll | Failed polls | Board | Reading |
|---|---|---|---|---|---|---|---|---|---|---|
| KDFW | 8 | 190 | 88% | 76–94% | 8% | 98% | 26.9 | 12 of 240 (5%) | DFW feed, keyless | **sample candidate, class S** |
| KSFO | 8 | 92 | 100% | 100–100% | 0% | 92% | 18.1 | 15 of 240 (6%) | SFO feed, keyless | **sample candidate, class S** |
| WSSS | 8 | 82 | 0% | 0–0% | 38% | 100% | 0.0 | 5 of 240 (2%) | Changi, page-driven | **sample candidate, class A** (no ground fixes) |
| VHHH | 8 | 61 | 54% | 43–62% | 15% | 98% | 8.4 | 10 of 240 (4%) | HKIA, keyless | class D, as before; same 54% as the earlier pool |
| RKSI | 8 | 57 | 28% | 12–38% | 54% | 100% | 3.2 | 12 of 240 (5%) | key needed | class D-like; **no board** |
| RCTP | 8 | 54 | 52% | 14–86% | 15% | 100% | 2.1 | 7 of 240 (3%) | key needed | class D-like, wide spread; **no board** |

Failed polls are `fetch-failed` lines in each run's `failures.log` (timeouts and protocol errors, not 429s). Six runs went over the 10% modifier (more than 3 of 30). Three of them were in the same slot, 2026-12-07 00:15 UTC (KSFO 9, VHHH 8, RKSI 8 failures), which points to a provider or network outage, not to the airports.

**Findings:**
- **Class S:** KJFK, KSFO and KDFW are candidates, so the class has 3 of 4. All three have keyless or page-captured boards.
- **Class A:** WSSS is the first candidate (1 of 4). No ground fixes in any run, 100% flight-number callsigns, and a page-driven board.
- **Class D:** VHHH is still the only candidate with a board (1 of 4). RKSI and RCTP behave like class D but have no board the owner can get.
- These are probe figures. A sample still needs at least 3 busy hours, on at least 2 different local days (owner, 2026-12-10), checked against its board (proposal r4 §5). None of the new candidates has been checked against its board yet.

## Board validation schedule, 2026-12-10 to 12-14
A detached scheduler records each sample hour (from 30 min before to 45 min after) and captures the boards around it. Each airport's time type and tolerances are fixed from a 30-minute dry run before any validation hour is compared. The adsb.lol budget is 900 requests per UTC day.

- **Host outages:** the host suspended from 12-10 16:15 to 12-11 03:38 UTC, and the WSL VM shut down from 12-11 17:29 to 12-12 00:26 UTC. Timed jobs are lost while the host is down. The second outage cost the SFO and DFW dry runs and their first-day hours.
- **Rescheduled (owner, 2026-12-12: finish on 12-14 instead of 12-12):**

| Airport | Dry run (UTC) | Validation hours (UTC) | Local days |
|---|---|---|---|
| WSSS | done 12-10 12:00 | 12-12 01 (recorded), 12-13 01–02 | 12-12, 12-13 |
| KDFW | 12-12 18:00 | 12-12 21, 12-14 01–02 | 12-12, 12-13 (19–20 CST, the busiest hours) |
| KSFO | 12-12 20:00 | 12-13 00, 12-13 23 to 12-14 00 | 12-12, 12-13 |

The planned load is about 720, 780 and 600 requests on 12-12, 12-13 and 12-14. The last recording ends 12-14 03:45 UTC, and the last board capture is at 12-14 10:15 UTC. DFW captures stop at 23:50 local, because that board lists only the current local day.

- **Lost again (12-12 to 12-17):** the host suspended 12-12 08:15–09:15, 14:50–20:01 and 20:40 to 12-17 02:30 UTC. Only WSSS 12-12 01Z was recorded, and its board capture was lost. The SFO dry run has one board capture. KDFW 12-12 21Z froze after 10 minutes and resumed on 12-17, polling into the 12-12 folder. Those polls were moved to `stale-20261217-not-this-hour/`. Recordings now stop when the host suspends (`p5_probe.py` exit 4).
- **Rescheduled (owner, 2026-12-17: keep the host awake; finish about 12-20):**

| Airport | Dry run (UTC) | Validation hours (UTC) | Local days |
|---|---|---|---|
| WSSS | done 12-10 12:00 | 12-18 01–02, 12-20 01 | 12-18, 12-20 |
| KDFW | 12-17 20:00 | 12-19 01–02, 12-20 01 | 12-18, 12-19 (19–20 CST) |
| KSFO | 12-17 23:00 | 12-18 23 to 12-19 00, 12-19 23 | 12-18, 12-19 |

The planned load is about 120, 570, 780 and 630 requests on 12-17 to 12-20. The last recording ends 12-20 03:45 UTC, and the last board capture is at 12-20 09:15 UTC.

### Changes since 2026-12-17
- **Lost:** a Windows update restart (12-17 19:42 to 23:39 UTC) and WSL running out of memory during uncapped vitest runs (12-18 14:43, 12-19 16:10) cost the KSFO and KDFW dry runs, the first KSFO hours and many board captures. `host-run` now caps vitest at 4 workers.
- **WSSS is complete and not validated:** [result](2026-12-20-wsss-p5.md).
- **KDFW 01–02 UTC can't be measured:** the +3 h check needs the board until about 06:00 UTC, but it lists only the local day. The 12-19 and 12-20 recordings don't count.
- **Chance-match rule:** flights that never show an actual time are now bounded instead of failing the hour (D-016).

| Airport | Dry run (UTC) | Validation hours (UTC) | Local days |
|---|---|---|---|
| KDFW | 12-20 20:00 | 12-21 22–23, 12-22 23 | 12-21, 12-22 |
| KSFO | 12-20 21:00 | 12-20 23 to 12-21 00, 12-21 23 | 12-20, 12-21 |

---
Aircraft position data from [adsb.lol](https://adsb.lol), © adsb.lol contributors, licensed under the [Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Figures, callsigns and times in this note are derived from it and are shared under the same licence.
