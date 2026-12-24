# CF-012 delay light — design spec (draft for owner approval)

**Status:** r2, draft for the owner, 2026-12-24. Not built. r2 follows the Codex design critique of r1 (§10).
**Sources:** D-020 and plan v1.4 (§0c, §3, §5 CF-012, §7, P6, P7); D-018 (no completeness claim); D-019 (gap bridging); CF-011 design (detector, windows, coverage); measurements on the kept recordings (§2).

## 1. What the user gets
On the airport page, next to the live map, one **delay light** with a score:

| Light | Score | Text |
|---|---|---|
| 🟢 green | 0 | "No signs of delays" |
| 🟠 amber | 1–2 | "Some signs of delays" |
| 🔴 red | 3 or more | "Significant signs of delays" |
| ⚪ grey | none | "Not watched long enough" / "Can't see enough here" / "No data for this airport" |

- **Basis (always shown, also on hover):** the signs behind the light, each with its points and what was seen, for example "4 aircraft circling nearby (+2) · taxi-out about 27 min over 5 departures (+1) · watched the last 52 min without a break". Signs that couldn't be judged are listed as "not measurable here now".
- **Wording:** "signs of delays", seen now. Never "delay prediction", "will be delayed" or safety wording (plan §7).
- **Disclaimer:** "Based on what volunteer receivers and the FAA show now. Not an official delay forecast."
- **Version:** heuristic v0.1; the API returns it.

## 2. Evidence (kept recordings, 30 s polls, 2026-12-12 to 12-22)
These are hours with **no known disruption; that wasn't checked** (no FAA or board check was made for them). All counts are **candidates** from first-cut rules, not verified events.

| Recording | Hours | Taxi-out candidates | Median / 90th pct / max (min) | 360° turns above 2,000 ft | Naive go-around candidates |
|---|---|---|---|---|---|
| KDFW ×4 | 10.8 | 460 | 6.0–9.2 / 11.5–18 / 65.5 | 1–6 per recording | 2–13 |
| KSFO ×2 | 5.4 | 142 | 10.0–16.0 / 16–21.5 / 36 | 2 each | 6–11 |
| WSSS ×3 | 7.6 | 0 (no ground fixes) | — | 1–2 each | 0–1 |

- **Taxi-out (first cut):** from the last time the aircraft was still for 5+ min to take-off. This cut can't tell a stand from a runway queue (§3, taxi-out fixes that).
- **360° turns:** few in these hours; some were N-registered (US registration, not necessarily general aviation). Attribution to an airport wasn't checked.
- **Go-around candidates:** the naive rule (low and descending near the field, then climbing within 5 min, no ground fix) found 2–13 per recording at KDFW and KSFO. That looks high next to commonly cited rates of a few per 1,000 arrivals, but no candidate was checked; hypotheses are departures with a brief negative vertical rate and landings hidden by missing ground fixes.
- **FAA NAS status** (`nasstatus.faa.gov/api/airport-status-information`, XML, fetched 2026-12-24) lists closures, ground stops, ground delay programmes and arrival/departure delays by FAA code (e.g. `SNA`, `LAX`). Some "closures" are partial NOTAMs (e.g. closed to transient GA).
- **Not yet seen:** a recording of a disrupted hour. Starting points come from these hours plus margins and are revisited after one is recorded (§8).

## 3. Signs and points (heuristic v0.1)
Each sign is **present** (with points), **absent** (0), **unknown** (can't be judged here now) or **not_applicable** (FAA outside the US).

**Watching** means the **current open window** (CF-011: consecutive usable polls, no failed poll or gap). Minutes from earlier windows never count. The window must still be open when the light is read (last usable poll under 90 s ago); otherwise every local sign is unknown.

**Visibility** (a usable but empty answer is not evidence of calm):
- **air-visible:** the current window has seen airborne aircraft in at least 80% of its polls, and at least 5 distinct airborne aircraft;
- **ground-visible:** the coverage mode is `surface` (CF-011) and ground fixes were seen in the current window.

| Sign | Measurable when | Present when | Points |
|---|---|---|---|
| **Circling** | watched 15+ min, air-visible | distinct aircraft (category A3 or heavier, or no category) completing a circle (below) attributed to this airport in the last 20 min | 2–3 aircraft: +1; 4+: +2 |
| **Taxi-out** | ground-visible, at least 3 measured take-offs in the last 30 min | median taxi-out (below) | 25+ min: +1; 40+: +2 |
| **Go-arounds** | watched 25+ min, air-visible, and §3a accepted | go-arounds (§3a) in the last 30 min | 2+: +1 |
| **FAA** (US) | feed fetched under 15 min ago | the strongest item in force for this airport: ground stop or full closure +3; ground delay programme, or arrival/departure delay of 15+ min, +2 (one FAA item scores, never a sum) | +2 or +3 |
| **Very low traffic** | daytime (06:00–23:00 local), watched 45+ min, air-visible, a typical-traffic row, and at least 10 expected movements | seen movements (observed + estimated, withdrawn excluded) under 25% of expected (§3b) | +1, and on its own caps at amber |

**Light:**
- **Grey** unless at least one local sign is **absent or present** (measurable). Unknown everywhere means grey, however long it was watched. So green always means something was measured and found calm.
- Otherwise score 0 green, 1–2 amber, 3+ red. Very low traffic alone can't make red.
- **FAA at an unwatched or not-visible US airport:** owner decision §8.2. Plan §7 currently says "without enough watching it is grey", so as written the light stays grey and the FAA item shows below it as text.

**Circling:** for each aircraft, sum the **signed** change in track between consecutive airborne fixes (each pair at most 90 s apart, both with a track, altitude above 2,000 ft above field elevation). A circle is a net turn of 360° in one direction within 10 min; a pair turning the other way by more than 90° net, a gap over 90 s, a missing track or a ground fix resets the sum. The circle is attributed to this airport if its mean position is closer to this airport than to any other catalogue airport with scheduled service (OurAirports `scheduled_service`), within the 25 nm area. Each aircraft counts once per 20 min.

**Taxi-out:** needs runway positions (OurAirports `runways.csv`, imported with the catalogue).
- **Parked** = ground speed under 3 kt for 5+ min, more than 0.3 nm from every runway centreline (so a hold short or queue near a runway isn't parking).
- **Taxi-out** = from the end of the last parked spell to take-off. The take-off must be an **observed** departure (ground and air fixes at consecutive polls, so its time is known to 90 s); D-019 bridged departures are excluded, not estimated.
- The parked spell and the take-off must be in the **current window**, with no ground-fix gap over 3 min between them and ground speed present on the parked fixes; otherwise the departure isn't measured.
- Stops near a runway (queues) stay inside the taxi-out, so a long queue raises it.

**3a. Go-around (accepted only after review):** one aircraft, airborne throughout, every fix pair at most 90 s apart, with numeric altitude, vertical rate and track, at an airport with a known field elevation:
- at least two consecutive fixes descending at 300 fpm or more, the second under 800 ft above the field and within 3 nm, aligned within 30° of a runway heading;
- then within 5 min a climb above 1,500 ft above the field, still within 30° of that runway heading (it flew the missed approach, not a departure turn);
- no ground fix in between.

Acceptance before it scores: synthetic positive and negative tests pass, and **every** candidate on the kept recordings is reviewed by hand (track plot). If more than a quarter of them aren't go-arounds, or the rate exceeds 1 per 100 arrivals in those hours (arrivals = detected arrivals in the same period), go-arounds are shown only as information in v0.1.

**3b. Typical traffic:** `data/airport-traffic.json`, one row per airport: movements per year, the year, a source (airport annual report, ACI or a government statistic), and optionally a daytime share (default 0.9).
- Typical daytime rate per minute = yearly × daytime share ÷ 365 ÷ (17 × 60).
- **Expected** = that rate × the watched minutes of the current window that fall in daytime.
- Hand-maintained, starting with the validation-set airports. No row: unknown.

## 4. Detection (extends the CF-011 detector)
- Runs in the same single-flight section and Redis state as the movement detector, once per usable poll. No new polling, no background collection (P6).
- **Per aircraft** (on the remembered fix): signed turn sum and its start, the end of the last parked spell, and the go-around candidate.
- **Events** (kept 1 h): circles (aircraft, time, position), taxi-out durations (departure, minutes), go-arounds.
- **Window breaks** (failed poll, gap, state loss) reset turn sums, parked spells and go-around candidates; events from earlier windows stay but local signs only use the current window.
- **Visibility counters** per window: polls with airborne aircraft, distinct airborne aircraft, ground fixes.

## 5. API
`GET /v1/airports/{code}/disruption`
- `level`: `green`, `amber`, `red` or `grey`; `score`: integer, **null when grey**; `grey_reason` when grey (`not_watched`, `not_visible`, `no_data`); `version`: `"v0.1"`.
- `signs`: list of `{kind, status, points, basis}`; points are 0 unless present. Example: `{"kind": "taxi_out", "status": "present", "points": 1, "basis": "median 27 min over 5 departures in the last 30 min"}`.
- `window`: the current window's start and watched minutes, or null; `faa`: the item in force with its effective times and fetch time, or null; `as_of`; `disclaimer`.
- Computed on read from the stored state, the time of reading, and the cached FAA feed.
- **FAA adapter:** fetched at most every 5 min while any US airport page is open, cached; timeouts and typed errors as other adapters (D-006). Airport code = the catalogue IATA code for US airports (KJFK → JFK, PHNL → HNL). Items count only within their effective times; partial closures (text not a full airport closure) are ignored. A feed older than 15 min makes the FAA sign unknown. Recorded XML fixtures, no live calls in CI.

## 6. UI
- The light, score and basis line next to the movements list; grey shows its reason.
- When the map is closed or the tab hidden, polling stops (CF-010), so the window closes and the light goes grey (or shows FAA text, §8.2).
- The colour is never the only cue: the text and score are always shown.

## 7. Tests
- Per sign: measurable/unknown boundaries, present/absent thresholds, points.
- Light: grey when all unknown even after long watching; very low traffic alone caps at amber; one FAA item, never summed; score null when grey.
- Watching: a 45-min window, a 14-min outage and a 1-min new window is unknown for every local sign; a window not polled for 90 s at read is unknown.
- Visibility: a window of empty usable answers is grey, never green or low-traffic.
- Circling: alternating turns never make a circle; a hold attributed to a neighbouring airport doesn't count; one aircraft counts once.
- Taxi-out: a runway queue raises taxi-out; a D-019 bridged departure isn't measured; a ground gap over 3 min or missing speed isn't measured.
- Go-arounds: synthetic positive and negative cases, missing fields, fix gaps; the hand review of recording candidates is recorded in the build notes.
- Traffic: prorating to watched daytime minutes, daytime clipping, the 10-expected floor, estimated counted and withdrawn excluded.
- FAA: recorded XML for a ground stop, a programme with delays (scored once), a partial closure (ignored), an expired item, a stale feed, KJFK mapping, non-US `not_applicable`.
- Recordings: each kept KDFW, KSFO and WSSS recording replays to a recorded expected light per 30-min step (golden file), and none is red.
- UI unit and e2e: each light, grey reasons, the basis line, the disclaimer, and a check that no string says "predict".

## 8. Open points for the owner
1. **Thresholds and points** in §3: starting points from these hours; revisited after the first recording of a disrupted hour.
2. **FAA at an unwatched US airport:** (a) the light stays grey and the FAA item shows as text below it (current plan §7 wording; recommended, simplest and consistent); or (b) the light shows the FAA item (an amended §7).
3. **Go-arounds:** score them only after the §3a review passes (recommended), or leave them out of v0.1.
4. **Uncertain taxi-out** (bridged take-offs, gaps): not measured (recommended), or scored conservatively.

## 9. Risks
- **Holding outside the area:** holds at many hubs sit 20–40 nm out, beyond the 25 nm area; those aren't seen. Circles inside the area near another airport are attributed by distance, which can still err between close airports.
- **No disrupted hour recorded yet:** the starting points may be too strict or too loose.
- **Ground coverage:** taxi-out is unknown at airports without ground fixes; their light relies on fewer signs, and the basis says so.
- **Typical-traffic figures** age, and an airport with a lot of night traffic is mis-scaled until its daytime share is set; each row carries its year.

## 10. Design critique (Codex, r1 → r2)
Report: `~/codex-reviews/ClearFlight-API-cf012-critique-20261224T121025Z.md` (4 High, 5 Medium, 1 Low; all accepted).
- **High:** watching summed across windows → current open window only, expired on read. Empty answers counted as calm → visibility rules; all-unknown is grey. Runway queues reset taxi-out → parked defined away from runways, queues included. Circling for a neighbouring airport, alternating turns → signed turns, attribution, distinct aircraft; the "can only under-score" claim removed.
- **Medium:** D-019 bridged take-offs in taxi-out → excluded. Go-around acceptance that a silent rule passes → fix-gap and field rules, hand review, positive tests. Traffic exposure → prorated, floor of 10 expected. FAA double counting and staleness → one item, effective times, 15-min staleness, IATA mapping. Evidence wording → candidates and hypotheses.
- **Low:** grey score and replay expectations → null score, golden per-step lights.
