# Decisions log

Record technical and product decisions that constrain future work. Add new entries at the top. Each entry needs a date, the decision, the reason and a source (plan section, PR or issue). Do not record decisions here that have not actually been made.

Locked pilot decisions live in [development-plan.md §1](development-plan.md) and are not repeated here. Changing them requires a plan version increment (plan §11 change policy).

## Format

```markdown
### D-NNN: <title> (YYYY-MM-DD)
- **Decision:**
- **Why:**
- **Alternatives considered:**
- **Source:** PR #/issue #/plan §
- **Status:** accepted | superseded by D-NNN
```

## Entries

### D-020: CF-012 is a delay light and score from live signs of delays (2026-12-24)
- **Decision:** CF-012 shows a traffic light (green "no signs of delays", amber "some signs", red "significant signs", grey "not watched long enough") and a score, built from signs seen now: aircraft holding, long taxi-out or departure queue (where ground traffic is seen), go-arounds, FAA delay programmes and ground stops (US), and traffic far below a typical rate. The typical rate comes from a static file of published yearly movement totals (source and year per airport). The hover shows which signs caused the light. Point values and thresholds are starting points, tuned on our recordings.
- **Why:** the owner wants the app to focus on what is happening now. Lighter traffic doesn't mean delays (delays often build at normal or peak traffic), so a traffic rate can't drive a delay light; the signs above can, with no data collection.
- **Alternatives considered:** a traffic rate against OpenSky historical flights (needs a licence and many matched hours); a baseline from our own detector (needs background collection, against P6); a "busier/quieter than usual" signal or a traffic-ratio score (light traffic isn't disruption).
- **Consequences:** no baselines, no stored history, no OpenSky historical data; CF-012 needs no eligibility rule; very low traffic is a weak sign that can't make the light red alone.
- **Source:** owner, 2026-12-24; plan v1.4 §0c, P7
- **Status:** accepted

### D-019: Bridge ground-air gaps up to 10 minutes, across failed polls (2026-12-24)
- **Decision:** a ground fix and an airborne fix of one aircraft (either order) up to 10 min apart give an inferred movement (was 120 s in one window). Aircraft are remembered across failed polls and watching gaps for 15 min (pending arrivals are still dropped; a lost store forgets everything). A movement with no callsign on its newer fix takes the earlier fix's, if that fix was airborne. A bridged movement over 2 min shows its whole time range.
- **Changed by the design critique** (3 High, 3 Medium, all confirmed): store loss stays a hard reset; bridges must go forward in time; a landing seen on the ground is no longer withdrawn when the aircraft flies again; a movement never borrows an earlier ground fix's callsign (it may be the previous flight's); a store loss forgets aircraft and pending arrivals but keeps the duplicate guards, so a plane forgotten just after departing isn't counted twice; the 15-minute memory is applied before use; the API docs and the list show the time range. A remembered airborne aircraft is never "first seen", which made D-017's 10-minute go-around block redundant, so it was removed; a fix that withdraws an arrival can't be a first-seen departure either (code review).
- **Why:** at KSFO most missed take-offs fell in runs of failed polls, which made the detector forget every aircraft; at KDFW bridged landings had real gaps and lost their callsign. On the examined board hours (full comparison), found rose from 86.7% to 95.8% at KDFW (332 → 367 of 383) and from 91.2% to 98.8% at KSFO (156 → 169 of 171). 10 new unmatched detections: 6 are flights a passenger board doesn't list (business, private, cargo), 4 are airline flights not checked.
- **Alternatives considered:** a longer gap only (KDFW +8, KSFO +0); remembering aircraft only across failed polls, not watching gaps (the same logic applies to both).
- **Source:** owner, 2026-12-24; [proposal](gap-bridging-proposal.md); amends D-014 and D-017
- **Status:** accepted

### D-018: Movements are no longer validated against airport boards (2026-12-23)
- **Decision:**
  - **Observed movements** (the aircraft seen on the ground and in the air) are accepted as real without board checks. They are labelled observed, with no "validated" or "experimental" claim.
  - **Inferred movements** (seen only in the air, or across a gap) are labelled **estimated**, with no validated accuracy figure.
  - **The app makes no completeness claim** ("every movement", or a found percentage).
  - Board captures, sample airports and P5′'s coverage classes stop. Detector changes are tested on the recordings already kept.
- **Why:** board checks cost a recording schedule, board scrapers, a request budget and repeated host outages (2026-12-10 to 12-23). At KSFO and KDFW, 446 observed movements of flights the boards list gave no movement that didn't happen: the 14 that didn't match were all board timing (10 gate times more than 30 min after landing, 3 departures 2–3 h after the board's time, 1 number shared with another airline). All 34 observed movements of flights the boards don't list (business, private, cargo) had at least 2 ground and 2 airborne sightings, as the listed ones did ([KSFO and KDFW results](validation/2026-12-23-ksfo-kdfw-p5.md)). What the position data can't show is what was missed, and whether an inferred movement happened. Those are now not claimed rather than checked.
- **Limits:** the evidence comes from 2 US airports with good coverage, over 6 hours. A different feed or a weak-coverage airport could behave differently. The pre-set test for this decision required false ≤2% among listed flights: KSFO had 2.0%, KDFW 3.7%, all explained as board timing.
- **Open:** CF-012's eligibility ("class S or D applies", plan v1.2) no longer has a basis. It must be decided before CF-012's design.
- **Alternatives considered:** keep P5′ (time and outages, and no sample airport has passed); count only flights a board could list (cheap, but still needs boards); check unmatched detections by hand (not repeatable).
- **Source:** owner, 2026-12-23; plan v1.3 (§0b, §7, §11 P5″); supersedes P5′ and amends D-014
- **Status:** accepted

### D-017: Wider limits for inferred movements, and late callsigns (2026-12-21)
- **Decision:** At every airport: an inferred departure is first seen within 4 nm and below 3,000 ft above field (was 2 nm, 1,500 ft); an inferred arrival is last seen within 3.5 nm (was 2 nm), still below 1,500 ft; a departure recorded without a callsign takes the first one that aircraft sends within 5 min. The coverage mode keeps its 2 nm / 1,500 ft evidence gate.
- **Why:** WSSS found only 21 of 84 departures; 60 of the 63 missed were in the data but first seen outside the limits. With the change its three hours reach 91% found. The limits were chosen on those hours, so WSSS is a calibration airport and this isn't a validation.
- **Alternatives considered:** departure limits only (84% found); 5–6 nm (one more departure); requiring the aircraft to be heading away from the airport (removed real departures at KJFK).
- **Source:** owner, 2026-12-21, before any KSFO or KDFW validation hour was compared; [proposal and evidence](inferred-movement-limits-proposal.md); amends D-014
- **Status:** accepted

### D-016: P5′ chance-match check bounds unresolved flights instead of failing on them (2026-12-20)
- **Decision:** In the ±3 h coincidence check, a listed flight without an actual time no longer makes a direction unmeasurable. Every shifted detection whose match could depend on when that flight moved (linked by flight number or aircraft type, directly or through other rows and detections) counts as coincidental. The 1% limit, the board-coverage requirement and the tolerances are unchanged.
- **Why:** SFO drops flights about 4 h after their scheduled time, and DFW drops the day's flights at local midnight. Long-delayed flights therefore never get an actual time (DFW 2026-12-19: 31 still unresolved in the last capture; SFO 2026-12-19 08–11 UTC: 2 of 68), and under the old rule any one of them failed the hour. The new count is an upper bound on coincidental matches, so it still assumes the worst.
- **Alternatives considered:** keeping the rule (of these three boards, probably only Changi could be validated); ignoring unresolved flights (would hide possible matches).
- **Source:** owner, 2026-12-20, before any SFO, DFW or Changi validation hour was compared; [proposal §5](movement-confidence-proposal.md); `scripts/p5_compare.py`
- **Status:** accepted

### D-015: adsb.lol API key, quota cooldown, one key per deployment (2026-12-02)
- **Decision:**
  - An optional `ADSBLOL_API_KEY` is sent only as `x-api-key`. A 429 becomes `quota_exhausted` / `daily_budget`, and starts a shared cooldown until the reset, scoped per key by a one-way fingerprint.
  - **Every instance sharing Redis uses the same key.** A rotation switches all instances together.
  - The gap left during a mixed-key rotation is accepted: a request can get the other key's quota error for up to 5 s, after which it fetches again.
- **Amended 2026-12-02:** not every 429 is the daily quota. adsb.lol also has a short-term limit; a probe got a 429 after 10 quick requests with 489 of 500 daily requests left. Only a 429 whose `x-ratelimit-remaining` clearly shows the daily window at 0 starts the cooldown. The `w=86400` entry decides, or a single bare `0`. Any other 429 is a 503 `rate_limited` with `Retry-After` (1–300 s, else 60 s) and no cooldown.
- **Why:** adsb.lol limits keyless use to 500 requests a day per IP. The cooldown property failed review twice after fixes (SHRIKE S2). Its root cause is that fetch locks and failure notes are per airport while quotas are per key. Per-key coordination was offered and not chosen: the app runs one instance.
- **Alternatives considered:** coordinate locks and failure notes per key (more Redis keys, possible duplicate fetches during a rotation, a new review round).
- **Source:** branch `feat/adsblol-api-key`; Codex review packet `clearflight-adsblol-key` (rounds 1–3)
- **Status:** accepted

### D-014: CF-011 observed movement rules (2026-11-15)
- **Decision:** detect departures and arrivals only from positions already polled for a viewed map (no background polling), attribute them to the nearest catalogue airport within 4 nm (dropped when ambiguous within 1 nm), label each `observed` or `inferred`, show what was watched and why each window ended, keep 6 h, and mark every airport `experimental` until it passes the P5 comparison with its board (design §9: combined figures; scheduled-time comparison labelled weaker evidence where actual times aren't published). Store: one state key per airport with a compare-and-set on the last processed data time.
- **Why:** free volunteer data can't give complete movements; honest windows and methods avoid implying a full board. Live probes (2026-11-15) showed ground transitions at KJFK/RJBB/YSSY, airborne-only coverage at WSSS and none at several Asian airports. Nearest-airport attribution is simpler than callsign matching and needs no schedule data.
- **Alternatives considered:** a fixed 5 nm radius (double-counts neighbours such as Northolt); callsign/schedule matching (needs data we don't have free); background polling (cost, quota, and the plan's no-polling rule); multi-key Lua store (more failure modes than one key with compare-and-set).
- **Amended 2026-11-16 (owner, plan v1.2, P5′):** validation moves from per-pilot-airport P5 to per coverage class ([proposal r4](movement-confidence-proposal.md)). No airport has special status. Identity uses no curated data. Sample airports need ≥80% flight-number callsigns. ATC-callsign-dominated airports (EGLL) stay unknown until tested. The pass needs worst-case false ≤10%. The `validation` field is kept, derived from the class.
- **Amended 2026-11-16 (owner, after P5):** an aircraft seen on the ground and then in the air (or the reverse) with up to 120 s of missed polls between, in one watched window, is an **inferred** movement. At Kansai and Incheon, receivers lose aircraft low over the runway for 1–3 polls. P5 identity is by flight number, then airline + aircraft type (design §9). No pilot airport has passed P5 yet; all stay experimental.
- **Source:** [cf-011-design.md](cf-011-design.md) r3 (approved 2026-11-15), plan v1.1 §5 CF-011
- **Status:** accepted

### D-013: CF-010 airport map rules (2026-11-11)
- **Decision:** The airport map follows [cf-010-design.md](cf-010-design.md) r3, with the owner's choices M1–M6:
  - M1: an OpenFreeMap basemap via MapLibre GL JS 6.16.0, lazy-loaded, with a configurable style URL;
  - M2: a "Live map" section on the airport page;
  - M3: observed conditions at stations within 50 nm (`/nearby-conditions`);
  - M4: RainViewer radar, but only with `RAINVIEWER_EDUCATIONAL_USE=true`, off by default in the UI, latest frame only, labelled coarse;
  - M5: aircraft refresh every 30 s only while the tab is visible and the map is on screen;
  - M6: an always-visible list with the same data.

  **Implementation rules:**
  - Every request path of the gated polling hook (first load, interval, resume, manual, 503 retry) waits for "active"; work that falls due while inactive is deferred.
  - State claims expire: `no_aircraft` and `coverage_unknown` at `observed_at` + 60 s, `quota_exhausted` at `retry_at`. Each position expires at its `expires_at`, stations by their freshness times, and the radar frame at `current_until`.
  - Station and airport markers are DOM labels with the number and level word (no glyph downloads).
  - MapLibre's worker is emitted by Vite and set with `setWorkerUrl`. The bundled default can't find it, which would have shipped a broken map. It was caught before commit, when the e2e test was made to require the real canvas instead of accepting the fallback.
  - Local e2e is capped at 4 workers, because software WebGL in headless Chromium is CPU-heavy.
- **Why:**
  - honest live claims (plan §4) and no background polling (P6);
  - the free-data licences (plan §8, RQ-003);
  - privacy, since tiles reveal the viewed area to the tile host;
  - accessibility.
- **Alternatives considered:**
  - OSM's own tiles (best effort, blocks without notice);
  - Stadia or MapTiler free tiers (non-commercial only);
  - a separate map page;
  - the airport only;
  - no radar;
  - 15 s polling;
  - a toggled list.
- **Source:** cf-010-design.md §9 and §11 (Codex design critique: 2 High and 3 Medium, plus 1 constraint conflict, all fixed in r3); RQ-003 (local research note, 2026-11-11); branch `feat/cf-010-airport-map`.
- **Status:** accepted

### D-012: CF-009 live positions rules (2026-11-10)
- **Decision:** Live positions follow [cf-009-design.md](cf-009-design.md) r3, with the owner's choices C1–C6:
  - C1: adsb.lol is the default, with OpenSky behind the same interface;
  - C2: register an OpenSky account (OAuth2 client credentials; anonymous is the fallback);
  - C3: a 25 nm radius;
  - C4: positions are never shown more than 60 s old;
  - C5: LADD/PIA-flagged aircraft are withheld, and registration, owner and type are never exposed;
  - C6: "no aircraft" only with coverage evidence (an airborne target seen in the last 24 h).

  **Implementation rules:**
  - Surface vehicles and towers are excluded before any state or coverage decision.
  - Expiry is per position, checked at every read.
  - The OpenSky credit budget uses atomic Lua reservation with a per-second slot, raise-only reconciliation from `x-rate-limit-remaining`, and a day sentinel for counter loss, and fails closed without Redis.
  - Single-flight uses an owner-token lease longer than a 20 s operation deadline.
  - Redis keys use the canonical airport code.
  - OpenSky runs only with `OPENSKY_EDUCATIONAL_USE=true` (licence gate).
  - `fakeredis[lua]` is a dev-only dependency, so the Lua scripts are tested for real.
- **Why:**
  - honest traffic claims (plan §4);
  - provider budgets (plan §3);
  - the licence gate (plan §8, P4);
  - privacy.
- **Alternatives considered:**
  - OpenSky as the default;
  - anonymous OpenSky only;
  - 15 or 40 nm;
  - treating any fresh empty answer as "no aircraft";
  - no privacy filtering.
- **Source:** cf-009-design.md §8 and §11 (Codex design critique: 5 High and 3 Medium, all fixed in r3); branch `feat/cf-009-flight-positions`.
- **Status:** accepted

### D-011: CF-008 forecast outlook rules (2026-11-09)
- **Decision:** The forecast outlook follows [cf-008-design.md](cf-008-design.md) r3. The owner chose F1–F5, all as recommended:
  - F1: an hourly outlook with the prevailing score, plus "up to N" for TEMPO/PROB;
  - F2: 12 hours;
  - F3: the worse state during transitions;
  - F4: outlined forecast styling, never on the observed card;
  - F5: "may be worse (details unknown)" and "not yet valid" are shown plainly.

  **Implementation rules:**
  - Field presence comes from the raw TAF groups.
  - Metric visibility is read from the raw token.
  - A base/FM group without weather means no significant weather.
  - An unknown change type, or misaligned raw/decoded groups, makes the whole TAF unknown.
  - Invalid payloads are a 502 `invalid_forecast`.
  - The index scoring is shared, with per-kind wording.
  - On screen, hours age by their `end` and the forecast is withdrawn at `valid_to`.
- **Why:** to keep forecasts unmistakable from observations, and to never show missing or uncertain data as reassuring (plan §1, §7).
- **Alternatives considered:** listing the TAF groups as written; the full 24–30 h validity; new conditions from the start of a transition.
- **Source:** cf-008-design.md §7 and §9 (Codex design critique: 4 High and 2 Medium, all fixed); branch `feat/cf-008-forecast-outlook`.
- **Status:** accepted

### D-010: Plan v1.1 — a free-data flight phase before public release (2026-11-09)
- **Decision:** [Development plan v1.1](development-plan.md) replaces v1.0's weather-only scope with Phase 2 (CF-008–CF-013), before any public release:
  1. a forecast outlook (TAF);
  2. live aircraft positions;
  3. an airport map;
  4. observed movements;
  5. disruption signals (heuristic; plus FAA NAS events for US airports);
  6. a flight lookup with best-effort delays.

  **Policies:**
  - Free data only.
  - "Predictive scoring" means the forecast outlook plus disruption signals; per-flight delay prediction is deferred (P1).
  - Public release (CF-006) only after all of Phase 2 (P2), with the forecast first (P3).
  - OpenSky for development/educational use only; a data-licence gate before CF-006 covers positions, history, baselines and caches (P4).
  - Movement detection needs ≥90% found and ≤5% false at a busy hour per pilot airport (P5).
  - No background collection; positions are polled only while viewed (P6).
  - Delays are shown only for same-event times and resolved flight instances, labelled partial.
- **Why:** The owner wants flight data and fuller predictive scoring before going public (2026-11-07), on free data (2026-11-08). Research RQ-002 (verified 2026-11-08) found:
  - free live positions exist (OpenSky with restrictive terms, adsb.lol under ODbL);
  - free schedules exist only in small allowances (AeroDataBox 400 units/month, AviationStack 100 requests/month);
  - free official delay data exists only for US airports at airport level (FAA NAS Status);
  - callsigns don't reliably map to flight numbers.

  So complete per-flight delays aren't possible on free data. The design critique (4 High, 1 Medium) added the licence gate for baselines, the same-event delay rule, the split coverage states, the traffic-window completeness rule and the quota failure model.
- **Alternatives considered:** a paid schedule source for complete delays (deferred; owner wants free data); a per-flight delay model (deferred, P1); release after a subset of Phase 2 (rejected, P2); background collection for the pilot airports (rejected, P6).
- **Source:** owner decisions 2026-11-07 to 2026-11-09; plan v1.1 §11–§13.
- **Status:** accepted 2026-11-09 by project owner.

### D-009: Search ranks airports with scheduled service higher; "6+" visibility is 10 km; full zone names (2026-11-05)
- **Decision:**
  - **Snapshot (amends D-005):** the snapshot gains a `scheduled` column ("yes"/"no", from OurAirports' `scheduled_service`).
  - **Search order:** exact code match; then airports with scheduled airline service before those without; then the match tier (name/city prefix, word prefix, substring); then size, then name.
  - **"6+" visibility (amends D-006):** when the provider sends "6+" and the raw report contains a metric `9999` or `CAVOK` (10 km or more), the adapter reports 10,000 m with `visibility_at_least`. Any other "6+" (e.g. a North American `P6SM`, more than 6 SM) stays at 6 SM, about 9,656 m, "at least". Scores don't change (≥ 8000 m scores 0).
  - **Zone names (refines D-008):** the frontend shows the browser's abbreviation when it has a real one ("GMT", "BST", "EDT", "WET"), otherwise the full name ("Japan Standard Time"), and only an offset when the browser knows no name.
- **Why:** Owner cleanup list 2026-11-04:
  - "kennedy" ranked a small Canadian airport above JFK, and "paris" put the business-only Le Bourget before Orly; travellers search for airports they can fly to.
  - A European "9999" report read as "9.7 km or more".
  - London showed as "UTC+0" in the smoke test. That turned out to be Playwright's headless Chromium, which ships without zone names; full browsers show "GMT". The fallback still helps where a browser has no abbreviation: "Japan Standard Time (UTC+9)" instead of only "UTC+9". Guessing "GMT" for every UTC+0 zone would be wrong for Lisbon (WET).
- **Alternatives considered:**
  - Scheduled service as a tie-break within a match tier only. Implemented first, but it didn't fix "kennedy": Gahcho Kue's city "Kennedy Lake" is a prefix match.
  - A passenger-volume ranking (no data source).
  - Always the long zone name (longer on phones).
- **Source:** cleanup PR 2; snapshot regenerated from the 2026-11-05 OurAirports export (11,260 airports, +9 since 2026-10-30; 4,074 with scheduled service).
- **Status:** accepted 2026-11-05. The owner chose the cleanup items; the change in ranking rule from "within a tier" to "ahead of tiers" was made during implementation and is flagged for owner review in the PR.

### D-008: Frontend MVP design and the API ageing fields (2026-11-03)
- **Decision:** The CF-005 frontend follows `docs/cf-005-design.md` r3 with the owner's choices:
  - **D1:** both unit systems, metric first, no toggle.
  - **D2:** level colours slate blue / amber / orange / red, plus grey dashed for unknown. No green anywhere, and the number and level word always appear together.
  - **D3:** search as you type (2+ characters, 250 ms).
  - **D4:** auto-refresh every 5 minutes while visible, plus a Refresh button with a 60 s cooldown. A failed refresh keeps the last good data.
  - **D5:** pilot airports plus browser-only "recently viewed"; a site-wide "popular" list is deferred.
  - **D6:** the "calm instrument panel" look, with a redesign earmarked.
  - **D7:** `frontend/` in this repo.
  - **D8:** the URL is rewritten to the API's canonical `airport.code`.
  - **D9:** react-router.
  - **D10:** an 80% frontend coverage gate.
  - **D11:** the v1 conditions response adds `current_until` and `stale_until`, computed from the backend's thresholds (still the single freshness authority, D-007). The page withdraws the score after `current_until` and hides the values after `stale_until`, even while refreshes fail or after a background tab returns.
  - **Request ownership:** every request, retry and timer belongs to the airport on screen and is cancelled when leaving it; late responses are ignored.
  - **Contract:** recorded fixtures are checked against the Pydantic models (backend) and against a runtime schema in `frontend/src/api/` (frontend). The TypeScript types are derived from that schema, and the client validates every response with it, so field names, value types, nullability and enums can't drift. A malformed 200 is treated as a failure (`invalid_response`); during a refresh, the last good data is kept.
  - **Checks:** `make run-checks` stays Python-only; `make frontend-checks` runs in separate CI and release jobs. `npm audit` allows no runtime advisories and nothing high or above anywhere. A moderate `minimatch` advisory in the lint tooling, which isn't shipped, is accepted until upstream fixes it.
  - **Packages** are pinned exactly, at the newest release at least two weeks old (TypeScript 6.0.3: typescript-eslint 8.71 doesn't support TypeScript 7).
- **Why:** Plan §1–2 and §7 (mobile-first, accessible, no misleading safety/delay claims, honest unknown/stale states, shareable URLs). The owner chose each option in a walkthrough. The design critique (CORMORANT) found data that outlived its eligibility (High), the IATA-only canonical-URL case, an inaccurate cost note, contract drift, CI callers, and request ownership; all are addressed.
- **Alternatives considered:** a units toggle; traffic-light colours; search on submit; manual-only refresh; a separate frontend repo; a hand-written router; re-fetching at each age boundary instead of D11 (would blank the page during an outage).
- **Source:** CF-005 (issue #6); spec r3 and critique in `~/codex-reviews/clearflight-cf005-design/`; owner walkthrough 2026-11-03.
- **Status:** accepted 2026-11-03 by project owner, including the `npm audit` gate thresholds (approved 2026-11-03 after implementation).

### D-007: v1 conditions contract and conditions index v0.1 (2026-11-02)
- **Decision:**
  - **Route:** `GET /v1/airports/{code}/conditions` takes IATA (3 letters) or ICAO (4 alphanumerics) in any case. Anything else is `400 invalid_code`; an unknown airport is `404 airport_not_found`.
  - **Response:** `airport`, `observation`, `conditions`, `data_status`, `unavailable_reason`, `last_observed_at` (models in `app/api/models.py`).
  - **Freshness:** one authority, `metar.freshness`, with the configurable thresholds and one clock per request. `current` is scored; `stale` is shown but not scored.
  - **Unavailable:** older than the stale limit gives `unavailable` / `observation_too_old` with `observation: null` and `last_observed_at`. No report gives `no_report`. An airport without ICAO gives `no_metar_station`. All are `200`.
  - **Provider failures** follow D-006: 504 `provider_timeout`, 502 `provider_error`, 503 `rate_limited` with Retry-After. Error bodies are `{"detail", "reason"}`.
  - **Index v0.1:** the maximum of four components, with bands as in [API.md](API.md) (formerly in the README).
    - Wind uses the higher of speed and gust.
    - Visibility breakpoints are 8000 / 4800 / 1600 / 800 m (the common 5 / 3 / 1 statute-mile flight-category breakpoints, used only as severity bands), with a 10 m tolerance for AWC's mile rounding.
    - Ceiling breakpoints are 3000 / 1000 / 500 / 200 ft.
    - Weather groups are parsed as intensity + descriptor + phenomena. BL with SN/SA/DU scores 3, and DR (low drifting) is treated like mist, scoring 0. SG, IC and UP score with rain, as in plan r2.
  - **Score rules:** a score needs a current observation with known wind, visibility, ceiling and weather, except that known components already at 10 give 10. Levels: low 0–2, moderate 3–5, high 6–7, severe 8–10, unknown.
    - **Unrecognised weather group:** the weather factor is unknown (owner decision, 2026-11-02, after review; this replaces plan r2's "scores 0"). Groups are captured for later scoring: logged, and counted once per observation in Redis (`conditions:unrecognised_wx:counts` / `:examples`, no expiry). `scripts/unrecognised_weather.py` lists them.
    - **Gust without a sustained speed:** a gust ≥ 50 kt gives the wind factor 10; otherwise wind is unknown.
    - `age_minutes` is rounded up, so it never looks fresher than `data_status`.
  - **Adapter change (amends D-006):** an observation that isn't current when fetched is cached for 60 s instead of 600 s. On 2026-11-02, AWC's CDN served a 3-hour-old RJBB report although a newer one had been received 12 minutes earlier.
  - **Wording:** generated text never claims safety, delays or forecasts (tested). A fixed disclaimer is always included.
  - **Other routes:** `GET /health` added. The legacy `/airport/{code}` stays unchanged and deprecated, and is removed in CF-006.
  - **CF-001 carry-over:** the legacy provider cache keys now hash a key-free string.
- **Why:** Plan §3, §4 and §7 (stable contract; deterministic scoring; stale or missing data never presented as low). Taking the maximum avoids diluting a single severe factor. The max-10 exception scores dense fog honestly without ever producing a reassuring number from missing data. Expired values are withheld so old numbers can't be read as current. The design critique (CORMORANT case 3) found the weather-parsing ambiguity, the risk of two freshness authorities, the untestable Redis gate and a credential test that couldn't prove anything; all are fixed.
- **Alternatives considered:** a weighted average (dilutes single severe factors); always `unknown` when any input is missing (gives "unknown" in dense fog); returning expired values flagged (risks being shown as current); retiring or rebuilding the legacy route now.
- **Source:** CF-004 (issue #5); plan r2 and critique in `~/codex-reviews/clearflight-cf004-design/`; owner decisions 2026-11-02.
- **Status:** accepted 2026-11-02 by project owner (each decision chosen in a walkthrough).

### D-006: METAR observation contract, caching, rate cap and error mapping (2026-10-30)
- **Decision:**
  - **Source:** Aviation Weather Center `api/data/metar?ids={ICAO}&format=json`. The newest record by `obsTime` becomes `observed_at` (not `reportTime`, which can differ). Records more than 10 minutes in the future are ignored. 204 means no report and returns `None`, not an error.
  - **Units:** °C, kt (AWC converts MPS), metres for visibility (converted from statute miles; `visibility_at_least` for `N+`), feet for cloud bases, hPa.
  - **Validity rules:** each number must be finite and not a bool, within these ranges: temperature/dew point −90…60, direction 0…360, speed 0…250, gust 0…300 and not below the speed, visibility ≥ 0, pressure 850…1100, cloud base ≥ 0. Anything else becomes `null` for that field only. `rawOb` is never parsed for missing values.
  - **Sky:** `sky_condition` is `clear` (CLR/SKC/NCD/NSC), `cavok`, `clouds`, `obscured` (OVX) or `unknown`. `ceiling_ft` is the lowest BKN/OVC base, so a null ceiling must be read together with `sky_condition`. A BKN/OVC layer with a missing or invalid base makes `sky_condition` `unknown` with a null ceiling, because the ceiling could be at that unknown height.
  - **Freshness:** current ≤ 90 min, stale ≤ 180 min, then expired. These are configurable and computed at read time.
  - **Cache:** the normalised observation for 600 s and "no report" for 300 s. Malformed cached values are treated as misses. "No report" is cached only for a 204 or an empty list; a response whose records are all unusable returns `None` without caching, so it's retried on the next request (bounded by the rate cap).
  - **Provider protection:** User-Agent `METAR_USER_AGENT`; one retry after 0.5 s plus jitter on timeouts, connection errors, 429 (Retry-After capped at 2 s) and 5xx; an in-process token bucket of 30 requests/min, which retries also use.
  - **Status mapping for CF-004:** `MetarTimeout` → 504; `MetarUpstreamError` → 502; `MetarRateLimited` → **503 with Retry-After** (429 stays reserved for a future per-client limit). A known airport without a report is not a 404 (plan §4).
- **Why:** Plan §3–4 requirements. Live probes on 2026-10-30 showed the real formats: statute-mile visibility including "6+"/"10+", "VRB" wind, an obsTime that differs from reportTime, and garbled reports. The design critique (CORMORANT case 2) found the missing error contract, the missing validity rules, the cache JSON crash and the missing Compose settings; all are fixed.
- **Alternatives considered:** Parse `rawOb` ourselves (more precise visibility, but fragile); cache raw provider responses (re-parsed on every read, and freshness is easy to get wrong); a Redis-shared rate limit (deferred until there's more than one process); 429 for local budget exhaustion (it isn't the client's fault).
- **Source:** CF-003 (issue #4); plan r2 and critique in `~/codex-reviews/clearflight-cf003-design/`.
- **Status:** accepted 2026-10-30 by project owner (plan approval, including the 503 mapping and validity ranges).

### D-005: Airport catalogue is a committed snapshot with timezones derived at import time (2026-10-30)
- **Decision:** Airport metadata comes from OurAirports, filtered to large, medium and small airports with an IATA or ICAO code, and committed as `app/data/airports.csv`. Each airport's IANA zone is derived from its coordinates with `timezonefinder` 9.1.0 / `timezonefinder-data` 4.2026.5 when the snapshot is built (`scripts/import_ourairports.py`), with manual overrides in `app/data/timezone_overrides.csv`. A missing or `Etc/*` zone stays empty, never a fixed offset. The API loads and validates the snapshot at startup and fails to start if it is missing or invalid. DST rules come from the runtime's tz database through `zoneinfo`. Refresh is manual: rerun the script, which validates the new snapshot before replacing the old one.
- **Why:** No runtime or CI dependency on the 30 MB+ boundary data or on the network; reproducible, reviewable data changes; startup failure is better than 500s behind a green health check (owner decision, 2026-10-30). OurAirports + `timezonefinder` was the retained default from RQ-001. A one-off cross-check against OpenFlights (2026-10-30) found the same UTC offsets in January and July for 5,312 of 5,365 shared airports. Of the 53 differences, most come from OpenFlights' stale data (e.g. Yukon, Mexico and Chile rule changes). One was a real lookup error at a border airport, Gold Coast (YBCG), which is now an override.
- **Alternatives considered:** Download at build time (network needed for every build; data changes unreviewed); look up timezones at runtime (heavy dependency in the image); keep AviationStack for metadata (trial access only; returns duplicate records); include heliports, seaplane bases and closed airports (not useful for travellers).
- **Source:** CF-002 (issue #3); plan r2 with CORMORANT critique (`~/codex-reviews/clearflight-cf002-design/`); RQ-001 findings.
- **Status:** accepted 2026-10-30 by project owner (plan approval).

### D-004: Test suite must keep at least 80% coverage, branch-aware (2026-10-19)
- **Decision:** `make check-coverage` (part of `make run-checks`, so also CI) measures `app/` with `--cov-branch` and fails when the total is below 80% (`--cov-fail-under=80`). The total is coverage.py's total with branch measurement on, which counts executed statements and branch outcomes together; it is not a separate branch-only threshold. By review convention, not enforced by the gate, pull requests should not lower total coverage (note before/after in the PR), and exclusions (`# pragma: no cover`) need a stated reason.
- **Why:** Owner's standard for all Python projects. Coverage was reported but never enforced (statement-only: 89% at CF-001 close, 90% later; branch-aware: 91.62% on 2026-10-19, with no partial branches), so a large regression could merge unnoticed. This is a repository-wide floor; the plan §7 pilot gate still applies on top (≥80% for new transformation/scoring logic, with meaningful tests prioritised over the single number).
- **Alternatives considered:** Keep coverage report-only (no protection against regressions); a higher gate (would push towards tests written for the number); a separate branch-only threshold (needs extra tooling; branch coverage is already near 100%).
- **Source:** Owner instruction, 2026-10-19; PR #14.
- **Status:** accepted 2026-10-19 by project owner.

### D-003: Docker Hub publishing only from version tags (2026-10-18)
- **Decision:** CI builds the Docker image without pushing. Publishing happens only in `release.yaml` for `v*` tags, via the `release` GitHub environment.
- **Why:** Avoid publishing images from every push, and gate releases.
- **Source:** PR #11, `docs/cf-001-baseline.md`
- **Status:** accepted. Required reviewer (Yoyo-su) configured on `release` on 2026-10-18.

### D-002: Redis is internal to Docker Compose; hosted Redis via `REDIS_URL` (2026-10-18)
- **Decision:** Do not publish Redis port 6379 on the host. Optional `REDIS_URL` (authenticated `rediss://`) overrides `REDIS_HOST`/`REDIS_PORT`.
- **Why:** Security baseline (plan §3, CF-001.5).
- **Source:** PR #11, `docs/cf-001-baseline.md`
- **Status:** accepted

### D-001: Provider calls use timeouts, status checks and redacted errors (2026-10-18)
- **Decision:** Configurable `PROVIDER_TIMEOUT` (default 10 s). HTTP and provider error bodies are not cached. Access keys are redacted from request errors.
- **Why:** Stable baseline and no credential leakage (CF-001.6).
- **Source:** PR #11, `docs/cf-001-baseline.md`
- **Status:** accepted. Mapping failures to 4xx/5xx is deferred to CF-004.
