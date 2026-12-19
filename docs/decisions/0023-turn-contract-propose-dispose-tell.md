# 0023 — The turn contract: propose, dispose, tell

> **Status:** **Accepted (2026-12-03, Ryne).** Version 3 (2026-12-01) as proposed in #3566, accepted on Ryne's confirmation alone ("Why does Kevin need the yes", 2026-12-03); carries the owners' eight answers of that session (the eighth is "hold until checked"), the audit lead's determinations on the requirements questions, and the round 2 additions, plus Ryne's 2026-12-03 amendment (principle 13 below), and is reconciled with the earlier rulings found in the records.
> **Source:** Determinations by the audit lead on 2026-12-01, made at the product owner's
> instruction from the owners' principles of that session, the alignment audit (ORW-1237) and its
> measurements. A second product owner was present and gave the rulings marked (product owner 2).
> Accepted on 2026-12-03 on Ryne's confirmation (he lifted the need for a second confirmation).
> **Cards:** ORW-1245 (the contract), ORW-1246 to ORW-1252 (the seven steps of work); round 2 cards ORW-1257, ORW-1258, ORW-1259.
> **Related records:** 0024 (the clock) and 0025 (the premiere order), on pull request #3567, now write out the clock and the premiere order that this record's amendments 5 and 7 call for.
> **Amends:** ADR 0009 (owner ruling 1, and the D3 remedy order), plus the six further amendments listed under Relation to earlier decisions. **Keeps:** ADR 0005, ADR 0003.

## The owners' principles (their words, 2026-12-01)
1. "Absolute perfect accuracy in terms of facts and data and continuity is critical to quality for this game."
2. "Most things should be limited by the game engine in some way."
3. "This is an open world video game. Big Brother sim ... it needs to feel real." It must be "even more dynamic".
4. The engine is the authority on who is where; the narrator may bring in a houseguest the player calls for, if that houseguest is free.
5. The house is fully live: even the houseguest the player is talking to can be pulled away.
6. Engine-driven movement must protect all four of: routines and personality, off-screen scheming, scarcity, show pacing (product owner 2).
7. The narrator is the best mind for deciding within the engine's guardrails; the aim is a 50/50 "left brain, right brain" relationship, without piles of redundancy.
8. Split by stakes (ruled): the engine decides anything that touches the game (deals, votes, alliances, loyalty, secrets, where people are); the narrator decides everything social that does not (banter, jokes, small disagreements, who tells a story), and the engine only records it.
9. When a reply gets a game fact wrong, the player waits for a clean rewrite; they never see a hole, a stitched reply or a contradiction (ruled). **Hold until checked (owner ruling, 2026-12-01, the eighth answer of that session):** nothing of a reply appears until it has passed the check; the reply arrives whole, later (about 10 to 15 seconds after sending instead of first words at about 7). The player never sees text that is then replaced.
10. What the player does costs game time (ruled); the existing clock ruling stands (second product owner, 2026-11-04, "P4c": the clock ticks a flat 5 minutes per message, so three messages are never hours).
11. Houseguests come to the player on their own "like a real house": whenever they have a reason, several times a game day (ruled). The engine decides who and why (already ruled in the product-owner log).
12. The player can sense the off-screen game through visible traces, and houseguests who like them or want something sometimes tell them what they saw or heard, true or false ("traces plus tip-offs", ruled). Secrets themselves never leak.
13. **A houseguest in a conversation with the player stays (Ryne, 2026-12-03 amendment; the narrow, stricter form of principle 5):**
    a. a houseguest in an active conversation with the player is held in place;
    b. they leave only for a strong reason: a production call, a ceremony, or a personal reason that outweighs the talk; never routine drift (routine movement, wander and the presence tick do not take them out of the room mid-talk);
    c. every departure is voiced in the same reply, with a visible exit and a reason;
    d. the season report counts mid-talk departures, with a target of 100% voiced.

## The owners' eighth answer: hold until checked (2026-12-01)
Asked whether the player should see words as they are written or wait for a checked reply, the owners ruled **hold until checked**. Nothing of a reply appears until it has passed the one check of step 5; it arrives whole, about 10 to 15 seconds after sending. This is principle 9 and step 5, and it replaces the earlier timing measure (first words at about 7 seconds) with time to the whole checked reply. The acceptance criteria for the one check are written for this ruling.

## The contract: propose, dispose, tell
Each player message is handled in five steps, in this order, and no step goes back.

**1. World first.** The engine advances the house BEFORE anything is written. The clock keeps its ruled pace (5 minutes per message, plus what the engine charges for walking, activities and sleep). Where people are, and what production releases on a schedule (arrivals, the off-screen tick, holds), follow game time and events, never a count of messages. That rule is for the background world and schedule holds only: an interactive ceremony the owners ruled turn by turn (the champagne circle, one speaker per player message; premiere entrances, one entrance voiced per turn) stays turn by turn. Everything the player could perceive this turn is handed to the narrator this turn: who is here, who arrives and why, who leaves and how, what is going on in view and in earshot, what each present houseguest is doing by routine. Each item carries a public cue the narrator can play; the hidden reason stays in the engine.

**2. One reading of the player, by tool call.** The narrator model's first act each turn is required tool calls (a product owner, 2026-11-26: "I want us to use tool calling"): it reads the message with the scene in view and proposes, in structured form: what the player is doing (move, talk, pitch, promise, ask, search, call someone over, anything else in their own words), to whom, and what the houseguests addressed would naturally be pressed to answer. This is the narrator side's judgement: interpretation is open and a model is the right reader. Because the calls are required and come before any prose, the story can no longer forget them. This extends the planner, and replaces the pattern gates, optional tool calls made mid-prose and the after-the-fact extraction of closed facts.

**3. The engine disposes.** The engine checks every proposal against its rules and hidden state and returns outcomes: the move happens or is refused; the houseguest called over comes, or does not (the player is told only what they could see or hear for themselves: the player is not omniscient, ruled 2026-11-15); the deal is accepted, declined or stalled; the answer is honest or a lie; what it costs in game time. By the split-by-stakes ruling, substance that touches the game belongs to the engine: a houseguest cannot be talked into a deal, a vote, an alliance or a betrayal their hidden state would refuse. What does not touch the game (how a joke lands, a small disagreement, who tells the story) is the narrator's to decide, and the engine records it. An action that fits no rule is still recorded in the player's own words with a bounded consequence; it is never dropped.

**4. The narrator tells.** The narrator writes the scene from the outcomes and the world block. It owns everything about how: voices, staging, hesitation, tells, banter between the houseguests present, sensory detail, small facts of texture. Its game tool calls were made in step 2; none are made while it writes.

**5. One check, then record.** The reply is held, unseen, until it has been compared once with this turn's facts (the hold-until-checked ruling).
- A contradiction of a closed fact (who is present, an outcome, the part of day, who is asleep, a bed, a count, a result) means the whole reply is written again with the specific correction; if the second try still contradicts, the player gets a short plain line from the engine's facts, never a reply with holes.
- A pattern alone never removes text. A pattern may only raise a question that engine state answers.
- Open texture that passes is recorded at once and becomes canon: objects and room details, what a houseguest says about their own life (checked against their card first), promises, plans, offers and invitations, with who heard them.
- Consequences settle when the reply is shown, not when the next message arrives.
- Nothing about this turn is carried into the next prompt as a correction.

## What each side has the last word on
| Thing | Proposes | Decides | Narrator's freedom |
|---|---|---|---|
| Who is where, who comes and goes | engine (routines, agendas, production); the player by calling someone | engine | how the entrance or exit plays; cannot add or remove anyone |
| What the player did | the reading step, from the player's words | engine (legal? cost?) | how it looks |
| How a houseguest answers on anything that touches the game (deal, vote, alliance, loyalty, secret) | engine, from hidden state | engine | every word of the answer, the manner, the tell |
| How a houseguest answers on anything social that does not | narrator | narrator; the engine records it | full |
| Outcomes: competitions, nominations, votes, evictions | engine | engine | the telling, after the result exists |
| Time and pacing | engine clock and production schedule; player actions cost time by rule | engine | the light, the mood, never a clock time or a jump |
| Hidden consequence of a scene | the reading step proposes its nature | engine sets the amount | none (the player never sees it) |
| Banter, staging, small talk among those present | narrator | narrator, inside each houseguest's public persona and what they know | full |
| New texture (objects, mannerisms, small biography) | narrator | narrator, unless it contradicts canon or a card | full; recorded and binding afterwards |
| Something happening that nobody asked for | engine offers it (an approach, an interruption, a scene next door, a tip-off) with a public cue, at the pace of a real house | engine | which offers to bring forward first and how |
| What the player can sense of the off-screen game | engine: visible traces of real off-screen events, and tip-offs from houseguests with a reason to tell (true or false by the teller's own aims) | engine | how the trace looks; how the tip-off is said |

## What "more dynamic" means here
The measurements say the house feels flat because the engine's living world is not reaching the page: 31% of entrances and exits were voiced, 1 of 33 next-room activities, 0 of the upcoming events, and routines, agendas and bonds were not given to the narrator at all. So:
- routines and habits (public) are given as what each present houseguest is doing right now;
- houseguests approach the player for their own reasons, as engine events with a cue;
- activity in view and in earshot is given as things to notice, not as a roster;
- every entrance and exit in the player's room is voiced in the turn it happens (target 100%);
- off-screen events leave traces the player can see or hear (a conversation that stops, a shut door, an unexpected pair), and houseguests sometimes pass on what they noticed;
- the player can go anywhere, call anyone, listen in, interrupt; the engine answers by its rules, and a refusal is content.

## Casting is outside this contract
The turn contract covers game turns. The casting interview keeps its own path, and Ryne's rule of 2026-11-11 stands for it: "if it fails, it fails. I don't want a fallback." A casting failure is shown as a failure; it is never covered by a fallback line, and the engine-facts plain line of the one check (step 5) never runs in casting.

The casting path, named by what it is rather than by line numbers: the narrator with `createCharacter` and `updateCasting`; the front end's casting extraction (`_auto_record_casting`, which records only when the narrator did not call `updateCasting` on that turn, so an answer is recorded once); the intake in `src/engine/castingIntake.ts` and `src/domain/castingTypes.ts`; and the casting belts (the finalize fallback, the substance steer, the stall ladder, the post-photo cue). None of it moves onto the reading step, and no game guard (the one check, the re-ground notes, the fact judge) runs on a casting turn. The code carries this as `one_check_active` returning False for any mode but a game turn, and `plain_line` returning nothing outside a game.

The casting files belong to the Estate Coordinator; changes inside casting code are that lane's. Cast authoring and portraits are also that lane's. (Card ORW-1301, TC-3.13.)

## What goes away, once each replacement is measured
Pattern gates that guess the player's intent; optional tool calls mid-prose (the required first-step calls replace them); after-the-fact extraction of closed facts; mid-reply cuts and stitched replies; carry-over correction notes; the overseer's model call (rule table instead; ORW-1238); the separate after-the-fact faithfulness judge (its checks move into step 5; ORW-1239 until then); movement and releases keyed to the message counter (the 5-minute clock per message stays).

## Settings
Every deciding or judging model call runs at temperature 0. The narrator stays at 0.7. The narrator's standing instructions are cut to what tests show it needs, with this turn's facts as a short structured block; target half of today's size at the first step and under a third after the tools and correction notes are gone.

## How we will know it is accurate (measured every season, shown in the admin health and the doctor)
- contradictions of a closed fact shown to the player: 0
- sentences deleted from a shown reply: 0
- turns flagged out of sync: 0
- engine events in the player's room that were voiced the same turn: at least 95%
- mid-talk departures (a houseguest in an active conversation with the player leaves) that were voiced in the same reply with a visible exit and a reason: 100% (principle 13d); the report also counts how many there were
- new facts the narrator introduced that were recorded: at least 95%
- replies written twice: under 5% of turns
- time from message to the whole checked reply: target set from the first measured week (the first-word measure is retired by the hold-until-checked ruling; today's first-word median of about 7 seconds is kept as the baseline for comparison). The report's first-word alarm (`TTFW_MAX_MS`) is retargeted from 7 to 15 seconds (ORW-1306, owner record 2026-12-19): under the hold the first word the player sees is the checked reply's one delivery, so it reads against the accepted 10 to 15 seconds. The report also carries the wait the hold adds (first prose held to delivery, p50 and p90)

## Order of work (each step ships alone and is measured before the next)
1. The fixes already in flight (guards, overseer rule table, judge snapshot, arrivals voiced, toast circle). ORW-1246.
2. World first: tick before the prompt on game time; same-turn entrances and exits with cues; exits for anyone leaving a conversation; the summon rule. ORW-1247.
3. One reading step: extend the existing planner to moves, calls, deals, promises and answers; the engine disposes; remove the narrator's game-changing tools and the matching belts. ORW-1248.
4. One check before display with rewrite; retire cuts, stitched replies and carry-over notes. ORW-1249.
5. Record open texture at once, including what houseguests say about their own lives; settle consequences at display. ORW-1250.
6. Feed the living world: routines, approaches, next-room activity. ORW-1251.
7. Instruction diet and the season accuracy report. ORW-1252.

## Amendments this needs to earlier rulings (from the records check)
1. **Who moves houseguests.** Decision 0009 owner ruling 1 ("the model narrates who wanders where; the engine records it") is replaced by principle 4 here; feature 0076 already says the engine decides where and when.
2. **Mid-conversation.** ORW-1159 (second product owner, 11-28: a houseguest in conversation with the player is never moved away) is replaced by "fully live": they may be pulled away, always with an exit the player sees and a reason they can play; nobody vanishes. This agrees with the older 11-04 clock ruling, which wanted houseguests able to interrupt.
3. **Private talks stay private (audit lead's determination; the product owner rejected it, see below).** A talk the engine granted as private (ORW-1169) keeps its lock under "fully live": nobody else enters or overhears until it ends. The partner may still leave, with a visible exit, on their own reason or a production call. **REJECTED by Ryne (2026-12-06; was K2, cards ORW-1262 and ORW-1267):** there is no hard lock on private talks. Anyone may walk in, nosy houseguests more often; either person in the talk can ask for privacy in their own words, and the one walking in decides by personality. Built under ORW-1523; ORW-1284 is withdrawn.
4. **Remedy.** Principle 9 replaces the sentence-drop rail and the withheld-sentence guard (decision 0003's hard-drop rail, feature 0076) and the next-turn re-ground as the player-facing fix; it restates decision 0009 ruling 2.
5. **Clock.** The 11-04 ruling (flat 5 minutes per message) stands and is newer than feature 0066's "felt minutes" text, which it supersedes; the ruling exists only as a code comment and should be written into the decision records.
6. **Toast circle.** ORW-1131 (one toast per turn, 11-28) replaces the 11-04 batch of two; the build released three to six per reply.
7. **Premiere order.** Feature 0102, the 11-04 entrances document and the 11-18 rulings give different orders; the newest ruling should be written out once as the single order.

## Corrections to the audit's own statements
- "Night arrived during the toast circle" was the narrator describing night while the engine clock said evening (ORW-1236), not the clock jumping.
- The clock ticking on every message is the ruled design, not a defect. What was defective was houseguests' rooms and production's releases being keyed to the message counter.

## Relation to earlier decisions

- **Amends ADR 0009, owner ruling 1** (who decides houseguest movement). 0009 ruled that the model narrates the open texture of who moves where and the engine records it. This record moves the decision: the engine decides who is where and who comes and goes; the narrator tells how the entrance or exit plays and cannot add or remove anyone, except that it may bring in a houseguest the player calls for when the engine finds that houseguest free.
- **Records an earlier, unrecorded reversal.** Before this record, the code had already reversed 0009 owner ruling 1 for the player's room: `_auto_move_npc` (`frontend/src/agent_loop.py`) drops a narrated arrival into the player's room that nobody asked for. No decision record covered that reversal until this one.
- **Amends ADR 0009, the D3 remedy order.** 0009 caught an impossible claim before emission and scrubbed or regenerated it. This record orders the remedy as: one check against this turn's facts; on a contradiction of a closed fact the whole reply is written again with the specific correction; a second failure gives a short plain line from the engine's facts. Cuts, stitched replies and carry-over notes are retired once the check is measured (step 4, ORW-1249). The 0009 constraint of no visible historic conflicts is kept.
- **Keeps ADR 0005's split by openness.** The engine owns the closed set and the seeded magnitude; the open texture is recorded, not normalized. The table above applies that split turn by turn.
- **Keeps ADR 0003.** The conversation is the game: one fluent narrator writes the scene; the engine's outcomes are the facts it tells from.

### The seven amendments this record needs (from the records check)

1. **Who moves houseguests.** Decision 0009 owner ruling 1 is replaced by principle 4 here; feature 0076 already says the engine decides where and when.
2. **Mid-conversation.** ORW-1159 is replaced by "fully live": a houseguest may be pulled away, always with an exit the player sees and a reason they can play; nobody vanishes.
3. **Private talks stay private.** A talk the engine granted as private (ORW-1169) keeps its lock under "fully live" until it ends; the partner may still leave with a visible exit. **REJECTED by Ryne (2026-12-06; was K2, cards ORW-1262 and ORW-1267):** there is no hard lock on private talks. Anyone may walk in, nosy houseguests more often; either person in the talk can ask for privacy in their own words, and the one walking in decides by personality. Built under ORW-1523; ORW-1284 is withdrawn.
4. **Remedy.** Principle 9 replaces the sentence-drop rail and the withheld-sentence guard (decision 0003's hard-drop rail, feature 0076) and the next-turn re-ground as the player-facing fix; it restates decision 0009 ruling 2.
5. **Clock.** The 2026-11-04 ruling (flat 5 minutes per message) stands and supersedes feature 0066's "felt minutes" text; it is recorded here so that it no longer lives only as a code comment.
6. **Toast circle.** ORW-1131 (one toast per turn, 11-28) replaces the 11-04 batch of two.
7. **Premiere order.** Feature 0102, the 11-04 entrances document and the 11-18 rulings give different orders; the newest ruling is to be written out once as the single order.

## Rulings since acceptance (Ryne, 2026-12-06)

Where an earlier line of this record differs, these stand. Nothing here, and nothing else in this record, waits for a further owner sign-off.

- **No lock on private talks.** Anyone may walk in, nosy houseguests more often; either person in the talk can ask for privacy in their own words, and the one walking in decides by personality. Replaces amendment 3 (ORW-1523; ORW-1284 is withdrawn).
  As built (#4073, #4101): the partner stays for the talk; most who are asked leave and may come back, a nosy or hostile one stays, and a sly one seems to leave but listens from next door; what a walk-in or listener hears is recorded as their knowledge, and the player cannot tell a listener from someone who left. A room the player went off to alone stays theirs, and no houseguest approach is raised during a private talk.
- **Premiere.** An arrival about every 10 game minutes; the crowd fills the common area rather than being held in one room; bedrooms stay locked until the host opens them after the circle; the host never waits for the player (ORW-1524; record 0025 holds the detail).
- **No exact clock times in speech.** The house has no clocks. A houseguest speaks loosely about the time of day; a hedged hour is allowed when it is within about an hour of the game clock (a technical default), and a loose phrase must fit the time of day. The one check reads meaning here, with no phrase list (ORW-1249).
- **A failed reading call is plain talk.** The turn proceeds with no act taken from it, no word gate stands in, and the failure count shows in the health view so a provider outage is visible (ORW-1300).
- **The reading call's bar.** At most 1 wrong commit, and the game-changing kinds read right; it must read meaning, never an exact wording (ORW-1289, ORW-1300).
- **Walking costs time.** 2 game minutes for each room walked through, the same for the player and the houseguests (ORW-1280).

## Determinations by the audit lead (owners may overrule)
Made on 2026-12-01 under the owners' instruction that fine detail is the audit lead's and product- and architecture-level questions go to them. Each is recorded on its requirement card so the owners can overrule it. Q1 was put to the owners and answered (see the eighth answer above); the rest are decided here from rulings already in force.

| Q | Determination | Basis |
|---|---|---|
| Q2 | The narrator model itself makes the required reading call, as its own first request with the tool call forced, at temperature 0; the prose request follows and carries no game tools. The existing planner call is folded into it (one call, not two). | 2026-11-26 "use tool calling"; 12-01 "the narrator is best positioned to decide within the engine's guardrails"; Settings |
| Q3 | Yes: "use tool calling" is met by required first-step calls. Flagged on ORW-1245 for the owners to overrule. | contract v2 |
| Q4 | An explicit owner ruling about a ceremony's cadence governs that ceremony. The champagne circle advances one speaker per player message (11-28). "Never a count of messages" is narrowed to the background world (where houseguests are, the off-screen tick) and schedule holds; interactive ceremonies the owners ruled turn by turn stay turn by turn. | ORW-1131; newest explicit ruling wins |
| Q5 | Same rule: premiere entrances keep the 11-04 ruling (next arrival after one or two player messages of lull, or at once on "next"; one entrance voiced per turn, ORW-1140). No game-time rule replaces it. Record 0025 lists this as open; the audit lead's reading is that the 11-04 ruling stands unless the owners change it. | 11-04 ruling in force |
| Q6 | The interim fix for vanishing houseguests is acceptable and another session's work: not blocked. It is replaced when step 2 ships (presence changes only by the engine; a narrated arrival nobody called for is a contradiction and goes to the rewrite). Noted on ORW-1228. | principle 4; coordination rule |
| Q7 | Out-of-character leaks are not game facts. A leak that is a separable artefact outside the prose (tool-call syntax, a trailing planning note, a refusal preamble before the scene) may be stripped if what remains is a whole reply; a leak inside the prose means the reply is written again. Never a cut that leaves a hole. | principle 9 |
| Q8 | The turn contract covers game turns. Casting keeps its own documented path and the rule "if it fails, it fails; no fallback" (2026-11-11): no plain-line fallback in casting. The casting path is documented as outside the contract, with its own rule. | 11-11 ruling |
| Q9 | No. A declined summon tells the player only what they could perceive (ruled 11-15). If the engine knows the player has a lead (they saw the houseguest leave toward a room this turn or last), that lead may be repeated. | 11-15 ruling |
| Q10 | The narrator only brings forward approaches the engine offers; it never starts one. First setting: 3 to 5 approaches per game day, never two in a row without a player message between, none during a granted private talk; tunable by one constant; measured per season. | principle 11 |
| Q11 | A trace is offered only when a real off-screen event happened in sight or earshot within the last game hour; at most one trace per reply and about one per game hour; tunable; measured. | principle 12 |
| Q12 | Public footing is what happened in front of others: any event with two or more witnesses (a quarrel, a pairing seen together, a public alliance, a kindness done openly), and each houseguest's public persona. Private bonds, private memories and scores stay hidden; the narrator gets a footing word only when a witnessed event supports it. | principle 12; hidden reasons stay in the engine |
| Q13 | Temperature 0 for every call whose output becomes game state or a judgement (extractors, the reading, the checks, the day condense into memory notes, the casting quality gate, which belongs to its own owner). Stay creative: off-screen texture prose, group and alliance names, episode titles, zeitgeist, reflections (they write words, not facts; their inputs are engine facts). | Settings |
| Q14 | Social. The narrator decides how a small disagreement goes; the reading step proposes its nature (warmer, cooler, a slight); the engine sets a small bounded amount and records it. It becomes game-touching only when a deal, vote, alliance, loyalty, secret or location is asked for or offered. | principle 8 with the authority table |
| Q15 | The flat step is per message; walking, activities, hang-outs, scheduled events and sleep are charged by engine rule on top. "Nothing bills by conversation kind" is about talk only. Written in record 0024. | 11-04 "P4c" |
| Q16 | The exit and its public reason come in the same reply; no warning turn is required. When the engine knows a turn ahead (a scheduled call), it may offer a cue the narrator can play ("glances at the clock"); optional. | principle 5 (fully live, visible exit) |
| Q17 | A shown reply is final: consequences settle at display. "Try again" re-tells the same outcomes in new words and never re-rolls an outcome or un-records a fact. | principle 1; step 5 |
| Q18 | Count both, separately: rewrites the check caused (the 5% target) and rewrites the player asked for (reported, no target). | accuracy measures |
| Q19 | A new fact is a named object or room detail, a biographical claim, a promise, plan, offer or invitation, or a stated whereabouts. Not facts: stances, sounds, mood, remarks about time. The recorder classifies; the season report samples 20 replies for a human check of the classification. | step 5 |
| Q20 | The baseline for the instruction-size target is the standing instructions without the cast roster and without per-turn facts, measured on the three sample calls of the prompt inventory; the roster is measured and budgeted separately. | Settings |
| Q21 | No. A private play-style tag is hidden strategy. The narrator gets each houseguest's public persona and manner; strategy reaches the page only as engine-decided outcomes and public cues. It costs some colour in the prose. | hidden reasons stay in the engine |
| Q22 | Turn data, kept, short (the few shapes used in the last replies), placed with the turn's facts; it is not a correction. | step 5 (nothing carried as a correction) |
| Q23 | Yes. "next" and "hang out until X" remain the player's way to move production and time forward (11-04 ruling; hang-out is built). Game time releases events when the player does not. | 11-04 ruling |
| Q24 | Both, in order: the prompt states the part of day once, with its light; the one check treats the part of day as a closed fact and a contradiction means a rewrite, never a deleted sentence. The 12-01 ruling (wait for a clean rewrite) is newer than 11-06 and was given by both owners; what 11-06 ruled out was a deleting guard, which stays ruled out. | principle 9 |

## What round 2 of the audit added
Round 2 examined the one stored season that reached a competition (the week 1 Head of Household) and an opened nominations window. It changes nothing in the shape of the contract. It adds three acceptance cases, one guard instance and one logging rule:
- **The competition is drawn before it is announced (ORW-1257).** The draw of which competition it is does not depend on the player's approach, so it happens when the competition becomes due and the announcement can name the real one; the result still waits for the player's commitment. The order of random draws is kept so seeded seasons do not shift.
- **The Head of Household room aftermath is shown.** The public events the engine records in the new Head of Household's room after a crown reach the page within the next two replies and are never contradicted (contract steps 1 and 6; ORW-1247, ORW-1251).
- **An alliance pitch is disposed by the engine.** A pitch made over several messages is accepted, declined or stalled by the engine from hidden state and recorded as an alliance outcome the same turn; this is the first acceptance test for step 3 (ORW-1248).
- **Guard instance (ORW-1258, ORW-1208 family).** The role-claim guard deleted a true sentence because it read "yours" as a claim to the title. It joins the guard instances that the one check of step 5 replaces; a pattern may only raise a question that engine state answers.
- **Logging rule (ORW-1259, accuracy lane ORW-1252).** Every removal or rewrite is logged with the name of the check that caused it; an unlogged cut is worse than a wrong one.

Two smaller points from the same round are carried into existing steps: a decided reveal is advanced by the engine's own pacing rule with no forced narrator tool call to drive it (step 1), and a houseguest's invitation to a place is recorded when shown, after which the engine honours it or shows a change of plan (step 5). Round 2 reached no nomination, veto, vote, eviction or twist; the first playthrough that does should be captured with the model log on and the round repeated (ORW-1252).

## Where the clock and the premiere order are written
Records 0024 (the clock: a flat 5 minutes per message plus engine charges) and 0025 (the premiere order, with the entrance cadence of Q5 listed as open for the owners), both on pull request #3567, now carry what amendments 5 and 7 above called for. Where this record and those two overlap, they hold the detail.
