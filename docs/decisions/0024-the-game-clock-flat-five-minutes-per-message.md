# 0024 - The game clock: a flat five minutes per player message

> **Status:** Accepted. Product-owner ruling of 2026-11-04 ("P4c", Ryne), re-affirmed by the
> owners on 2026-12-01 (ORW-1245, turn contract, principle 10 and amendment 5). Until this
> record the ruling existed only as a code comment. **Supersedes:** the "felt minutes" text of
> feature 0066 (Extensions 5 and 6, and the conversation-duration paragraph of its section 10).
> **Builds on:** ADR 0006 (in-game time and the sleep economy).

## Context

The clock has been re-specified three times:

1. ADR 0006 and feature 0066 (June 2026): the clock moves by substantive beats (about 3 hours each)
   and by lingering turns, each sized as a "felt duration" the narrator proposes (`feltMinutes`),
   bounded to a conversation-type range (passing about 0.5h, casual about 1h, game about 1.5h,
   summit about 2h), later grouped by scene (0066 Extension 6, owner ruling 2026-07-12).
2. The ruling of 2026-11-04, below.
3. In played games a premiere release added a further step on top of the message step; the
   playtest measured 14 minutes a message (ORW-705, 2026-11-19). That extra step was removed.

The audit of 2026-12-01 (ORW-1237, ORW-1245) found the ruling in force in code but nowhere in the
docs, while 0066 still told readers the narrator sizes how long a conversation took.

## Decision

**The ruling (Ryne, 2026-11-04, `src/engine/sleepConstants.ts`, comment on `MINUTES_PER_MESSAGE`):**
"the clock ticks per MESSAGE, continuously, so production and NPCs can interrupt mid-conversation
and 3 messages are never hours." The same comment: "Cost depends ONLY on message count: nothing
bills by conversation kind or by the narrator's proposed `feltMinutes`."

1. **Every player message costs `MINUTES_PER_MESSAGE` = 5 in-game minutes**, flat. That is about
   48 ordinary messages from the 8am wake to the afternoon (derived as `MESSAGES_PER_MORNING`).
   It is the single constant to tune.
2. **Nothing bills a message by what kind of conversation it belongs to**, and the narrator's
   proposed felt duration no longer moves the clock. Passing, casual, strategy and summit talk
   emerge from how many messages they run, not from a label.
3. **Three messages are never hours.** No path may charge a message more than the flat step. In a
   played game a premiere release (entrance, toast) costs exactly one message step too (ORW-705,
   feature 0066 amendment of 2026-11-19).
4. **What else costs time is by engine rule, not by message count**, and is unchanged: walking
   between rooms and other actions the engine charges, activities (the daytime nap, 0.5 to 3 hours;
   "hang out until X", up to 8 beats of 15 to 30 minutes, clamped to the next event), scheduled events
   (a competition about 3 hours, a ceremony about 1 hour, an eviction about 2 hours, per the product-owner
   log of 2026-11-01), and sleep (an 8 hour need against the 8am wake). The values live in
   `src/engine/sleepConstants.ts` and the engine modules that own each action.
   **Walking (Ryne, 2026-12-06):** 2 game minutes per room walked through (`WALK_MINUTES_PER_ROOM` = 2),
   on top of the message step; houseguests' walks cost the same. The player's own moves (a search leg and
   the walk to a nap included) move the clock and count in the turn's `minutes`. A houseguest the player
   calls from across the house arrives only once the walk's minutes have passed. A production gather and
   the walk to the night's sleep are inside the event's and the sleep's own time.
5. **The reason is interruption.** A clock that ticks continuously lets production and houseguests
   break into a conversation at the moment their own schedule says so. The turn contract
   (ADR 0023, proposed, awaiting the owners' confirmation) adds that houseguests' rooms and
   production's releases should be keyed to game time and events, never to the message counter. (The
   defect of 2026-12-01 was releases keyed to the counter, not the tick itself.)
6. **Lingering is still play.** Nothing force-marches a lingering player (ADR 0003, ADR 0006): the
   clock thins the room, never cuts a scene, and the player owns their bedtime.

## Re-affirmation

On 2026-12-01 the owners restated it as principle 10 of the turn contract (ADR 0023, ORW-1245):
"What the player does costs game time (ruled); the existing clock ruling stands (Ryne, 2026-11-04,
'P4c': the clock ticks a flat 5 minutes per message, so three messages are never hours)." The audit
lead's open question "keep the flat 5 minutes or bill actions by kind" is therefore answered: keep
the flat step; engine-ruled costs in point 4 stay as they are.

## What this supersedes

Feature 0066: Extension 5 (the narrator sizes each scene's felt minutes), Extension 6 (the scene
is the unit of time, capped accumulation), and the "Conversation durations (LOOSE)" paragraph of
its section 10. They are history. Their other content (sleep, wake, bedtime, event durations,
weekly cadence, the 24 hour model) stands.

## Consequences

- Docs and prompts must not tell the narrator it sizes how long a talk took.
- A test or change that bills a message by kind, or adds a hidden step, contradicts this record.
- Related: ADR 0006, feature 0066, `hang-out-until` design, ORW-705, ORW-1236, ORW-1245.
