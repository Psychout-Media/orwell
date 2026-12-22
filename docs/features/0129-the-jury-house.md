# 0129 — The jury house (living with the evicted: perspectives, Q&A, and an informed vote)

> **Status:** 🏗️ **Partially built: slices 1–6** (roster projection, jurors voiced from their own knowledge, the `askJuror` lever, the informed `juror-vote` card — slice 4 confirmed as built, no regard shown (coordinator 2026-12-13, ORW-1609) — jury gossip and the jury roundtable, ORW-1609) — see §9; both jurors-approach BDD scenarios run: the daily approach (ORW-1390's build, wired ORW-1781) and the news-or-lobby approach (ORW-1782). Authored during the 0046 PO review (2026-07-13) (PO: "write
> the spec for this and build later again"). **Expands 0046** (player eviction & the juror's seat) and pairs
> with its **ceremonies-as-broadcast** knowledge model. Today an evicted player on the jury watches a paced,
> Vault-safe **broadcast** of the remaining weeks — *alone*. This spec adds the **jury house**: the other
> **jurors** (never the earlier, pre-jury evictees) are there too, and the player can hear the season **from their perspective**, **ask them
> questions**, get their read on who's left, and walk into the finale vote **informed** — the _Big Brother_
> "jury roundtable" that is where the vote is really decided.
> **Executable spec:** [`0129-the-jury-house.feature`](./0129-the-jury-house.feature)
> **Disambiguation:** "jury house" names two things. **This spec (0129) is the player-facing sequestered jury house** a juror-player would visit. The built hidden NPC↔NPC layer is [0100](./0100-jury-grudge-book.md) (`src/engine/juryHouse.ts`).
> **Sequestration (owner ruling 2026-11-03, PR #1957):** the jury house holds **only jurors**. The player can talk to jurors only if the player is a juror, and jurors mix only with other jurors. Pre-jury evictees go home and appear in no later jury-house or social event. **One exception:** the departing evictee's own eviction-night departure beat (their goodbye message, exit interview, or "leaves the house" line, where exactly one participant is already out and the rest are the still-playing house) is not excluded; `tests/support/jurySequesterScenario.ts` pins exactly that one-out-participant case. The engine's membership is "evicted from the jury-start point onward" (the last nine, capped), pinned by `tests/unit/jurySequester.test.ts`. The player-as-juror surface below is still unbuilt.
> **One status gate (ORW-1084/1085/1086, `src/engine/inHouse.ts`):** "active in the house" is one rule. Evicted houseguests, sequestered jurors, the evicted player and the player of a finished season neither act nor witness in house scenes. It sits at the one seam that records an engine-minted social event (`GameSessionAdapter.setOnPlayerEvent`: lobbying, deals, the HOH room, bed claims, reasons said aloud, secret breaks, betrayals, conversations) and at the player's house-social levers (`makeDeal`, `formAlliance`, `recordInteraction`, `tradeSecret`, `diaryRoom`, `moveTo`, ...), which refuse with the reason (`evicted`, `season-over`). Kept apart from the gate: the jury house (jurors with jurors, the player watching among them, `askJuror`), the evictee on their own eviction night, the broadcast `house-event` record, the finale night, the spectator digests and the couch. An evicted player is also no node of the house's gossip and suspicion graphs, and no house news is surfaced to them. Played proof: `tests/realpath/activeInHouse1084.test.ts`; the invariant reader is `tests/support/activeInHouseAudit.ts`.

## 1. Summary

0046 made losing faithful: you take the juror's seat and watch the public ceremonies broadcast to the finale.
But it's a solo, passive fast-forward. In the show, the jury is a **place full of people** — every juror
(only the houseguests seated on the jury, never the early evictees), living together, comparing notes, nursing grudges, and arguing about who deserves
to win. 0129 turns the spectate phase into that: the player, as a juror, can **talk to the other jurors**,
**hear the game from each of their (biased, partial) points of view**, **ask them what they know and think**,
and get a rolling **update on the house** as each new evictee arrives — all of it feeding the read the player
carries into their 0037 finale vote. Losing stays engaging, and the vote stops being a cold menu pick.

## 2. What exists today (the gap this closes)

- **0046: solo broadcast.** The juror learns only the **public ceremony outcomes** (Vault-safe, 0002) and
  fast-forwards to the finale. Correct and leak-proof, but **the other jurors are invisible** — the player
  never talks to them, never hears their side, never feels the jury as a room.
- **0037: the vote arrives cold.** The player's finale juror vote is a validated pick with no deliberation
  behind it — none of the "the jury talked it out and turned on the frontrunner" drama the show is famous for.
- **The evictees already carry rich state** (their soul, their relationship to the player, and the recorded
  eviction **manner** — bitter / blindsided / respected, 0037/0014) that nothing surfaces once they're out.

## 3. Scope

**In:** a **jury-house social surface** available while the player holds `player.status === "jury"` (0046):

- **The jurors are present.** A Vault-free `juryHouse` projection lists the evicted houseguests currently in
  the jury and, per juror, **what they can legitimately talk about** — their own witness-bounded knowledge
  (everything they saw before *their* eviction) + the shared **broadcast** since (0046) + what other jurors
  have told them. **Never** the live house's hidden scheming or confessionals (they're sequestered).
- **Perspective.** Each juror tells the season **their way** — colored by their soul, their read on why they
  went home, and the **manner** of their eviction (a juror the player blindsided is prickly; one the player
  treated well is candid). Two jurors can hold **contradictory** beliefs about the same event (0002/0038 —
  belief, not truth).
- **Q&A (bidirectional).** The player can **ask a juror questions** — "what do you think of the frontrunner?",
  "who do you think wins?", "what really happened with that vote?" — and the narrator answers **in that
  juror's voice, grounded in that juror's actual knowledge + opinion**. Jurors also **approach the player**
  (a new arrival with fresh news, a juror lobbying for their pick).
- **House updates.** As each new evictee joins the jury, the room's collective picture **updates** — the new
  arrival brings the freshest (still pre-*their*-eviction) read plus the broadcast everyone shares.
- **An informed vote.** The deliberation is what the player carries into the **0037** finale juror vote — the
  vote is now the payoff of the roundtable, not a cold pick.

**Out:** the finale vote *mechanic* itself (0037 — unchanged; this feeds the player's read, it doesn't change
the validated seam); the broadcast knowledge model (0046 — reused, not replaced); NPC-juror **vote formation**
(the show's roundtable also moves *other* jurors' votes — that is **calibration-sensitive** and is called out
as an **optional flagged sub-scope** in §4, not the core of this feature; built and shipped ON as slice 6, ORW-1609); changing how (ORW-618)
NPCs are evicted (0045).

## 4. Design

- **A Vault-free `juryHouse` projection.** While `player.status === "jury"`, `GameStateView` exposes the jury
  roster and, per juror, a **shareable-knowledge view** = that juror's `KnowledgeState` (already witness-bounded
  by 0002) filtered to what they'd actually say, plus their **stance toward the player** (relationship + the
  recorded eviction manner) and their **reads** (predictions/opinions computed from their knowledge + soul).
  **Structurally leak-proof:** because the source is each juror's own witness-bounded knowledge, a Vault
  sentinel from scheming that happened **after** that juror left can never appear — the same 0002 guarantee
  0046 relies on (extend the 0001 canary to the jury-house projection).
- **Perspective = engine-grounded, narrator-voiced (anti-sycophancy).** A juror's slant is **computed** — a
  bitter juror is bitter because the recorded manner says so; their prediction favors whoever their soul
  respects. The narrator **voices** that; it never invents a juror's opinion out of nothing. Contradiction
  between jurors is real (each reads from their own belief, 0002/0038), not scripted drama.
- **Conversation reuses the live social seam.** The player↔juror Q&A runs through the **same social-approach
  machinery** as in-house play (0036/0049) — scoped to the jury house — and is **player-witnessed** (not
  hidden). The narrator answers each question from the addressed juror's shareable-knowledge view. Model
  under-call is caught by the existing `_auto_record_scene` belt family, same as live play.
- **Pacing.** 0129 replaces 0046's *silent* fast-forward with an **interactive** spectate: the broadcast
  ceremonies still arrive on a bounded pace, but between them the player can mill the jury house and talk —
  the player owns when to move on to the finale (the same "lingering is play" principle, ADR 0003 / 0049).
- **Calibration.** The **core** (perspectives, Q&A, updates, the player's informed vote) is a **Vault-free
  projection + player-facing narration** that touches **no seeded state** — so it is **calibration-neutral by
  construction** (byte-identical seeded spine, like the 0125 projection). The **optional sub-scope** — letting
  the jury-house deliberation **nudge other jurors' finale votes** (a real BB roundtable effect) — *does* move
  the seeded finale, so it sits behind `ORWELL_JURY_ROUNDTABLE` with a `juryReach`/finale
  re-check. The core needs no flag. (ORW-618) *(Amended 2026-12-13, ORW-1609: built and shipped ON, gated on the re-check being in band; see §9 slice 6.)*
- **Vault Wall.** Everything a juror can share is broadcast + their own pre-eviction memory + jury gossip — no
  live scheme, no confessional, no number crosses (canary-tested). The player's own jury-house talk has **no
  pathway back into the still-playing house** (the jurors are sequestered; nothing they say to the player
  reaches an active houseguest) — the mirror of the Diary-Room one-way rule.

## 5. Contracts (stack-agnostic)

```text
while player.status == "jury" (0046):
  GameStateView += juryHouse: {
    jurors: [ per juror: {
      shareableKnowledge,          // = juror's own KnowledgeState (0002 witness-bounded) + broadcast + jury gossip
      stanceTowardPlayer,          // relationship + recorded eviction MANNER (bitter/blindsided/respected)
      reads,                       // predictions/opinions computed from knowledge + soul (belief, can be wrong/contradict)
    } ]
  }                                // Vault-free; NEVER live scheming/confessional (sequestered) [0002/0001]
player asks a juror a question → narrator answers in that juror's voice, grounded in shareableKnowledge (0036/0049 seam)
new evictee joins → jury-house picture updates (their fresh pre-eviction read + shared broadcast)
the deliberation informs the player's 0037 finale juror vote (mechanic UNCHANGED)
core = projection + narration ⇒ calibration-neutral (no seeded mutation);
ORWELL_JURY_ROUNDTABLE (built ORW-1609, default ON) = NPC-juror vote nudging (calibration-sensitive; juryReach re-check)
```

## 6. Definition of Done (when built)

> **Status (AMEND 2026-12-13):** slices 1–4 are built and unit-tested (roster with bearing, jurors voiced from their own knowledge, `askJuror`, the finale juror-vote card). Slice 4 is confirmed as built, with no regard on the card (coordinator 2026-12-13, ORW-1609). Since built: rolling updates as new evictees arrive and the ceremony catch-up (ORW-745 / ORW-1390), jury gossip (slice 5, ORW-1609), and the roundtable (`ORWELL_JURY_ROUNDTABLE`, slice 6, ORW-1609, default ON). Both jurors-approach scenarios run in the BDD gate (AMEND 2026-12-22, ORW-1787): the daily approach (ORW-1390, wired by ORW-1781) and the news-or-lobby approach (ORW-1782); no 0129 scenario is @pending. Boxes stay unticked until each item is verified in a live game. (ORW-745)

- [ ] **The jury is a room:** while a juror, the player sees the other jurors and can talk to any of them;
      jurors also approach the player.
- [ ] **Perspective is grounded + biased:** each juror tells the season from their own belief, colored by
      their soul + eviction manner; two jurors can contradict; the narrator voices it, the engine grounds it.
- [ ] **Q&A works:** the player asks a juror a question and gets an answer from **that juror's** knowledge +
      opinion (never another's, never the Vault).
- [ ] **Rolling updates:** each new evictee's arrival updates the jury-house picture.
- [ ] **Informed vote:** the deliberation feeds the player's 0037 finale vote (mechanic unchanged).
- [ ] **Vault-safe:** a planted sentinel from post-a-juror's-eviction scheming never reaches that juror or the
      player (extend the 0001 canary to the jury-house projection); jurors share only broadcast + own memory +
      jury gossip; no number crosses; the player's jury-house talk reaches no active houseguest.
- [ ] **Calibration-neutral core:** the seeded spine (juryReach/gradient/UAT/golden) is **byte-identical**
      (the core mutates no seeded state); the NPC-vote-nudging roundtable is behind `ORWELL_JURY_ROUNDTABLE`, shipped ON (slice 6, ORW-1609), and `=0` restores the finale byte-identical.
- [ ] Seed-deterministic; name-agnostic (roles only — juror/evictee/finalist); restart mid-jury-house resumes
      (0030); `0129` added to `cucumber.cjs`; `npm test` green.

## 7. Dependencies & traceability

Expands **0046** (juror seat + the ceremonies-as-broadcast knowledge model — reused as the leak-proof spine)
and hands the enriched read to **0037** (the finale juror vote, unchanged). Reuses the **0002** witness model
(each juror's shareable knowledge is already witness-bounded), the **0036/0049** social-approach seam (the
Q&A), the recorded eviction **manner** (0037/0014), and **0038** belief/gossip (jurors hold biased,
contradictory reads). Under **0001** (Vault Wall) and **0030** (restart), framed by **0018/momentPrompts**.
The roundtable sub-scope touches the finale calibration (juryReach), hence its own flag (`ORWELL_JURY_ROUNDTABLE`, shipped ON with the juryReach / finale re-check in band; slice 6, ORW-1609).

## 8. Implementer-ready (Definition of Ready) — when scheduled

**Touch points (exact):**
- `src/ports/GameSession.ts` — add the Vault-free `juryHouse` shape to `GameStateView` (roster + per-juror
  `shareableKnowledge` / `stanceTowardPlayer` / `reads`); populated only while `player.status === "jury"`.
- `src/services/` (the `KnowledgeService`/`VisibleStateService` layer) — derive each juror's **shareable**
  view from their own witness-bounded `KnowledgeState` (0002) + the 0046 broadcast record + jury gossip;
  **never** the live hidden layer. Extend the 0001 Vault canary to this projection.
- `src/engine/momentPrompts.ts` — a `jury-house` `MOMENT_PROMPTS` fragment (the player mills the jury house,
  hears perspectives, asks questions) + a `momentForPhase` mapping; the narrator answers a question from the
  addressed juror's shareable view.
- `src/engine/liveSeason.ts` — while the player is a juror, run the **interactive** spectate (0046's bounded
  broadcast + jury-house social beats) instead of a silent fast-forward; a new evictee joining updates the
  roster; hand off to 0037 at the finale.
- FE: a jury-house social surface (reuse the live social-approach UI, scoped to jurors) + the Q&A path through
  the existing agent-tool social seam; the `_auto_record_scene` belt covers model under-call.
- **Built (slice 6, ORW-1609):** `ORWELL_JURY_ROUNDTABLE` — jury-house deliberation nudges NPC jurors' (ORW-618)
  finale votes; shipped ON, measured by the `juryReach`/finale re-check; byte-identical with `=0`.
- **Tests:** `tests/unit/juryHouse.test.ts` (roster, per-juror shareable-knowledge bounding, the Vault canary,
  contradiction-between-jurors, restart-resume) + `docs/features/0129-*.feature` → `cucumber.cjs`.

**Decided (coordinator ruling 2026-12-13, ORW-1609): the roundtable ships, ON (§9 slice 6).** The original open decision was whether to ship the optional NPC-juror-vote roundtable effect at (ORW-825)
all, or keep 0129 purely the player's *experience* (perspectives + Q&A + informed own-vote). Spec ships the
experience as the core; the vote-nudging is flagged and optional.

## 9. Build addendum (A-13, 2026-11-03) — sliced; what is built, what is held

Built on A-8's spectator machinery (0133). **Slice 1 — the roster projection (built):** `GameStateView.juryHouse`,
present only while the player holds a juror's seat (never for a self-evicted player, 0061): the OTHER jurors in the
order they joined, each `{id, name, evictedWeek, bearing}` where `bearing` (`warm | even | cool | sour`) is a categorical
read of the **recorded** jury-management manner toward the player (the eviction manner plus any broken-deal demerit; no number, no hidden lean). Read-only, so the
seeded spine is byte-identical (`tests/unit/juryHouse0129.test.ts`: whitelist keys, Vault sentinel, manner → bearing,
read-only determinism). The existing 0100 `juryHouse.ts` is the grudge book (a different concern) — unchanged.

**Slices 2–3 (built, 2026-11-03) — by SEAM REUSE, no new knowledge reader.** (2) While the player holds a juror's seat, `presentKnowledge` in the narration prompt lists the OTHER jurors, each under their own `npcVoice` scope (their own witnessed-or-told set, labelled under their name) — so a juror's fact appears in that juror's block only. (3) The model lever `askJuror({jurorId})` (jury seat only; null otherwise): the ENGINE gates the telling on the juror's recorded bearing (sour never, cool 40%, even 75%, warm always; seeded per juror/week/phase, so a repeat press in a beat decides the same), picks ONE fact from that juror's own set that the player does not already hold (never a Diary-Room-class fact), and the telling reaches the player only through the content-anchored `told-by:<juror>` pathway (`setOnJurorTell` in the composition root looks the fact up in the JUROR's knowledge — a fact they do not hold cannot be surfaced). It folds nothing into the live house and moves no relationship. The `jury` moment fragment and the glossary advertise it; the FE five-place wiring (`tool_schemas`, `agent_tools`, `orwell_engine.ask_juror`, `tool_execution`, `do_ask_juror`, beat label, admin TOOL_META, mutating-manifest) ships in the same change. Gate: `tests/unit/juryHouseVoice0129.test.ts` (no cross-juror bleed; sour stonewalls; no re-tell; MCP boundary; canary — a Vault sentinel and a LIVE houseguest's private knowledge never reach the block, the telling or the state).

**Slice 4 (built, 2026-11-03; confirmed as built 2026-12-13, ORW-1609) — the informed `juror-vote` card.** `PendingDecisionView.jurorBrief` (juror-vote only) lists, per finalist, what fellow jurors TOLD the player — the player's own `told-by:<juror>` knowledge, matched to the finalist by subject or name, capped at 4, humanized; absent when nothing was told (the card is then byte-identical). It carries no lean, no number and nothing a juror merely holds. The FE card renders it as a small "What the jurors told you" block (`textContent` only). Gate: `tests/unit/jurorVoteCard0129.test.ts` (3 tests, mutation-checked). Settled (coordinator 2026-12-13, ORW-1609): the card shows what jurors told the player and no regard or bearing, because that would read as a vote lean.

**Slice 5 (built, ORW-1609) — jury gossip: the broadcast and the newcomer's read reach the jurors' own sets.** A juror's knowledge no longer stops growing at their eviction. Once per new juror's arrival (inside the 0100 stretch; played games, under `ORWELL_JURY_HOUSE`, no new flag) the newcomer brings the house's news, like the show: (1) each juror already seated is told, through the newcomer (`told-by:<newcomer>`, a hidden juror-to-juror telling), the PUBLIC ceremony results they missed (the broadcast record between their own seat and the newcomer's; the most recent `JURY_GOSSIP.newsLines`; lineage `jury-news:<event>`, so each is held once). (2) The newcomer's own freshest house reads (`JURY_GOSSIP.readsPerArrival`; what they witnessed or were told before THEIR eviction; never the Diary Room class, a sealed ballot attribution, a reputation belief or another jury-house lineage) start spreading through the jury-house graph by retelling (0038 `diffuseGossip`: each hop less sure and drifting). This is the one way a juror learns what the house did after they left: from a later juror who was there, never from the live house directly. The player is never a node: a spread read reaches the player only when a juror chooses to say it (`askJuror`), which skips the public news (the player has the broadcast catch-up). No relationship fold, so no edge moves and the finale vote is untouched; its own seeded side stream `jury-gossip:<seed>:<stretch>`, the 0100 and 0189 streams unchanged. Each juror's seat is stamped once (`live.juryGossip.seatedAt`, the event-record length at the beat that seated them). A double eviction seats two newcomers by one beat and runs two stretches: both bring the news, one stretch each, in seat order and then eviction order, so the earlier one's reads spread too (Coordinator default, review of #4323; no rng picks a teller). The season's first juror has nobody to tell. A save from before jury gossip already has jurors seated and no record: those seats are a baseline (`live.juryGossip.baseline`) that never tells and is not caught up (their true seat is unknown); only a later arrival tells. The baseline is set when the save is LOADED (`baselineRestoredJurySeats`, from the jurors seated in the save), so a juror the first commit after the load seats is a newcomer who tells and hears (review of #4323/#4335). A newcomer's starting reads are only what they held before the jury house could tell them anything (`live.juryGossip.heldAt`, counted at their first stretch, before any telling in it), so in a double eviction the second newcomer starts their own reads, never what the first told them a stretch earlier. Played proof: `tests/uat/realPathJuryGossip1609.test.ts`; unit: `tests/unit/juryGossipArrivals1609.test.ts` (the double eviction, the pre-feature save, and every excluded class); BDD: the "rolling updates" scenario, which stops before the arrival and drives it in the When.

**Slice 6 (built, ORW-1609) — the jury roundtable (`ORWELL_JURY_ROUNDTABLE`, default ON; coordinator ruling 2026-12-13: ship it on once the juryReach and finale re-check is in band).** Before the finale vote the NPC jurors talk it out, like the show: each NPC juror's margin between the two finalists (their lean for one minus the other, the vote's own terms, before any talk) moves by `JURY_ROUNDTABLE.pull` of the mean margin of the jurors they actually talk to (the jury-house graph: symmetric affinity over `JURY_HOUSE.affinityEdge`), capped at `JURY_ROUNDTABLE.cap` — sized under a single grievance manner, so the room sharpens a read and never overrides how the game went for that juror (chosen from that bound, not fitted to any band). One round, every juror read from the same pre-talk margins (order-free); no rng, so the finale's draws are unchanged in number and order. The player-juror is neither moved nor a voice in the room (their read is their own, ADR 0003); a juror with no one they talk to is unmoved. The shift is a fifth named part (`roundtable`) of the hidden jury-vote WHY. This DOES move the seeded finale (the calibration-sensitive sub-scope of §4): `=0` restores the finale vote byte-identical, and the standard `juryReach` / gradient / UAT lanes now measure it ON. `roundtableNudges` in `liveSeason.ts`; gate `tests/unit/juryRoundtable1609.test.ts` + the BDD roundtable scenario.

**HELD for Ryne (not built, default chosen):** whether a juror-player may skip/watch through the jury house or leave it (ORW-763)
early. Default per his rulings: jurors are sequestered through the finale; there is no skip/watch for jurors.



**ORW-1782 (2026-12-21): a juror with fresh news or a pick to lobby for comes over.** `ORWELL_JURY_APPROACH_REASONS`, default ON; `=0` keeps ORW-1390's daily pick only.
- **Who comes over has a reason first.** A newcomer (seated after the player's last eviction, evicted this week or last by the public weekly record, which every eviction path writes, the Final 3 HOH's lone eviction included; not yet come over with news) comes over and brings their news, from the next day on (never on the beat ORW-745 shows their arrival, so the arrival stays news on one beat only). The narrator is handed the week they were evicted ("was evicted in week N": true for a vote and for the Final 3 HOH's lone eviction) and the public broadcast lines that name them, worded as news they bring, never re-announced as "just joined", and nothing else. A double eviction's second newcomer comes the next day. A battle-back returnee brings news once, on their first seat, the same as ORW-745's arrival line (both are keyed by the houseguest). Failing that, a juror with a pick to talk up comes over for it, once per pick. Otherwise ORW-1390's daily pick stands.
- **Same bounds as ORW-1390.** Once a day, within the day's few talks, and only a juror who is warm or even toward the player. What they share is still `askJuror`'s decision.
- **A pick is the juror's own lean, told as their claim (Coordinator ruling 2026-12-21).** Saying who you are pulling for is the juror's own speech, the way anyone on a jury would, not a third party's read leaking. The pick is the houseguest still in the game (a finalist, once there are finalists) the juror's bond ((trust + affinity) / 2) is highest toward, at least 0.3 (clear of the untouched 0.25 baseline, so a drifted-back edge is no lean), with no dead heat at the top; a juror keeps backing who they last said while that one stays within 0.05 of their top, so two near-equal favourites do not flip daily. Once per pick.
  - Never a houseguest who publicly nominated or evicted that juror: that week's HOH when they were on the block, the replacement, saved by the veto, or the Final 3 HOH's lone eviction; this week's HOH before the week rolls onto the record (a battle-back returnee's old digest does not stand for a new eviction); and the Final 4 lone voter, whose single ballot is read out with its voter. The weekly digest now records the veto-saved nominee as `saved` for this; on an older save's digest where the veto was used and `saved` is missing, that week's HOH is left out for every juror.
  - **Told, not read.** When the player talks with that juror that day (`askJuror`, the lever the approach line names), the claim reaches the player through the told-by pathway (`onConfide`): "<juror> says they're backing <pick> to win.", held in the player's knowledge with the juror as source at confidence 0.7, a claim and not a truth, like ORW-57's pledges. The approach line never names the pick: "wanting to tell the player who they're backing to win (name nobody yet: …)". The name reaches the narrator only as `askJuror`'s `backing`, in the same call that records it, so nothing is voiced that is not recorded. No edge value or number crosses to the narrator, the projection or the claim. A read, an unrelated commit, or a narrator who voices the visit without the talk records nothing: the journal never holds a claim the player did not hear. The `askJuror` result hands the recorded claim back as `backing`, so the narrator voices exactly what was recorded, whether or not the juror also shares a fact. The reading path's note voices it too (never "does NOT tell" when a claim came back); a retry under the same key hands the same claim back; the claim re-checks the pick at the talk (an eviction since the approach was shown tells nothing); and it reaches the informed juror-vote card like any jury-house telling. A seated juror's lean toward those still in the game mostly drifts back toward baseline: in 2 played seasons, 6 of 53,966 step-to-step readings moved it away from baseline, by at most 0.019, under the 0.05 stickiness margin, so live house dynamics do not flip a juror's pick. The visit itself is spent when shown, as ORW-1390's approach is.

- **Measured.**
  - 8 played seasons that seat the player (house-mix driver, seeds 1 to 8; seed 5 never seated the player): 122 approaches, 27 of them a juror saying who they're backing (22%, about 1 in 5), 21 newcomers with news, 74 plain.
  - 16 seasons driven by advanceGame alone (11 seated the player): 75 approaches, 2 backing, 10 news, 63 plain (the player plays no social game there, so most jurors' edges sit near the baseline and they lean to nobody).
- **Gate:** `tests/unit/juryApproach1782.test.ts` plays on the real path, reading every moment prompt once the player is seated. The 0129 scenario "A juror with fresh news or a pick to lobby for approaches the player" also runs.
