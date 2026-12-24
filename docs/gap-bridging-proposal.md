# Proposal: bridging longer gaps between ground and air

**Status:** approved by the owner 2026-12-24 (D-019), and built with changes from the design critique (see D-019). It would amend [cf-011-design.md](cf-011-design.md) §3 ("Across a short gap") and §4 (window breaks).
**Why:** at KSFO and KDFW most missed movements were planes seen on the ground and in the air with no transition recorded ([results](validation/2026-12-23-ksfo-kdfw-p5.md); see its correction).

## Proposed changes
| # | Change | Now | Proposed |
|---|---|---|---|
| 1 | **Callsign from either sighting** | a movement takes the callsign of the newest sighting, even if it has none | if it has none, take the other sighting's |
| 2 | **Longer bridge** | ground ↔ air with at most 120 s between the sightings | at most **10 min** |
| 3 | **Remember aircraft across failed polls** | a failed poll ends the window and the detector forgets every aircraft | the window still ends and pending arrivals are still dropped, but each aircraft's last sighting is kept (for 15 min, as now), so change 2 also works across a failed poll |

**Unchanged:** a bridged movement is labelled inferred ("estimated"), attributed at the ground sighting, with `time_from`/`time_to` spanning the whole gap. "Observed" still needs consecutive polls in one window. The first-seen departure and absent-arrival rules, the 10-minute duplicate rule and the go-around block stay as they are.

**Why bridging is safe:** a plane seen on the ground at this airport and later in the air has taken off from it, and the reverse means it landed. Only the time is uncertain, and the time range shows that.

## Evidence
Board hours at KSFO and KDFW, already examined, so this is a check of the effect and not a validation (D-018 ended board validation). Board matching here ignores aircraft types, so figures differ slightly from the write-up.

| Rules | KDFW found | KDFW unmatched | KSFO found | KSFO unmatched |
|---|---|---|---|---|
| Current | 332 of 383 (86.7%) | 21 of 344 | 144 of 171 (84.2%) | 9 of 154 |
| 1 + 2 | 340 (88.8%) | 24 of 353 | 144 (84.2%) | 9 of 154 |
| **1 + 2 + 3** | **367 (95.8%)** | 27 of 380 | **156 (91.2%)** | 11 of 168 |

- **Why change 3 matters:** at KSFO, provider timeouts came in runs of 4–8 polls (for example 23:08–23:12 UTC on 12-21), exactly while planes took off. Each run ended the window and wiped the detector's memory, so a plane seen on the ground before and in the air after gave nothing.
- **Why change 1 matters:** example AA2301 at KDFW, last seen in the air at 23:19:01 and on the ground at 23:25:31. With a 10-minute bridge the landing is detected, but the ground sighting had no callsign, so the movement had none.
- **Unmatched rise** (KDFW 21 → 27, KSFO 9 → 11): not checked. Before, unmatched detections were mostly flights the boards don't list, or long taxis to the gate.

Recordings without a board (inferred movements, current → all three changes): KJFK 10 → 35, VHHH 50 → 124, RKSI 78 → 95, RCTP 26 → 31, ENGM 18 → 28. Observed movements don't change.

## Risks
- **Times are wider:** a bridged movement's time can span up to 10 minutes, and can fall in time the page says wasn't watched. The watched-times note would say that estimated movements can span gaps.
- **A bad ground flag** (an airborne plane reported on the ground) could create a false movement. It would need a ground sighting within 4 nm of this airport, and no such case was seen; a test would cover it.
- **Memory across failed polls** keeps at most 15 minutes of last sightings, as now. A long outage still ends with every aircraft forgotten.
- **Touch-and-go and circuits:** a plane can land and take off again within 10 minutes. Each is a real movement, counted once per 10 minutes, as now.

## If approved
Tests first (including the cases above), a design critique and a Codex review. Recordings are replayed to compare before and after. No new recording.

---
Aircraft position data from [adsb.lol](https://adsb.lol), © adsb.lol contributors, licensed under the [Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Figures and callsigns in this note are derived from it and are shared under the same licence.
