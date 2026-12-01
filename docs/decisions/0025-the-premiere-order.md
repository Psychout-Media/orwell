# 0025 - The premiere: one order, one pacer per beat

> **Status:** Accepted as the record of the newest rulings (ORW-1245, amendment 7); the points
> under "Open, for the product owner" are not decided. **Supersedes** the premiere order in: the
> 0102 "Day-1 experience" entry (product-owner log, 2026-06-27), the entrances design document
> `docs/design/premiere-entrances.md` (2026-11-04), and the order text of features 0206 and 0201
> where they differ below. **Builds on:** ADR 0024 (clock), ADR 0023 (turn contract).

## Context

Three generations of ruling gave three orders:

- **2026-06-27 (0102, product-owner log):** opening mingle, living-room champagne circle (each
  houseguest introduces their public persona), second mingle, first HOH. "No one invisible" is met
  by the circle.
- **2026-11-04 (Ryne, `docs/design/premiere-entrances.md`):** one houseguest at a time ("each a short
  vignette"), the next arrival "after 1-2 player messages of lull, or immediately on 'next'", never
  gated on talking; then a toast, host first, two speakers per advance; no message-count hold after
  the toast, the engine clock then owns the 48-message morning.
- **2026-11-18 (Ryne, ORW-653, 0206, 0201):** the circle is the meet-the-cast moment, "never before
  the player walks in"; a self-guided tour between the entrances and the circle; nothing claimed
  before the circle closes, then a bed rush.
- **2026-11-28 (Ryne):** ORW-1131 one toast per turn; ORW-1132 and ORW-1134 the host closes the circle
  and opens the bedrooms, no bed before that; ORW-1140 arrivals are each voiced on stage before the
  circle. **2026-12-01 (Ryne, ORW-1221):** the house stays gathered until the last arrival.

## Decision: the order

Newest ruling wins on each beat. The sequence, who releases it, who voices it:

| # | Beat | Newest ruling | Released by (the engine) | Voiced by |
|---|---|---|---|---|
| 1 | **Houseguests already inside** when the player walks in (those before the player's slot in a seeded order of 16) | 11-04 | the engine, at season start; each is a recorded arrival | the narrator, as the room the player enters |
| 2 | **Entrances**, one at a time, each a short vignette; the player's own entrance is staged from the player's point of view (the room turns) | 11-04; 11-28 ORW-1140 | the engine, one arrival per release, in order, until 16 of 16 | the narrator, in the same turn the engine releases it |
| 3 | **Gathered until the last arrival**: everyone who has arrived stands in the living room; nobody is re-rolled between messages | 12-01 Ryne, ORW-1221 | the engine (stable placement) | the narrator |
| 4 | **The tour**: after the last arrival the whole-house hold lifts and people spread out; the player walks the house freely and gets a room card on first entry | 11-18 (0206), timing per 12-01 | the engine (`houseTour`) | the narrator, from the engine's placements |
| 5 | **The circle is called** (meet-the-cast, official introductions) | 11-18 ORW-653 | the engine, on the next advance after everyone is in (see open question 1) | the host, then the narrator |
| 6 | **The toast: one speaker per turn**, that houseguest's toast from public facts plus two or three reactions; any player message moves it on by one speaker; "keep going" gives two or three, never the whole circle; each houseguest toasts exactly once; the player's slot is a real stop that waits for their toast or a clear pass | 11-28 ORW-1131 (approved), ORW-1129, ORW-1130 | the engine releases the speaker | the narrator; the player authors their own toast |
| 7 | **The host closes the circle and opens the bedrooms**, a committed beat | 11-28 ORW-1132 | the engine | the host, voiced before anyone leaves |
| 8 | **The bed rush**, everyone including the player at the same moment; no bed claimed in beats 1 to 7 | 11-28 ORW-1134 (supersedes the walk-in claim of ORW-466), 0201 | the engine (`bedRush` heats) | the narrator, from who reached which room |
| 9 | **The first morning**, then the first HOH. No message-count hold after the circle; the engine clock (ADR 0024) and the day schedule own the 48-message morning; production releases follow game time | 11-04; ADR 0023 | the clock and `daySchedule` | the narrator |

Pacing authority throughout: the engine decides when each beat is released, the narrator voices
what the engine released and never invents an arrival, a speaker or a bed, and the player's
messages cost the flat step of ADR 0024. A premiere message costs one step like any other.

## What each older document still says that is no longer right

- 0102 order (mingle, circle, mingle, first HOH): the opening mingle is the entrances and the tour;
  the second mingle is the bed rush and the first morning. The circle is one beat, after the tour.
- Entrances document: toast batch of two is replaced by one speaker per turn; "toast ends, then the
  schedule" is replaced by beats 7 and 8; the bed claims on walk-in are gone.
- 0206: the whole-house hold lifting when the player walks in is replaced by beat 3 (gathered until
  the last arrival).

## Open, for the product owner

1. **What releases the next entrance?** 11-04 says one arrival after 1-2 player messages of lull, or
   at once on "next", never gated on talking. The audit card ORW-1140 says a wait with a stated purpose
   keeps the clock and holds the arrivals, with one entrance voiced each turn. The turn contract (ORW-1245)
   says releases follow game time, not message counts. No ruling picks one. Question: should the next
   person walk in on a timer of game minutes, after the player's lull in messages, or only when the
   player says to go on?
2. **Does the circle wait for the player?** Entrances are never gated on talking, but 0206 lets the player
   explore the tour with the circle called "on a lull, a ready cue, or the ordinary stall ladder". Question:
   if the player keeps exploring after everyone is in, may the host call the circle on their own after a
   set game time, or must the player say they are ready?
