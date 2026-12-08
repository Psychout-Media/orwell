# 0025 - The premiere: one order, one pacer per beat

> **Status:** Accepted. The order is confirmed, with beats 3 and 8 changed and both open questions
> answered (Ryne, 2026-12-06, ORW-1524). **Supersedes** the premiere order in: the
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

- **2026-12-06 (Ryne, ORW-1524):** "I think this order is correct." Nobody is held in the living room:
  "most people would stay kind of in the open air area ... Maybe small pockets would form as like the
  crowd gets pretty big". "Why don't we have the bedrooms be locked until after the champagne circle?"
  Entrances are "a production timing thing ... one person come in every 10 minutes or so". "I don't
  think the host should ever wait for the player."

## Premiere order

Newest ruling wins on each beat. The sequence, who releases it, who voices it:

| # | Beat | Newest ruling | Released by (the engine) | Voiced by |
|---|---|---|---|---|
| 1 | **Houseguests already inside** when the player walks in (those before the player's slot in a seeded order of 16) | 11-04 | the engine, at season start; each is a recorded arrival | the narrator, as the room the player enters |
| 2 | **Entrances**, one at a time, each a first-impression moment; the player's own entrance comes with their first message and is staged from their point of view (the room turns) | 11-04; 11-28 ORW-1140; 12-06 ORW-1524 | the engine, on game time: one every 10 game minutes (`PREMIERE_ARRIVAL_EVERY_MINUTES`) until 16 of 16 | the narrator, in the turn the engine releases it |
| 3 | **The common area fills**: nobody is held in one room. Arrivals settle in the living room, kitchen and dining room, and pockets form as the crowd grows; nobody is re-rolled between messages. The bedrooms are locked | 12-06 ORW-1524 (replaces the 12-01 living-room hold of ORW-1221) | the engine (stable placement) | the narrator |
| 4 | **The tour**: the player walks the house freely from their entrance (bedrooms excepted) and gets a room card on first entry; once everyone is in, a few drift further off | 11-18 (0206); 12-06 ORW-1524 | the engine (`houseTour`) | the narrator, from the engine's placements |
| 5 | **The circle is called** (meet-the-cast, official introductions) | 11-18 ORW-653; 12-06 ORW-1524 | the engine, 30 game minutes after the last arrival (`PREMIERE_CIRCLE_AFTER_LAST_MINUTES`), never on a ready cue | the host, then the narrator |
| 6 | **The toast: one speaker per turn**, that houseguest's toast from public facts plus two or three reactions; any player message moves it on by one speaker; "keep going" gives two or three, never the whole circle; each houseguest toasts exactly once; the player's slot is a real stop that waits for their toast or a clear pass | 11-28 ORW-1131 (approved), ORW-1129, ORW-1130 | the engine releases the speaker | the narrator; the player authors their own toast |
| 7 | **The host closes the circle and opens the bedrooms**, a committed beat | 11-28 ORW-1132 | the engine | the host, voiced before anyone leaves |
| 8 | **The bed rush**: the bedroom doors are **locked** until the host opens them, so nobody (the player included) enters a bedroom or claims a bed in beats 1 to 7; opening them is the in-world reason everyone races at once. A player who tries finds a locked door | 11-28 ORW-1134 (supersedes the walk-in claim of ORW-466), 0201; 12-06 ORW-1524 | the engine (`bedRush` heats) | the narrator, from who reached which room |
| 9 | **The first morning**, then the first HOH. No message-count hold after the circle; the engine clock (ADR 0024) and the day schedule own the 48-message morning; production releases follow game time | 11-04; ADR 0023 | the clock and `daySchedule` | the narrator |

Pacing authority throughout: the engine decides when each beat is released, the narrator voices
what the engine released and never invents an arrival, a speaker or a bed, and the player's
messages cost the flat step of ADR 0024. A premiere message costs one step like any other. Arrivals
and the call to the circle are read off game minutes only: not message counts, a lull, "next" or a
ready cue. Production, the host and the houseguests act independently of the player; the one thing
that waits for the player is the player's own toast.

## What each older document still says that is no longer right

- 0102 order (mingle, circle, mingle, first HOH): the opening mingle is the entrances and the tour;
  the second mingle is the bed rush and the first morning. The circle is one beat, after the tour.
- Entrances document: toast batch of two is replaced by one speaker per turn; "toast ends, then the
  schedule" is replaced by beats 7 and 8; the bed claims on walk-in are gone.
- 0206: the whole-house hold lifting when the player walks in is replaced by beat 3 (nobody is held; the common
  area fills).

## Answered by the product owner (2026-12-06)

1. **What releases the next entrance?** Production timing: about one every 10 game minutes over a few
   hours, never gated on the player's messages.
2. **Does the circle wait for the player?** No. The host calls it on production timing.

Built choices, not rulings: the 30-minute gap before the circle; the crowd spills into the next open
room every four arrivals; the call still waits, at most twice, for an arrival no reply has shown
(ORW-1140), which is the narrator's debt and not the player's cue. A headless driver (no player
messages, so no play clock) keeps one release per advance.
