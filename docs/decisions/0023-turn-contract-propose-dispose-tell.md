# 0023 — The turn contract: propose, dispose, tell

> **Status:** **Proposed (awaiting the product owners' confirmation).** Version 2, 2026-12-01: updated with the owners' seven answers of that session and reconciled with the earlier rulings found in the records.
> **Source:** Determinations by the audit lead on 2026-12-01, made at the product owner's
> instruction from the owners' principles of that session, the alignment audit (ORW-1237) and its
> measurements. A second product owner was present and gave the rulings marked (product owner 2).
> This record is a proposal until both product owners confirm it.
> **Cards:** ORW-1245 (the contract), ORW-1246 to ORW-1252 (the seven steps of work).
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
9. When a reply gets a game fact wrong, the player waits for a clean rewrite; they never see a hole, a stitched reply or a contradiction (ruled).
10. What the player does costs game time (ruled); the existing clock ruling stands (second product owner, 2026-11-04, "P4c": the clock ticks a flat 5 minutes per message, so three messages are never hours).
11. Houseguests come to the player on their own "like a real house": whenever they have a reason, several times a game day (ruled). The engine decides who and why (already ruled in the product-owner log).
12. The player can sense the off-screen game through visible traces, and houseguests who like them or want something sometimes tell them what they saw or heard, true or false ("traces plus tip-offs", ruled). Secrets themselves never leak.

## The contract: propose, dispose, tell
Each player message is handled in five steps, in this order, and no step goes back.

**1. World first.** The engine advances the house BEFORE anything is written. The clock keeps its ruled pace (5 minutes per message, plus what the engine charges for walking, activities and sleep). Where people are, and what production releases (arrivals, toasts, ceremony steps), follow game time and events, never a count of messages. Everything the player could perceive this turn is handed to the narrator this turn: who is here, who arrives and why, who leaves and how, what is going on in view and in earshot, what each present houseguest is doing by routine. Each item carries a public cue the narrator can play; the hidden reason stays in the engine.

**2. One reading of the player, by tool call.** The narrator model's first act each turn is required tool calls (a product owner, 2026-11-26: "I want us to use tool calling"): it reads the message with the scene in view and proposes, in structured form: what the player is doing (move, talk, pitch, promise, ask, search, call someone over, anything else in their own words), to whom, and what the houseguests addressed would naturally be pressed to answer. This is the narrator side's judgement: interpretation is open and a model is the right reader. Because the calls are required and come before any prose, the story can no longer forget them. This replaces the pattern gates, the separate planner, optional tool calls made mid-prose and the after-the-fact extraction of closed facts.

**3. The engine disposes.** The engine checks every proposal against its rules and hidden state and returns outcomes: the move happens or is refused; the houseguest called over comes, or does not (the player is told only what they could see or hear for themselves: the player is not omniscient, ruled 2026-11-15); the deal is accepted, declined or stalled; the answer is honest or a lie; what it costs in game time. By the split-by-stakes ruling, substance that touches the game belongs to the engine: a houseguest cannot be talked into a deal, a vote, an alliance or a betrayal their hidden state would refuse. What does not touch the game (how a joke lands, a small disagreement, who tells the story) is the narrator's to decide, and the engine records it. An action that fits no rule is still recorded in the player's own words with a bounded consequence; it is never dropped.

**4. The narrator tells.** The narrator writes the scene from the outcomes and the world block. It owns everything about how: voices, staging, hesitation, tells, banter between the houseguests present, sensory detail, small facts of texture. Its game tool calls were made in step 2; none are made while it writes.

**5. One check, then record.** Before the player sees the reply it is compared once with this turn's facts.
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

## What goes away, once each replacement is measured
Pattern gates that guess the player's intent; optional tool calls mid-prose (the required first-step calls replace them); after-the-fact extraction of closed facts; mid-reply cuts and stitched replies; carry-over correction notes; the overseer's model call (rule table instead; ORW-1238); the separate after-the-fact faithfulness judge (its checks move into step 5; ORW-1239 until then); movement and releases keyed to the message counter (the 5-minute clock per message stays).

## Settings
Every deciding or judging model call runs at temperature 0. The narrator stays at 0.7. The narrator's standing instructions are cut to what tests show it needs, with this turn's facts as a short structured block; target half of today's size at the first step and under a third after the tools and correction notes are gone.

## How we will know it is accurate (measured every season, shown in the admin health and the doctor)
- contradictions of a closed fact shown to the player: 0
- sentences deleted from a shown reply: 0
- turns flagged out of sync: 0
- engine events in the player's room that were voiced the same turn: at least 95%
- new facts the narrator introduced that were recorded: at least 95%
- replies written twice: under 5% of turns
- time from message to first word: no worse than today's median (about 7 seconds)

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
3. **Private talks stay private (audit lead's determination, for the second product owner to confirm).** A talk the engine granted as private (ORW-1169) keeps its lock under "fully live": nobody else enters or overhears until it ends. The partner may still leave, with a visible exit, on their own reason or a production call.
4. **Remedy.** Principle 9 replaces the sentence-drop rail and the withheld-sentence guard (decision 0003's hard-drop rail, feature 0076) and the next-turn re-ground as the player-facing fix; it restates decision 0009 ruling 2.
5. **Clock.** The 11-04 ruling (flat 5 minutes per message) stands and is newer than feature 0066's "felt minutes" text, which it supersedes; the ruling exists only as a code comment and should be written into the decision records.
6. **Toast circle.** ORW-1131 (one toast per turn, 11-28) replaces the 11-04 batch of two; the build released three to six per reply.
7. **Premiere order.** Feature 0102, the 11-04 entrances document and the 11-18 rulings give different orders; the newest ruling should be written out once as the single order.

## Corrections to the audit's own statements
- "Night arrived during the toast circle" was the narrator describing night while the engine clock said evening (ORW-1236), not the clock jumping.
- The clock ticking on every message is the ruled design, not a defect. What was defective was houseguests' rooms and production's releases being keyed to the message counter.

## Relation to earlier decisions

- **Amends ADR 0009, owner ruling 1** (who decides houseguest movement). 0009 ruled that the model narrates the open texture of who moves where and the engine records it. This record moves the decision: the engine decides who is where and who comes and goes; the narrator tells how the entrance or exit plays and cannot add or remove anyone, except that it may bring in a houseguest the player calls for when the engine finds that houseguest free.
- **Amends ADR 0009, the D3 remedy order.** 0009 caught an impossible claim before emission and scrubbed or regenerated it. This record orders the remedy as: one check against this turn's facts; on a contradiction of a closed fact the whole reply is written again with the specific correction; a second failure gives a short plain line from the engine's facts. Cuts, stitched replies and carry-over notes are retired once the check is measured (step 4, ORW-1249). The 0009 constraint of no visible historic conflicts is kept.
- **Keeps ADR 0005's split by openness.** The engine owns the closed set and the seeded magnitude; the open texture is recorded, not normalized. The table above applies that split turn by turn.
- **Keeps ADR 0003.** The conversation is the game: one fluent narrator writes the scene; the engine's outcomes are the facts it tells from.

### The seven amendments this record needs (from the records check)

1. **Who moves houseguests.** Decision 0009 owner ruling 1 is replaced by principle 4 here; feature 0076 already says the engine decides where and when.
2. **Mid-conversation.** ORW-1159 is replaced by "fully live": a houseguest may be pulled away, always with an exit the player sees and a reason they can play; nobody vanishes.
3. **Private talks stay private.** A talk the engine granted as private (ORW-1169) keeps its lock under "fully live" until it ends; the partner may still leave with a visible exit.
4. **Remedy.** Principle 9 replaces the sentence-drop rail and the withheld-sentence guard (decision 0003's hard-drop rail, feature 0076) and the next-turn re-ground as the player-facing fix; it restates decision 0009 ruling 2.
5. **Clock.** The 2026-11-04 ruling (flat 5 minutes per message) stands and supersedes feature 0066's "felt minutes" text; it is recorded here so that it no longer lives only as a code comment.
6. **Toast circle.** ORW-1131 (one toast per turn, 11-28) replaces the 11-04 batch of two.
7. **Premiere order.** Feature 0102, the 11-04 entrances document and the 11-18 rulings give different orders; the newest ruling is to be written out once as the single order.
