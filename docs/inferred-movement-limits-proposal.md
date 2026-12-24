# Proposal: wider limits for inferred movements

**Status:** approved by the owner, 2026-12-21 (all three changes, every airport; D-017). Amends [cf-011-design.md](cf-011-design.md) §3 (V3).
**Why:** Changi [failed validation](validation/2026-12-20-wsss-p5.md) with 44% of movements found. 60 of its 63 missed departures were in the position data but first seen outside the limits (2 nm, 1,500 ft).

## Proposed changes
| # | Change | Now | Proposed |
|---|---|---|---|
| 1 | **Departure limits:** first seen climbing, within | 2 nm, below 1,500 ft above field | **4 nm, below 3,000 ft above field** |
| 2 | **Late callsign:** a departure first seen without a callsign | stays blank | takes the first callsign the same aircraft sends within 5 min |
| 3 | **Arrival distance:** last seen descending, within | 2 nm, below 1,500 ft | **3.5 nm**, height unchanged |

Change 1 is what was asked for. Changes 2 and 3 are separate: the tests showed that change 1 alone doesn't reach 90% at Changi.

**Kept as they are:** climbing or descending over 200 fpm, never a departure on the first poll of a window, the 10-minute rules, 2 absent polls for arrivals, nearest-airport attribution, and the "inferred" label. The coverage counter for low aircraft keeps its 2 nm / 1,500 ft gate, so coverage labels don't shift.

**Where it applies:** at every airport, not only those without ground data. One rule is simpler, and it adds few unconfirmed departures where low coverage is good (below).

## Evidence: Changi, the 3 recorded hours
| Rules | Departures found | Arrivals found | All found (≥90%) | False (≤5%) | Worst-case false (≤10%) | Chance matches +3 h / −3 h (≤1%) |
|---|---|---|---|---|---|---|
| Current | 21 of 84 | 35 of 43 | 44.1% | 7 of 66 (10.6%) | 21.3% | 3 / 0 of 75 |
| 1 | 72 of 84 | 35 of 43 | 84.3% | 10 of 122 (8.2%) | 13.2% | 4 / 1 of 129 |
| 1 + 2 | 77 of 84 | 35 of 43 | 88.2% | 10 of 129 (7.8%) | 7.8% | 2 / 1 of 129 |
| **1 + 2 + 3** | 77 of 84 | 39 of 43 | **91.3%** | 10 of 133 (**7.5%**) | 7.5% | **2** / 1 of 133 |

- **Why 4 nm and 3,000 ft:** 3 nm finds 69 departures, 4 nm finds 72, 5 nm and 6 nm find 73. At 4 nm, 4,000 ft finds no more than 3,000 ft. A test that the aircraft is heading away from the airport changed nothing at Changi and removed real departures at KJFK, so it isn't proposed.
- **These figures are fitted.** The limits were chosen on these hours, so they show what is possible, not a validated result.

## Evidence: false departures at airports where the ground is visible
Ground positions and everything below 1,000 ft within 8 nm were hidden, so the airports look like Changi. Each inferred departure was then checked against the full data. This compares the detector with itself, not with an airport board, so it shows whether planes were really there, not a proven error rate (KSFO, KJFK and VHHH probes, one KDFW recording; no KSFO validation hours were used).

| Of 339 departures inferred with change 1 | Count |
|---|---|
| Confirmed: the full data has the departure | 283 |
| Real: on the ground at the airport shortly before | 38 |
| Very likely real: first seen below 600 ft near the airport, then climbing | 16 |
| Unclear | 2 |

None had flown in from beyond 6 nm. In the same setup, the current limits infer 121 departures.

**With only ground positions hidden,** change 1 adds few unconfirmed departures: KDFW found 94% → 95% with 18 → 19 unconfirmed, KSFO 90% → 95% with 3 → 3, KJFK 82% → 93% with 6 → 6, VHHH 90% → 90% with 29 → 32.

**Arrivals (change 3),** with positions below 200 ft hidden: at 3.5 nm, 165 arrivals were inferred at KSFO, KJFK and VHHH. 146 were confirmed, 14 were on the ground there within 15 min, and 5 were not confirmed.

## What this does not fix
- **Changi would still not pass.** False stays at 7.5%. By callsign and aircraft type, all 10 look like cargo or other flights that a passenger board doesn't list. That isn't confirmed, and the rules count them as false.
- **Chance matches** stay at 1.5% at +3 h, above 1%.
- Both need a separate decision, for example a board that lists cargo. They shouldn't be solved by loosening the detector.

## Risks
- **Another airport's traffic:** a departure is given to the nearest airport in our catalogue at the point where the plane is first seen. With a wider distance, a plane that left a nearby airport and is first seen closer to this one is counted here, and an airfield missing from the catalogue can't claim its own traffic. Near Changi, Paya Lebar (5.1 nm) and Seletar (8.6 nm) are both in it. The reverse can happen with arrivals.
- **Inferred before observed:** an inferred movement blocks a later observed one of the same kind for 10 minutes. This rule isn't new, and in recordings from six airports the observed counts were the same with the old and new limits.
- **Go-arounds across a feed gap:** the design critique showed that a go-around could be counted as a departure after a failed poll. An aircraft whose inferred arrival is withdrawn is now not counted as departing for 10 minutes just because it is first seen climbing. If the failed poll comes before the arrival is inferred, the gap remains.
- **Stored state:** movements found under the old limits stay in the store until they expire, at most 6 hours. The format is the same, so nothing needs migrating.
- **Go-arounds and nearby airports:** an aircraft that reappears climbing after being lost could be taken for a departure. The tests found no clear case, but had few nearby-airport situations. Attribution still drops anything almost equally close to two airports.
- **Times:** a departure is timed when first seen, so wider limits can put it slightly later. Tolerances don't change.

## If approved
1. A new detector rule version, tests first, including go-around, neighbouring-airport and late-callsign cases, then a design critique and a Codex review.
2. WSSS becomes a **calibration** airport for class A. Its three hours can't count as validation.
3. Fresh hours, and held-out airports that nobody tuned on, decide whether class A passes (movement proposal §5). No such airport with a usable board has been found yet.
4. The KSFO and KDFW validation hours are compared with the new rules only if this is decided **before** that comparison. Their recordings can be replayed, so nothing needs recording again.

---
Aircraft position data from [adsb.lol](https://adsb.lol), © adsb.lol contributors, licensed under the [Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Figures and callsigns in this note are derived from it and are shared under the same licence.
