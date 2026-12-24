# CF-012 delay light — design spec (draft for owner approval)

**Status:** r1, draft for the owner, 2026-12-24. Not built.
**Sources:** D-020 and plan v1.4 (§0c, §3, §5 CF-012, §7, P6, P7); D-018 (no completeness claim); CF-011 design (detector, windows, coverage); measurements on the kept recordings (§2).

## 1. What the user gets
On the airport page, next to the live map, one **delay light** with a score:

| Light | Score | Text |
|---|---|---|
| 🟢 green | 0 | "No signs of delays" |
| 🟠 amber | 1–2 | "Some signs of delays" |
| 🔴 red | 3 or more | "Significant signs of delays" |
| ⚪ grey | — | "Not watched long enough" (or "No data for this airport") |

- **Basis (always shown, also on hover):** the signs behind the light, each with its points and what was seen, for example "4 aircraft circling nearby (+2) · taxi-out about 27 min (+1) · watched 52 of the last 60 min".
- **Wording:** "signs of delays", seen now. Never "delay prediction", "will be delayed" or safety wording (plan §7).
- **Disclaimer:** "Based on what volunteer receivers and the FAA show now. Not an official delay forecast."
- **Version:** the rules are heuristic v0.1; the API returns the version.

## 2. Evidence (kept recordings, 30 s polls, 2026-12-12 to 12-22)
| Recording | Hours | Taxi-out measured | Median / 90th pct / max (min) | Full circles above 2,000 ft | Naive go-arounds |
|---|---|---|---|---|---|
| KDFW ×4 | 10.8 | 460 | 6.0–9.2 / 11.5–18 / 65.5 | 1–6 per recording | 2–13 |
| KSFO ×2 | 5.4 | 142 | 10.0–16.0 / 16–21.5 / 36 | 2 each | 6–11 |
| WSSS ×3 | 7.6 | 0 (no ground fixes) | — | 1–2 each | 0–1 |

- **Taxi-out** = from the last time the aircraft was parked (still for 5+ min) to take-off, using ground speed. It's only measurable where ground fixes are seen (not WSSS). These hours (no known disruption) stay under 22 min at the 90th percentile; the 65.5 min outlier is one aircraft.
- **Circling** = a cumulative turn of 360° above 2,000 ft. In these hours it's rare (0–6 per 2–3 h), and several had N-registrations (likely general aviation).
- **Go-arounds:** a naive rule (low and descending near the field, then climbing within 5 min, no ground fix) found 6–13 in 3 h at KDFW and KSFO. That's far more than real go-arounds (a commonly cited rate is a few per 1,000 arrivals; not checked here), so most are likely noise: climbing departures with a brief negative vertical rate, or a landing hidden by missing ground coverage. **The rule in §3 is stricter and must be checked on recordings before it scores.** The detector's existing withdrawal of an inferred arrival found 0.
- **FAA NAS status** (`nasstatus.faa.gov/api/airport-status-information`, XML, fetched 2026-12-24) lists closures, ground stops, ground delay programmes and arrival/departure delays per US airport. Some "closures" are partial NOTAMs (e.g. closed to transient GA), which must not count.
- **Not yet seen:** a recording during real disruption. The starting points are set from normal hours plus margins, then reviewed once one is recorded (§8).

## 3. Signs and points (heuristic v0.1)
Each sign is **present** (with points), **absent** (0) or **unknown** (can't be judged here now).

| Sign | Present when | Points | Unknown when |
|---|---|---|---|
| **Circling** | aircraft (category A3 or heavier, or no category) completing a 360° turn above 2,000 ft within the area in the last 20 min | 2 aircraft: +1; 4 or more: +2 | watched under 15 of the last 20 min |
| **Taxi-out** | median taxi-out of departures in the last 30 min (at least 3 measured) | 25 min or more: +1; 40 or more: +2 | fewer than 3 measured (includes airports with no ground coverage) |
| **Go-arounds** | §3a, in the last 30 min | 2 or more: +1 | watched under 25 of the last 30 min |
| **FAA programme** (US only) | ground delay programme, or arrival/departure delays of 15 min or more | +2 | feed unavailable; `not_applicable` outside the US |
| **FAA stop or closure** (US only) | ground stop, or a full airport closure now in force | +3 | as above |
| **Very low traffic** | daytime (06:00–23:00 local), watched 45+ of the last 60 min, and seen movements under 25% of the typical daytime rate (§3b) | +1, and **never makes the light red alone**: on its own it caps at amber | no published figure, night, or not watched enough |

**Light:** score 0 green, 1–2 amber, 3+ red. **Grey** when every sign is unknown or absent and the airport wasn't watched 45 of the last 60 min, so "green" always means something was watched. FAA signs need no watching: at a US airport with an FAA sign present, the light shows it even when unwatched, and the basis says "FAA status only".

**3a. Go-around (stricter):** one aircraft, airborne throughout, with
- at least two consecutive descending fixes (−300 fpm or less) ending under 800 ft above the field within 3 nm,
- then a climb above 1,500 ft above the field within 5 min,
- no ground fix in between, and its track within 30° of its approach track (it flew on, not away to a departure route).

Accepted only if, on the kept recordings, it finds at most 1 per 100 arrivals at normal hours; otherwise go-arounds stay out of the score in v0.1 (shown as information only).

**3b. Typical rate:** `data/airport-traffic.json`, one row per airport: movements per year, the year, and a source (airport annual report, ACI or a government statistic). Typical daytime rate = yearly movements ÷ 365 ÷ 17 hours. Hand-maintained; airports without a row show "very low traffic" as unknown. The file starts with the validation-set airports (plan §2).

## 4. Detection (extends the CF-011 detector)
- Runs in the **same single-flight section and Redis state** as the movement detector, once per usable poll. No new polling, no background collection (P6).
- **Per-aircraft additions** to the remembered fix: cumulative turn above 2,000 ft (reset after a 90 s gap or a ground fix), the last parked time on the ground, and the go-around candidate state.
- **Stored events** (kept 1 h, like movements): circle completions, taxi-out durations at take-off, go-arounds.
- **Window rules:** a failed poll or window break resets per-aircraft turn and go-around candidates (no sign spans a break); taxi-out also needs the parked fix and take-off in one window, or the bridged gap rule of D-019 with the parked time inside the window.
- **Watched minutes** come from the existing windows.

## 5. API
`GET /v1/airports/{code}/disruption`
- `level`: `green`, `amber`, `red` or `grey`; `score` (integer); `version`: `"v0.1"`.
- `signs`: list of `{kind, status (present|absent|unknown|not_applicable), points, basis}`, for example `{"kind": "taxi_out", "status": "present", "points": 1, "basis": "median 27 min over 5 departures in the last 30 min"}`.
- `watched_minutes` (of the last 60); `faa`: the FAA items in force, or null; `as_of`; `disclaimer`.
- Computed on read from the stored state and the cached FAA feed. Positions disabled or the airport unknown: as `/movements`.
- **FAA adapter:** polled at most every 5 min, cached, timeouts and typed errors as other adapters (D-006); recorded XML fixtures, no live calls in CI.

## 6. UI
- The light and score near the map's movements list, with the basis line below.
- The page shows the light only while the map is open; elsewhere (and when unwatched) grey, or FAA-only at US airports.
- Accessible: the colour is never the only cue (the text and score are always shown).

## 7. Tests
- Deterministic unit tests per sign: present, absent and unknown boundaries; the very-low-traffic cap; grey vs green; FAA-only.
- Window-break tests: no turn, go-around or taxi-out spans a failed poll or state loss.
- Recorded-track tests: the KDFW, KSFO and WSSS recordings score green at normal hours (score 0 or 1), and the go-around acceptance bar in §3a.
- FAA parser tests on recorded XML: ground stop, programme, delays, partial closure ignored, non-US `not_applicable`.
- UI unit and e2e tests for each light, the basis line and the disclaimer; no "predict" wording (a test greps the strings).

## 8. Open points for the owner
1. **Thresholds and points** in §3 (starting points from normal hours; revisited after the first recording of a disrupted hour).
2. **FAA-only light** at unwatched US airports: shown (recommended), or grey until watched.
3. **Go-arounds:** score them only if the stricter rule passes the bar (recommended), or leave them out of v0.1.
4. **Score shown as a number** (recommended: the points total), or only the light and basis.

## 9. Risks
- **Circling outside the area:** holds at many hubs sit 20–40 nm out; the area is 25 nm, so some holding isn't seen (it can only under-score).
- **No disrupted hour recorded yet:** the starting points may be too strict or too loose until one is.
- **Ground coverage:** taxi-out is unknown at airports without ground fixes; their light relies on fewer signs, and the basis says so.
- **Typical-traffic figures** age; each row carries its year.
