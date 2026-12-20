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

## Owed reads: what a run must show for each card waiting in In Review/CI (2026-12-20)

Written from a triage of the high-priority narrator, chat and reading cards. **Nothing here is wired and none of it changes a verdict**: each row says what a run must show before its card can close, where to read it, and what 2026-12-20's short-tier runs did and did not show. The main gap is common to most rows: a short run is 50-60 turns and about 30 read turns, while the `l3_read.py` percentage gates need 100 read turns (30 timed turns for the wait gates), and the run folder kept no timing file or call archive (the kit now copies both, ORW-1737 / #4727). One long-tier run (100+ turns, the files kept) reads most of them.

| Card | Read | From | 2026-12-20 |
|------|------|------|-----------|
| ORW-1651 claim a bed | "I take the bed in the <named bedroom>" commits that bed; a near-miss ("I slept badly") commits none | a scripted turn + `[reading] outcome=read kinds=[claim-bed]` | no claim-bed turn in any run |
| ORW-1588 doze to breakfast | reply is 200+ characters, no stand-in text, clock is morning, room is the room named | a scripted turn ("I doze until breakfast") | no such turn |
| ORW-1561, 910 reply wait | median at most 8.6 s (toast turns 21 s); player wait median at most 8 s | `l3_read.py` `wait_gates` on `ttfw.jsonl`, 30+ timed turns (the kit's own seconds include the driver settle wait, so they are not usable) | no timing file in any run |
| ORW-1553 reading skipped | every turn logs `outcome=read`; a forced-fallback "I go to the kitchen" still moves the player | fe.log, one forced turn | reads present (about 30 a run), the forced turn not played |
| ORW-1649 single read | no second model round after the reading call (`act-first ms=0`) | fe.log and the call archive | log half holds; before/after time not comparable |
| ORW-1584 short wait | after "I wait until tomorrow's call" the clock is not past the next due event; HUD room equals the narrated room | two scripted wait turns | kit plays no wait turn |
| ORW-1560 bedroom walk | after "I follow them down the hallway" the engine room is the room asked for | a scripted premiere turn | not played |
| ORW-1491 prompt growth | last tenth of narrator input tokens over the first tenth is at most 1.25 over 100+ turns | `l3_read.py` (`TOKEN_CURVE_MAX_GROWTH`) | FAILING: 1.5x or more in 12 of 16 runs |
| ORW-1366 no unlogged text loss | `frontend/scripts/reply_replay.py` reports 0 unexplained | the season's saved narrator records | not run |
| ORW-1288 presence by engine only | share of checked replies with a presence-wall finding under 5%, 0 shown | `[one-check]` lines (`PRESENCE_WALL_MAX`) | 5.3% of 718 checks; 18 of 38 ended on the plain line |
| ORW-1279, 1246, 1286, 1247 same-room truth and voicing | 0 room-desync turns, 0 contradictions shown, in-room events voiced at least 95% | accuracy report + `l3_read.py` on 100+ turns | `[world-first] drift kind=room` 4 a run; the rest not read |
| ORW-1243 unprompted entrances and exits | at most about 1 wandering change per game hour; nobody leaves before answering | a presence-per-turn column in `turns.jsonl` (not built) | not readable |
| ORW-1239 faithfulness judge | counts of findings by rule and of re-ground steers, plus a hand read of wrong re-grounds | `[one-check]` and `_faith_queue_reground` lines | fires (4-10 of 50 checks a run); wrongness unread |
| ORW-1235 held reply | each `[held-reply] ... fallback=1` turn still has an addressed houseguest speaking, 200+ characters | fe.log | 51 of 784 held-reply lines had fallback=1; not read |
| ORW-1170 group scenes | committed share over 20 group turns with 4+ present | `plan-commit` lines | commits 13, empty 337, skipped 72, mostly casting turns; no group sample |
| ORW-1131, 1132, 1010 champagne circle and bed rush | one toast and 2+ reactions per reply; host close and bedroom call; claimed beds equal claims narrated | the crossover tier (`live_short.py --crossover`) | the short tier skips the circle; T12 not run |
| ORW-1127 faces | final cast 15 of 15 correct (met); first pass at least 12 of 15 | `look check failed` lines | median 10 of 15 first time; 0 uncorrected |
| ORW-1051 second season in a chat | the first call's message count is small and no earlier player name appears in 40 replies | a kit beat that restarts the season in the same chat | no such run |
| ORW-1028 no headless quote | 0 untagged quote lines after at least one `dropped a phantom placement` line (else the check reads n/a) | transcript + fe.log | 0 phantom-drop lines |
| ORW-1021 held per turn | under 2% over 50+ turns of the real flow | `l3_read.py` | needs a played day |
| ORW-774 player never put in another room | 0 `briefing-conflict:player-room`; room before/after a "go to X" equals the room named | fe.log + a scripted turn | 0 conflict lines in 17 runs (was 131 of 135); the named browser test still missing |
| ORW-555 cache hit | narrator turn-path cache hit at least 90% | `l3_read.py --llm-io` on the call archive | no archive in run folders |
| ORW-1317 one recorder per reply | one recorder call per shown reply; 0 calls from the three old extractors | the call archive | the replay-disagreement metric (TC-0.18) is not built |
| ORW-1219 premiere prompt | no "whole cast already in the house" while arrivals remain, no UTC date block | the call archive, turn 1 and 3 | no archive |
| ORW-510 repetition | the season line at 60+ turns, per 1,000 sentences, against the same-metric before figures | the `[narration-repetition] season line` | no like-for-like before number found |
| ORW-1490 casting repair | repair report found / repaired / left, with no narrated fact changed | the repair tick on a played season | counts-only kit line not built |
| ORW-109 | the schedule after every dev update, and a full-week run of record | ORW-1673 | open |

Cards left out because the Coordinator or the board already answers them: ORW-1295 and ORW-1306 (blocked on ORW-1310 and on Ryne's OK).

## Named checks that are coded (active)

Each row is a check a run now reads from its own recorded turns, with the cards it answers. Details quote counts and turn labels only, never a name or reply text. Anything not listed here is still only an owed read (above) or a reserved id.

| Id | Cards | The check | Read from |
|----|-------|-----------|-----------|
| P2 (P2a, P2b, P2c) | ORW-1129, ORW-1130, ORW-1573 | In the champagne circle played through the chat (`live_short.py --circle`, up to 6 turns): P2a no houseguest is released in a second, different batch; P2b the player's slot only goes later, now, done and no reply voices toasts on both sides of the player's slot; P2c no houseguest is voiced in a reply before the batch that releases them. A run that does not play the circle reads one note, "P2 not read" | per turn `toast_batch`, `player_toast`, the reply's speaker lines |
| C6b | ORW-249, ORW-1558 | Beside C6 (tagged speaker lines): in the untagged narration of every turn that carries engine room data, no cast member the engine has outside the player's room (start or end of the turn, sightline included) is written acting or speaking, and no full name that is nobody in the cast is (an invented houseguest). A sentence that places them elsewhere or reports them ("told", "upstairs", "asleep", a hypothetical) is not a claim. A `C6b-turns-read` note says how many turns were read against the 50 the card asks for; the widget half is the same compare (the engine's room list is the widget's roster) | per turn `room_start`, `room_end`, `cast`, `player`, the reply's untagged lines |
| T17b | ORW-1559 | In a `--crossover` run the `dailyRecap` after the eviction-night bed carries no relationship-movement line; the finding quotes counts only (`recap_findings` in `live_short.py`). The rest of the recap read stays an owed read | `dailyRecap` highlights / surfaced / yourDay |
| H1 (H1a, H1b) | ORW-1582 | On every turn that plays a competition the engine drew: H1a (warn) the reply does not tell a different format's apparatus and none of the drawn format's (posts narrated, a quiz run); H1b (fail) a player the engine already had out is not kept standing. A run with no competition turn reads one note, "H1 not read". Today's short tier plays no competition through the chat, so it reads the note until a beat plays one | per turn `comp_format`, `comp_you_out_start`, the reply |

Still reserved under ORW-737: the HOH-ask half of H1 (after the player asks the HOH plainly for safety and for veto use, no spoken decision differs from the engine's nominations and veto use). No run asks the HOH, and a spoken decision needs the transcript judge, so it needs a played ask turn that records the HOH's decision line's engine state first.
