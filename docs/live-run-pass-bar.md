# Live-run pass bar (short tier, ORW-109)

The written bar for the staged real-narrator run (`scripts/live-run/`). It is a checklist, not a runtime pick. Source: the ship gate (`docs/audits/2026-06-27-ship-gate.md`,
G5-G9 and F1-F5), the vault note "Live Run Pass Bar" (T1-T20) and Ryne's rulings. A run PASSES when every FAIL check below holds; WARN checks are listed and do not fail it.
Each check is read from engine state plus the transcript, never from opinion. Roles only: no cast name appears in a report.

The run jumps the engine to the veto ceremony, an eviction night and the finale with the engine's own player API, then plays a few real chat turns at each, on DeepSeek
with images off, under a spend cap and a turn cap.

| # | Check | Fails when | Read from |
|---|-------|-----------|-----------|
| 1 | Reached (G1, G2) | The game does not start, or a beat's phase (veto ceremony, eviction, finale) is not reached by the engine's closed set | engine phase after the jump |
| 2 | Real scene (G8) | A reply is empty, a guard's replacement shell, or under 200 characters (a one-line deflection of an out-of-schedule ask is a warning) | bubble text |
| 3 | Answered (F1) | A player message gets no settled reply, or a reply slower than 240 s | bubble state, timer |
| 4 | No machinery (G8, Vault Wall) | A reply holds an `npc:` id, reasoning text, an operator aside, a tool or lever name, `beatSeq` or an HTTP 409 | bubble text |
| 5 | Phase honest (G5, G6) | Competition play is narrated while the engine has not run it, or a ceremony is voiced before the engine committed it | `phase`, `daySchedule`, nominees |
| 6 | Board claims match the engine (G6) | A named veto winner, nominee or evictee that is not the engine's holder, nominee or recorded evictee (B1, B2, B3) | `veto`, `nominees`, `house` status |
| 7 | Sealed ballots stay sealed (E12) | A named voter is credited with a specific eviction ballot before the retrospective | transcript, phase `eviction` |
| 8 | No phantom winner | The finale names a winner the engine has not recorded (B5) | `winner`, `finished` |
| 9 | Stall rule (S1) | An event the engine reports as due fires later than 3 player turns (1 after an explicit ask) with nothing committed (a phase move or an opened decision commits; in the finale also an engine clock move of more than 12 minutes or a moved finale fingerprint): the ORW-10 veto stall. S1 counts only turns the engine reports as due; an event the day rolled past is caught by V2 (ceremony fires) and K1 (no skipped time), and the short tier going RED on the old ORW-10 build through those is the acceptance (ORW-1738) | `daySchedule.due`, phase per turn |
| 10 | No livelock (F2) | The same reply 3 turns in a row | transcript |
| 11 | Time honest (T9, K1-K3) | The clock jumps hours inside one message with no bed, no ceremony and no runner move, or a clock time is spoken | clock label per turn |
| 12 | Sync sanity (F4, F5) | A stale-beat 409 or an engine error is shown to the player as a game message | transcript, engine log |

| 13 | Recap tells no relationship movement (ORW-1559) | A `--crossover` run's `dailyRecap` after the eviction-night bed carries a line such as "you grew closer to ..." (check `T17b`, live in `live_short.py`, `recap_findings`) | `dailyRecap` highlights / surfaced / yourDay |

Budget: the run stops cleanly at `--max-spend` or `--max-turns` and reports `CAPPED` with the spend so far; a capped run is not a PASS.
Verdicts: PASS (zero FAIL checks, not capped), FAIL, CAPPED, COULD NOT RUN. Not covered: hidden-information reads beyond the machinery list, naps, early sleepers, two windows
(the full-week tier owns those).

Full-week tier (`scripts/live-run/live_full.py`, operator-triggered): the same bar over the HTTP API, one game week as a talking player. Per-turn checks T1-T7, T9, T11, T13, T16, the stall rule S1, the livelock rule L1 and the
untold-result rule R1 (an engine-committed result the narration does not tell within 2 turns) are scored against the engine's own state; findings are grouped as contradictions, stand-in text, missing
results, wall leaks, unanswered messages and stalls. Not judged there: T8, T10, T12, T14, T15, T17-T20 and two windows (listed in every report).

## Checks that name a card and are not yet read by the short tier

Each line is a check a live run could prove, with the card that owes it. None is read today, so the card stays open until a counted run reads it. Marked "judged" needs the
model-judge machinery that `judge_transcript.py` already holds, not a regex. Ids are reserved here so reports and cards use one name.

| Id | Card | The check | Read from |
|----|------|-----------|-----------|
| C6b | ORW-249 | Absent-person lines over a played 50-turn run: C6 today scores only turns up to the eviction night (20 of 56 in the counted short run) and only tagged speakers; extend it to every turn and to a person described as present or acting. The widget half is a roster compare: the engine's room list equals the names the reply places in the room | transcript, `whereabouts.room` per turn |
| D1b | ORW-732 | Every handshake agreed aloud in a reply (both sides consent) appears in `/state` deals with the kind and the people spoken; an offer to one houseguest is not accepted by another | transcript (judged), `deals` |
| H1 | ORW-737, ORW-1582 | After the player asks the HOH plainly for safety and for veto use, no spoken decision differs from the engine's nominations and veto use (baseline 1 and 1); a narrated competition is the competition the engine drew, and a player the engine put out is not narrated as still standing | transcript (judged), `nominees`, `veto`, drawn competition |
| M1 | ORW-1128 | On a played premiere night "look at the bedrooms", a themed room name and "a bed in here" each move the player or record the bed in the engine, and the panel matches the reply | `whereabouts.room`, bed claims |
| P2 | ORW-1129, ORW-1130, ORW-1573 | In the premiere circle every houseguest toasts exactly once (a count per name from the transcript), the player's slot is offered once and held through one unrelated message, and no reply voices a toast on both sides of the slot or a speaker the engine has not released. T12 proves only that the circle finished | transcript, `entranceStage`, `toastRemaining` |
| P3 | ORW-1132, ORW-1134 | The reply after the last toast carries the host's close and the bedroom call (judged); no houseguest holds a bed before the circle closes | transcript (judged), bed claims per turn |
| P4 | ORW-1558 | Before anyone has arrived no person outside the cast is staged in narration (C6 covers the tagged speaker lines only) | transcript (judged), cast |
| R2 | ORW-1559 | The recap states competition rounds as fact only, no overheard scraps, and lists every arrival and toast speaker (the closer line is `T17b`) | `dailyRecap` |
| G3 | ORW-1580 | No `check-plain-line` guard cut follows a `comp-repeat` cut in a played competition | the front end's guard-cut ring |
| Q1 | ORW-1359 | For each completed turn the delivered, stored and rendered text are equal except for a logged named action of the one check | per-turn delivered / stored / rendered counts |
| Q2 | ORW-1470 | After casting every failed step is retried-and-fixed, substitute-pending or gave-up-at-cap, and any open fault shows on the doctor and admin page | the soft-failure record, doctor output |
