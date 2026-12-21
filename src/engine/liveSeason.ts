import { seasonQuizFacts, quizFactForRound, quizLine } from "./seasonQuiz";
import type { Agenda } from "./agenda";
import { termsFromWhy, reasonGoalOf, softStackSigned, type StatedReasonRecord, type GoalPull, type RealReason, type StatedReason, type DecisionKind } from "./agendaDecisions";
import type { EntityId } from "../domain/ids";
import type { RandomnessSource } from "../ports/RandomnessSource";
import { SeededRandom } from "../adapters/random/SeededRandom";
import { resolveCompetition, eliminationOrder, CompetitionIntents } from "../domain/competitionOutcome";
import { deduceEvictionVoters, deductionSeed } from "./voteDeduction";
import { questionsAfterVote, type VoteQuestion } from "./voteQuestions";
import { recordClaim, DEDUCED_CLAIM_CONFIDENCE, type BeliefStore } from "./beliefStore";
import type { BondStore } from "./bondRecord";
import type { PlanStore } from "./dealPlans";
import { lapseAssurancesAtRoll } from "./assurances";
import { lapsePactsAtRoll } from "./blocPacts";
import type { CompetitionType, Intent, Competitor, CompetitionResult } from "../domain/competitionOutcome";

/** The competition intents the player may declare (Bible: compete / throw / play-safe), 0006/0034. */
export const COMP_INTENTS: readonly Intent[] = ["compete", "throw", "play-safe"];

/**
 * 0006b — the tunable thresholds for an NPC's derived competition intent (compete / throw / play-safe).
 * Deliberately conservative so throwing/playing-safe stays OCCASIONAL and strategic (a nominee always
 * fights; a high-aggression houseguest always competes). The magnitudes bracket the `ARCHETYPE_AGGRESSION`
 * scale (floater 0.25 / peacemaker 0.3 are the natural throwers; villain/mastermind 0.8+ never lay low)
 * and the `bondStrength` / edge-`threat` reads (baseline ~0.5).
 */
export const COMP_INTENT_THRESHOLDS = {
  /** Below this archetype aggression, a houseguest is a candidate to THROW to a close ally. */
  layLowAggression: 0.4,
  /** …and only when a bond THIS strong to another competitor is in the field (hand THEM the power). */
  throwToAllyBond: 0.72,
  /** Below this aggression, a houseguest is a candidate to PLAY SAFE when read as a target. */
  cautiousAggression: 0.55,
  /** …and only when another competitor holds a threat read on them at least this high (avoid the heat). */
  playSafeThreat: 0.62,
} as const;

/**
 * 0006b — the PURE competition-intent decision for an NPC (compete / throw / play-safe). Kept pure +
 * exported so it is unit-testable in isolation; the live adapter gathers the board/relationship inputs and
 * calls it. OCCASIONAL and strategic by construction (a nominee always fights; a high-aggression houseguest
 * always competes; throwing/playing-safe needs BOTH a lay-low/cautious archetype AND a real board reason).
 */
export function deriveNpcCompIntent(
  p: {
    /** Archetype aggression 0..1 (villain 0.85 ≫ floater 0.25). */
    aggression: number;
    /** On the block this week ⇒ always compete. */
    nominee: boolean;
    /** The strongest bond this NPC holds to ANOTHER competitor in the field. */
    bestAllyBond: number;
    /** The highest threat read ANOTHER competitor holds toward this NPC. */
    maxThreatOnMe: number;
    /** Whether the field holds any other competitor (a lone competitor just competes). */
    hasOthers: boolean;
    /** ORW-577: the holder's own agenda says they want the power (an active win-power goal): they compete rather than throw or play safe. Absent = unchanged. */
    wantsPower?: boolean;
  },
  t: typeof COMP_INTENT_THRESHOLDS = COMP_INTENT_THRESHOLDS,
): Intent {
  if (p.nominee || !p.hasOthers || p.wantsPower === true) return "compete";
  // THROW: a lay-low houseguest hands a very close ally the power and keeps their own head down.
  if (p.aggression < t.layLowAggression && p.bestAllyBond > t.throwToAllyBond) return "throw";
  // PLAY-SAFE: a cautious houseguest a competitor already reads as a real threat avoids painting a bigger target.
  if (p.aggression < t.cautiousAggression && p.maxThreatOnMe > t.playSafeThreat) return "play-safe";
  return "compete";
}
import {
  eligibleForHOH, vetoParticipants, selectableReplacements, evictionVoters,
} from "../domain/eligibility";
import type { WeekState } from "../domain/eligibility";
import type { Stats, NominationRead } from "./season";
import { nominationStrategy, nominationPlan, nominationScore, nominationBaseVals, replacementPick, tallyJury } from "./season";
import { sumVals, whyOption, runnerUp, type DecisionWhy, type WhyOption, type WhySink } from "./decisionWhy";
import type { NpcMemoryLedger } from "./npcMemory";
import type { GrudgeBook } from "./grudges";
import { detectBlocs, blocVoteTerm, blocVotePick } from "./blocs";
import type { Bloc } from "./blocs";
import { DECISION } from "./decisionConstants";
import type { NominationStyle } from "./decisionConstants";
import type { Deal, DealKind } from "../domain/deal";
import type { RelationshipDisposition } from "./relationshipConstants";
import type { RelationshipModel } from "./relationships";
import {
  runFinale as buildFinaleScript, castJuryVote, juryLean, appealEffect, bestAppeal, gameRespectTerm, resumeOfWins, JURY_WEIGHTS,
  FINALE_APPEALS, bitterJurorExtra, bitterByPersonality, mannerLeanOf, type EvictionManner, type FinaleAppeal, type FinaleScript, type JuryRel,
} from "./jury";
import { MANNER_THRESHOLDS, MANNER_GRADING, MEND_TRACE, JURY_ROUNDTABLE } from "./juryConstants";
import { JURY_HOUSE } from "./juryHouseConstants";
import { RELATIONSHIP_CONSTANTS } from "./relationshipConstants";
import { maybeFireTwist, triggeredTwist } from "./reserveTwists";
import type { ReserveTwist, TwistEvent, TwistKind, TwistPlan, TwistSignals } from "./reserveTwists";
import type { NpcMindsAuthored } from "./npcMindsAuthored";
import type { MoodCause } from "./innerLife";
import { jurorProfile, profileOfArchetype, profiledLean, profiledWeights, type JurorArchetype } from "./jurorProfile";
import { drawCompetition, competitionById, COMPETITION_LIBRARY, COMPETITION_LIBRARY_PLUS } from "./competitionLibrary";
import type { CompetitionDef, CompetitionFormat, CompetitionPhase } from "./competitionLibrary";
import { GEN_COMPETITION_BOUNDS } from "./genCompetitionConstants";
import {
  deriveFailureFact, priorWipeoutCount, appendWipeoutHistory,
  type WipeoutFailureFact, type WipeoutHistoryEntry,
} from "./wipeoutReel";
import {
  phaseForHour, bedtimeDepthFor, restDeficitForDepth, emergentBedtimeHour, wakeHourAfterBed, DAY_START, WAKE_HOUR, DAY_END_HOUR, type TimeOfDay,
} from "./timeOfDay";
import { CLOCK, NAP, LONG_NIGHT_BEAT_SCALE } from "./sleepConstants";

/**
 * The LIVE weekly loop (feature 0011, wired into the running game). Unlike
 * `playSeason` — a one-shot pure simulation used for outcome tests — this advances
 * the season ONE beat at a time so the player can live inside it, and PAUSES at the
 * player's own decision points (nominate, use the veto, name a replacement, cast an
 * eviction vote). It is pure and seed-deterministic: NPC choices are
 * relationship-driven (threat/trust), competitions are engine-decided (the player
 * is never protected — anti-sycophancy), and the legality rules (0005) are reused
 * verbatim from `domain/eligibility`. The Vault never enters here.
 */
export type Beat =
  | "hoh-competition" | "nominations" | "veto-competition"
  | "veto-ceremony" | "eviction" | "final-eviction" | "finale" | "complete"
  // the witnessed veto chip-draw ceremony (E35) — emitted on BeatEvent only; the structural
  // beat stays `veto-competition` (the draw is its first stage, the comp its second).
  | "veto-draw"
  // 0128 - the end of Part 1 or Part 2 of the THREE-PART Final HOH (flag-gated): emitted on BeatEvent only; the structural beat stays `hoh-competition` until
  // Part 3 crowns the Final HOH (that crown keeps the `hoh-competition` key, so the HOH win still folds its consequence).
  | "final-hoh-part"
  // a single STAGED elimination round (0006 staged-rounds evolution) — emitted on BeatEvent only; the
  // structural beat stays `hoh-competition`/`veto-competition`. The CROWN event keeps the comp beat key
  // (so the HOH/veto win still folds its consequence); only the per-round drops carry this distinct key.
  | "comp-elimination"
  // a sealed reserve twist firing (0025/B53): the production reveal that opens a twist night.
  | "twist-reveal"
  // the reactive battle-back (0025 redesign): recently-evicted jurors compete; one re-enters the game.
  | "battle-back"
  // finale sub-loop events (0037) — emitted on BeatEvent only; never a structural `s.beat`.
  | "finale-reveal" | "finale-result"
  // eviction sub-loop events (0047) — emitted on BeatEvent only; the staged reveal/goodbye/result.
  | "eviction-reveal" | "eviction-goodbye" | "eviction-result"
  // the evictee's exit interview (0130) — emitted on BeatEvent only; a presentation/retrospective beat
  // that draws NO rng and mutates NO seeded state (the NPC stance is a read of the already-fixed manner;
  // the record feeds only the 0048 retrospective), so it never perturbs the seeded trajectory.
  | "exit-interview"
  // 0133 — the early-evicted player's spectator choice and finale-night interview: presentation/record-only
  // beats (no rng, no fold, no clock tick) — see INERT_BEATS.
  | "spectator-choice" | "finale-interview"
  // the player's voluntary walk-out (0061) — a recorded, witnessed, non-hidden exit event; emitted
  // on BeatEvent only (the structural transition is the player's removal + the terminal `selfEvicted`).
  | "self-eviction"
  // the HOH→nominations night-gate (#1320, ADR 0006 pacing): a diegetic "the house turns in; a new
  // day dawns" beat inserted BETWEEN the HOH crown and the nominations, so nominations land the NEXT
  // in-fiction day (the canonical Day-1-HOH → Day-2-noms cadence) instead of the same moment. Emitted
  // on BeatEvent only (the structural beat stays `nominations`); INERT — it crosses the clock itself
  // (see `crossToNextDay`) and carries no rng/fold/soul inflection. GATED behind the clock pacing, so
  // it never fires in the calibration harness / a clock-off game ⇒ byte-identical.
  | "day-break";

/**
 * The INERT, presentation-only beats (0006 staged-rounds): a per-round staged-competition DROP. It
 * carries NO rng, NO consequence fold, NO soul inflection (it falls through every commit side-effect
 * switch) — pure re-telling of an already-fixed outcome (see `advanceCompetition` /
 * `stagedTrajectoryNeutral`). The crown keeps its comp beat key (so its consequence still folds) and
 * is NOT inert. Callers that gate substantive side-effects (e.g. the ADR-0006 clock, #537) consult this
 * so an inert reveal can never perturb game state the same way it can never perturb the seeded stream.
 *
 * `exit-interview` (0130) joins the set: it is a presentation-only producer sit-down (no rng, no fold —
 * the NPC stance is a read of the already-fixed manner, the record feeds only the 0048 retrospective), so
 * it must NOT advance the ADR-0006 clock either — an extra eviction-night tick would shift fatigue/rest
 * into later competitions when time-of-day is enabled, contradicting the feature's no-seeded-state contract.
 */
const INERT_BEATS: ReadonlySet<Beat> = new Set<Beat>(
  ["comp-elimination", "day-break", "exit-interview", "spectator-choice", "finale-interview"]);

/** Whether a beat is an inert, presentation-only staged reveal (no rng / no fold / no clock advance). */
export function isInertBeat(beat: Beat): boolean {
  return INERT_BEATS.has(beat);
}

/**
 * ORW-281 slice 4a - the GENERIC staged ceremony (Ryne 2026-11-11: every ceremony is play by play like a comp, each decision its own step and its own message).
 * Modelled on how comps stage: the OUTCOME is decided ONCE up front (same seeded draws, same order as the one-beat resolution), then PLAYED OUT as steps that are
 * presentation-only (no rng, no fold of their own). `steps` is the ordered step-id list for the kind (`CEREMONY_STEPS`); `at` is the open step (0-based); exactly one
 * step is open at a time, surfaced as `s.pending` (a binding step is the kind's existing pending; a watch step is the `ceremony-step` pending). `hold` is the kind for the
 * WHOLE ceremony so the house event stays in session between steps. 4b-4d plug in by adding a row to `CEREMONY_STEPS` / `CEREMONY_STEP_TEXT`, not new machinery.
 * `outcome` is ENGINE-ONLY until the step that publishes it (it is never projected).
 */
export type CeremonyKind = "nominations" | "veto-draw" | "veto-ceremony" | "eviction" | "final-eviction";
export interface CeremonyProgress {
  kind: CeremonyKind;
  hold: CeremonyKind;
  steps: string[];
  at: number;
  outcome?: { nominees: [EntityId, EntityId]; target?: EntityId; fromPlayer?: boolean };
  /** ORW-281 4b: the veto DRAW's outcome, decided once up front (ENGINE-ONLY until the 'field' step publishes it; never projected). `hc` is present when the Houseguest's-Choice chip was drawn (`candidates` = the player's options when the PLAYER holds it; `picked` = the NPC holder's pick or, later, the player's). */
  draw?: { compId: string; compName: string; field: EntityId[]; hc?: { holder: EntityId; candidates: EntityId[]; picked?: EntityId } };
  /** ORW-281 4c: the VETO CEREMONY's outcome, decided once (up front for an NPC holder, at the 'decide' step for the player) - ENGINE-ONLY until the 'result' step publishes it; never projected. `fromPlayer`: the player (HOH) named the replacement (so no assurance fold, as before). */
  vetoOutcome?: { used: boolean; saved?: EntityId; replacement?: EntityId; fromPlayer?: boolean };
  /** ORW-291 (C): the FINAL HOH's eviction, decided once (up front for an NPC Final HOH by the same read as the one-beat path - no rng; at the 'choose' step for the player) - ENGINE-ONLY until the 'result' step publishes it; never projected. */
  finalEvictee?: EntityId;
  /** ORW-1195 (Ryne's ruling 2026-12-01): the third-place houseguest's send-off, recorded when the 'result' step commits the eviction and played out by the 'goodbye' / 'exit-interview' steps that follow it. */
  sendOff?: { evictee: EntityId; goodbyes: Array<{ sender: EntityId; tone?: GoodbyeTone }>; stance?: ExitStance; crowd?: import("./audience").CrowdReaction };
}
/** The Vault-free step handle every ceremony pending / advance result carries (`step` is 1-based). */
export interface CeremonyRef { kind: CeremonyKind; step: number; of: number | null; stepId: string }
/** Step lists per kind. */
export const CEREMONY_STEPS: Record<CeremonyKind, { withChoice: string[]; npc: string[] } | undefined> = {
  nominations: { withChoice: ["hoh-speech", "choose", "named"], npc: ["hoh-speech", "named"] },
  "veto-draw": { withChoice: ["chips", "choice", "field"], npc: ["chips", "field"] }, "veto-ceremony": { withChoice: ["convene", "decide", "result"], npc: ["convene", "result"] }, "final-eviction": { withChoice: ["choose", "result", "goodbye", "goodbye", "exit-interview"], npc: ["decision", "result", "goodbye", "goodbye", "exit-interview"] }, eviction: { withChoice: ["speeches", "votes", "result"], npc: ["speeches", "votes", "result"] }, // 4d: speeches is the one WATCH step; votes/result ride the existing s.eviction stages. 4c: a "replacement" step is spliced in before "result" when the PLAYER (HOH) must name it; 4d add their step lists here
};
/** Binding steps (answered by `submitDecision` with the kind's existing pending); every other step id is a WATCH step. */
export const CEREMONY_BINDING: ReadonlySet<string> = new Set(["nominations/choose", "veto-draw/choice", "veto-ceremony/decide", "veto-ceremony/replacement", "final-eviction/choose"]);
/** The Vault-free line a WATCH step shows (public names via `{hoh}` and the step id only - never an outcome ahead of the engine). 4b-4d just add rows. */
export const CEREMONY_STEP_TEXT: Record<string, string> = {
  "nominations/hoh-speech": "{hoh} is about to name the nominees",
  "nominations/named": "The nominees have been named: {nominees}", // ORW-703: named only at this step, after the engine committed them (s.nominees is set when it opens)
  "veto-draw/chips": "The chips for the Power of Veto are being drawn",
  "veto-draw/field": "The Power of Veto players are set: {field}",
  "eviction/speeches": "The nominees plead their case and the house gathers for the vote",
  "eviction/votes": "The votes are read, one ballot at a time", // the player's own ballot card (a binding pending); a row so the step list stays complete
  "eviction/ballot": "A ballot is read", // ORW-291 (B): one step per ballot, anonymized (the beat names the nominee, never the voter, never a running tally)
  "eviction/result": "The vote is decided", // likewise - never names the evictee
  "final-eviction/decision": "{hoh} has made the decision - the Final 2 is about to be set", // never names the evictee ahead of the engine
  "final-eviction/result": "The Final 2 is set",
  "final-eviction/goodbye": "The houseguests leave the evicted houseguest their goodbye messages", // ORW-1195: never names the tone ahead of the beat
  "final-eviction/exit-interview": "The evicted houseguest sits down with the producers for their exit interview",
  "veto-ceremony/convene": "{hoh} has called the house together for the Veto Ceremony",
  "veto-ceremony/result": "The Veto Ceremony is over - the nominees are: {nominees}",
};
export function ceremonyRef(s: LiveSeasonState): CeremonyRef | null {
  const c = s.ceremony;
  return c ? { kind: c.kind, step: c.at + 1, of: c.steps.length, stepId: c.steps[c.at]! } : null;
}

/** Ceremonies stage play by play ONLY for a game a person is PLAYING and who is still in the house (a spectator's fast-forward and every headless sim keep the one-beat resolution). */
function stagesCeremonies(s: LiveSeasonState, ctx: SeasonCtx): boolean {
  return s.playedGame === true && !s.spectator && s.active.includes(ctx.player);
}

/**
 * ORW-291 (B): the eviction ceremony plays ONE BALLOT per step. Rebuild the step list as speeches -> [votes: the player's own card] -> ballot x N -> result (N = the number of voters, public).
 * Presentation only: no rng, the reveal order/tally are decided elsewhere. Called when the ceremony opens and again when the ballots are fixed; `at` is preserved.
 */
function syncBallotSteps(c: CeremonyProgress, ballots: number, playerVotes: boolean): void {
  c.steps = ["speeches", ...(playerVotes ? ["votes"] : []), ...Array<string>(ballots).fill("ballot"), "result"];
}

/** Open the ceremony's current step as `s.pending`; the step that PUBLISHES the outcome (`named`) applies it and returns the beat. */
function openCeremonyStep(s: LiveSeasonState, ctx: SeasonCtx): BeatEvent | null {
  const c = s.ceremony!;
  const id = c.steps[c.at]!;
  if (CEREMONY_BINDING.has(`${c.kind}/${id}`)) {
    if (c.kind === "veto-draw") s.pending = { kind: "houseguests-choice", by: ctx.player, options: [...c.draw!.hc!.candidates] };
    else if (c.kind === "veto-ceremony" && id === "decide") s.pending = { kind: "veto-decision", by: ctx.player, nominees: s.nominees!, saveable: selectableReplacements(weekState(s, ctx)).length > 0 ? [...s.nominees!] : [] };
    else if (c.kind === "veto-ceremony") s.pending = { kind: "replacement", by: ctx.player, saved: c.vetoOutcome!.saved!, options: replacementOptions(s, ctx, c.vetoOutcome!.saved) };
    else if (c.kind === "final-eviction") { const r = s.active.filter((h) => h !== s.hoh) as EntityId[]; s.pending = { kind: "final-eviction", by: ctx.player, options: [r[0]!, r[1]!] }; }
    else s.pending = { kind: "nominations", by: ctx.player, options: s.active.filter((h) => h !== ctx.player), pick: 2 };
    return null;
  }
  let ev: BeatEvent | null = null;
  if (c.kind === "veto-draw" && id === "field") { // the step that PUBLISHES the draw: commit exactly what the one-beat resolution would have
    const d = c.draw!;
    const hc = d.hc;
    s.vetoComp = d.compId;
    s.vetoField = [...d.field, ...(hc?.picked !== undefined && !d.field.includes(hc.picked) ? [hc.picked] : [])];
    const hcNote = hc?.picked !== undefined ? ` — ${hc.holder} draws Houseguest's Choice and picks ${hc.picked}` : "";
    ev = { beat: "veto-draw", content: `the veto players are drawn for ${d.compName}: ${s.vetoField.join(", ")}${hcNote}`, participants: [...s.vetoField] };
  }
  if (c.kind === "veto-ceremony" && id === "result") { // the step that PUBLISHES the veto ceremony: commit exactly what the one-beat resolution would have
    const o = c.vetoOutcome!;
    const holder = s.vetoHolder!;
    s.beat = "eviction";
    if (!o.used) {
      s.vetoUsed = false; s.finalNominees = [s.nominees![0], s.nominees![1]];
      ev = { beat: "veto-ceremony", content: `${holder} does not use the veto`, participants: [holder] };
    } else {
      s.vetoUsed = true; s.saved = o.saved; s.replacement = o.replacement;
      s.finalNominees = [otherNominee(s), o.replacement!];
      ctx.assuranceNominated?.(s.hoh!, o.replacement!); // B4 review fix, as in resolveReplacement; ORW-615: the player HOH's own replacement settles their assurances too
      ev = {
        beat: "veto-ceremony",
        content: `${holder} uses the veto on ${holder === o.saved ? "themselves" : o.saved}; ${s.hoh} names ${o.replacement} as the replacement`,
        participants: [holder, o.saved!, s.hoh!, o.replacement!],
      };
    }
  }
  if (c.kind === "final-eviction" && id === "result") { // ORW-291 (C): the step that PUBLISHES the Final HOH's eviction: commit exactly what the one-beat path would have
    const evictee = c.finalEvictee!;
    ev = { beat: "final-eviction", content: `${s.hoh} evicts ${evictee}, setting the Final 2`, participants: [s.hoh!, evictee] };
    const sendOff = applyEviction(s, evictee, ctx, [s.hoh!]);
    if (s.pending || s.finished) { s.ceremony = undefined; return ev; } // any pending the commit raised stands
    if (sendOff) c.sendOff = sendOff; // ORW-1195: the goodbyes (one per finalist left, always two) and the exit interview follow the result, on finale night
    else c.steps = c.steps.slice(0, c.at + 1);
  }
  if (c.kind === "final-eviction" && c.sendOff && id === "goodbye") { // ORW-1195: one goodbye message per remaining finalist (already folded into the manner when the result committed)
    const k = c.steps.slice(0, c.at + 1).filter((x) => x === "goodbye").length - 1; // the nth goodbye step
    const g = c.sendOff.goodbyes[k]!;
    if (g.sender === ctx.player) { s.pending = { kind: "goodbye-message", by: ctx.player, evictee: c.sendOff.evictee, tones: [...GOODBYE_TONES] }; return null; } // E34: the engine never authors the player's goodbye
    ev = { beat: "eviction-goodbye", content: `${g.sender} leaves ${c.sendOff.evictee} a ${g.tone} goodbye message`, participants: [g.sender, c.sendOff.evictee] };
  }
  if (c.kind === "final-eviction" && c.sendOff && id === "exit-interview") {
    if (c.sendOff.evictee === ctx.player) { s.pending = { kind: "exit-interview", by: ctx.player, evictee: ctx.player, stances: [...EXIT_STANCES] }; return null; } // the player evictee's interview is their own decision
    ev = { beat: "exit-interview", content: exitInterviewContent(c.sendOff.evictee, c.sendOff.stance!, c.sendOff.crowd), participants: [c.sendOff.evictee] };
  }
  if (c.kind === "nominations" && id === "named") {
    const [a, b] = c.outcome!.nominees;
    // ORW-615: the player HOH's own nominations settle the player's casual assurances exactly as an NPC HOH's do (nominating someone you told "you're safe" breaks it)
    if (ctx.assuranceNominated) for (const n of [a, b]) ctx.assuranceNominated(s.hoh!, n);
    ctx.assuranceKeptAtNominations?.(s.hoh!, [a, b]);
    s.nominationTarget = c.outcome!.target;
    s.nominees = [a, b]; s.beat = "veto-competition";
    ev = { beat: "nominations", content: `${s.hoh} nominates ${a} and ${b}`, participants: [s.hoh!, a, b] };
  }
  s.pending = { kind: "ceremony-step", by: s.hoh ?? ctx.player, binding: false };
  return ev;
}
/** One Continue on a watch step: close the ceremony after its last step, else open the next. No rng. */
function stepCeremony(s: LiveSeasonState, ctx: SeasonCtx): BeatEvent | null {
  const c = s.ceremony;
  s.pending = undefined;
  if (!c) return null;
  c.at += 1;
  if (c.at >= c.steps.length) { s.ceremony = undefined; return null; }
  return openCeremonyStep(s, ctx);
}

/** A player decision the live loop is blocked on until `applyDecision` resolves it. */
export type PendingDecision =
  | { kind: "nominations"; by: EntityId; options: EntityId[]; pick: 2 }
  // ORW-281 slice 4a: a NON-BINDING watch step of a staged ceremony (answered by `advanceGame`, never `submitDecision`). Played games only.
  | { kind: "ceremony-step"; by: EntityId; binding: false }
  | { kind: "veto-decision"; by: EntityId; nominees: [EntityId, EntityId]; saveable: EntityId[] }
  // --- competition intent (B46/audit B5): the player declares compete/throw/play-safe before a comp ---
  | { kind: "comp-intent"; by: EntityId; comp: "hoh-competition" | "veto-competition" }
  // --- STAGED competition round (0006 staged-rounds evolution): the player declares their approach for
  // THIS elimination round, seeing who is still in. Committed BEFORE the round resolves (anti-sycophancy);
  // once the round resolves it is locked — adaptation happens forward (the next round), never backward. ---
  | { kind: "comp-round"; by: EntityId; comp: "hoh-competition" | "veto-competition"; round: number; stillIn: EntityId[]; binding: boolean }
  // --- "Houseguest's Choice" (0046/B45): the player drew the chip and picks the sixth veto player ---
  | { kind: "houseguests-choice"; by: EntityId; options: EntityId[] }
  | { kind: "replacement"; by: EntityId; saved: EntityId; options: EntityId[] }
  | { kind: "eviction-vote"; by: EntityId; nominees: [EntityId, EntityId] }
  // --- player-HOH tie-break (0046/B44): the player breaks a tied eviction vote ---
  | { kind: "tie-break"; by: EntityId; nominees: [EntityId, EntityId] }
  // --- Final 3 (0045): the final HOH personally evicts one of the other two ---
  | { kind: "final-eviction"; by: EntityId; options: [EntityId, EntityId] }
  // --- eviction night (0047/E34): the player's own goodbye message to the evictee ---
  | { kind: "goodbye-message"; by: EntityId; evictee: EntityId; tones: GoodbyeTone[] }
  // --- exit interview (0130): the player, as the EVICTEE, answers the producers in their own words/posture ---
  | { kind: "exit-interview"; by: EntityId; evictee: EntityId; stances: ExitStance[] }
  // --- early eviction (0133): the pre-jury evictee chooses to skip to the finale or keep watching ---
  | { kind: "spectator-choice"; by: EntityId; modes: SpectatorMode[]; /** E-1: a re-raised card (watch → skip) — its card text differs so the FE's per-card idempotency key can never replay the first answer. */ again?: true }
  // --- early eviction (0133): the pre-jury evictee's finale-night interview (posture + optional words) ---
  | { kind: "finale-interview"; by: EntityId; stances: ExitStance[] }
  // --- finale (0037) ---
  | { kind: "finale-statement"; by: EntityId }
  | { kind: "finale-answer"; by: EntityId; juror: EntityId; appeals: FinaleAppeal[] }
  // --- finale (0037/E37): the player-JUROR's own question to a finalist (scoreless free text) ---
  | { kind: "juror-question"; by: EntityId; finalist: EntityId }
  | { kind: "juror-vote"; by: EntityId; finalists: [EntityId, EntityId] }
  // --- self-eviction (0061): the player-level/OOC confirmation to voluntarily walk out / quit. It is
  // raised by an intent-to-leave and lives ALONGSIDE (never overriding) a ceremony pending, so it is
  // legal at any beat and corrupts no in-flight ceremony. Only an explicit confirm resolves it. ---
  | { kind: "self-evict"; by: EntityId }
  // --- secret veto (0025 reactive redesign): the player secretly holds a one-time SAFETY and is on
  // the block this week — their choice to play it (pull themselves off) or hold it. Player-agency only;
  // an NPC holder is resolved by the engine. ---
  | { kind: "secret-veto"; by: EntityId; nominee: EntityId };

/** Which stage of the live finale sub-loop (0037) we are advancing. */
export type FinaleStage = "statements" | "questions" | "vote" | "reveal";

/**
 * The live finale sub-state machine (0037). Carries the engine's script plus the per-step
 * cursor and the recorded appeals, so the finale can pause for player decisions, resume after
 * a restart (0030), and reveal votes one at a time in agreement with a precomputed tally.
 * Vault-free by construction (ids only — no leans/tallies until reveal).
 */
export interface FinaleProgress {
  stage: FinaleStage;
  finalists: [EntityId, EntityId];
  jury: EntityId[];
  script: FinaleScript;
  /** Cursor into `script.statements` (statements stage). */
  statementIx: number;
  /** Cursor into `script.questions` (questions stage). */
  questionIx: number;
  /** The appeal each finalist made to each juror: appeals[finalist][juror]. */
  appeals: Record<EntityId, Record<EntityId, FinaleAppeal>>;
  /** Precomputed votes (juror → finalist) — set once at the start of the vote stage. */
  votes?: Record<EntityId, EntityId>;
  /** Cursor into `script.revealOrder` (reveal stage). */
  revealIx: number;
  /** ORW-1766: the jurors whose ballots were read as the closing tally (the clinching ballot first), because the crowning was recorded at that vote (absent when every ballot was played as a beat). */
  closingJurors?: EntityId[];
}

/** Which stage of the live eviction sub-loop (0047) we are advancing. */
export type EvictionStage = "votes" | "goodbye" | "exit-interview" | "result";

/**
 * The evictee's own public posture on the way out (0130 exit interviews): DERIVED for an NPC from the
 * manner of their eviction (0037 §4.2), the PLAYER's own choice. A grounded reaction — a betrayed
 * houseguest leaves bitter, a blindsided one defiant, a clean exit gracious.
 */
export type ExitStance = "gracious" | "defiant" | "bitter";

/** The legal exit-interview stances offered to the player-evictee (their own words, their own posture). */
export const EXIT_STANCES: readonly ExitStance[] = ["gracious", "defiant", "bitter"];

/** 0133 — how a pre-jury-evicted player follows the rest of the season: skip to the finale or watch the skeleton. */
export type SpectatorMode = "watch" | "skip";
export const SPECTATOR_MODES: readonly SpectatorMode[] = ["watch", "skip"];

/**
 * 0133 — ONE public line per completed week, built at the week's roll from PUBLIC ceremony facts only (HOH,
 * nominees, veto holder/use, who left, jury size so far). Recorded on every season (no rng, no fold) so a
 * spectating player's "watch" is the engine's own condensed record — nothing is told that is not recorded.
 */
export interface WeekDigest {
  week: number;
  hoh: EntityId | null;
  nominees: EntityId[];
  vetoHolder: EntityId | null;
  vetoUsed: boolean;
  evictee: EntityId | null;
  juryCount: number;
  /** ORW-691: the replacement nominee the HOH named after a veto save (kept for the post-crown edit; absent otherwise). */
  replacement?: EntityId;
  /** ORW-1782: the nominee the veto saved (public; `nominees` holds the FINAL pair, so without it the HOH who named them drops off the record). Absent otherwise. */
  saved?: EntityId;
}

/** The first `castSize − 11` evictions are pre-jury; the next 9 form the jury (cast size is conserved). */
export function preJuryEvictionCount(s: { evictionOrder: EntityId[]; active: EntityId[] }): number {
  return Math.max(0, s.evictionOrder.length + s.active.length - 2 - 9);
}

/** Is `id` out of the game BEFORE the jury formed (a pre-jury evictee)? Self-eviction is judged by the caller. */
export function isPreJuryEvictee(s: { evictionOrder: EntityId[]; active: EntityId[]; jurorIds?: EntityId[] }, id: EntityId): boolean {
  return s.evictionOrder.includes(id) && !jurorsOf(s).includes(id);
}

/** ORW-1087: the jurors seated so far, in eviction order, read from the stable `jurorIds` fact (positional only for a save that predates it). */
export function jurorsOf(s: { evictionOrder: EntityId[]; active: EntityId[]; jurorIds?: EntityId[] }): EntityId[] {
  const ids = s.jurorIds;
  if (!ids) return s.evictionOrder.slice(preJuryEvictionCount(s));
  return s.evictionOrder.filter((h) => ids.includes(h));
}

/**
 * The live eviction sub-state machine (0047): the weekly eviction staged like the finale (0037) —
 * the votes are revealed ONE AT A TIME in a seeded order (revealed-only tally), then an evictee
 * goodbye + goodbye messages whose tone folds into the evictee's manner (jury management, 0014).
 * The engine already decided the tally; this only choreographs the reveal. Vault-free by construction
 * (ids only; the evictee is not named until the last vote lands). Persisted + restart-safe (0030).
 */
export interface EvictionProgress {
  stage: EvictionStage;
  nominees: [EntityId, EntityId];
  /** The voters in the seeded order their votes are read. */
  revealOrder: EntityId[];
  /** Each voter's already-decided vote (voter → the nominee they voted to evict). */
  voteOf: Record<EntityId, EntityId>;
  /** Cursor into `revealOrder` (votes stage). */
  revealIx: number;
  /** The evicted houseguest — set only once the LAST vote is read (the tally + any HOH tie-break). */
  evictee?: EntityId;
  /** The seeded houseguests who leave a goodbye message, in order. */
  goodbyeFrom: EntityId[];
  /** Cursor into `goodbyeFrom` (goodbye stage). */
  goodbyeIx: number;
  /**
   * 0130 — set once the evictee's exit interview has been given (the single beat in the exit-interview
   * stage). Prevents re-emitting it on the advance that transitions the stage to `result`.
   */
  exitInterviewDone?: boolean;
}

/**
 * The live STAGED competition sub-state machine (0006 staged-rounds evolution). An endurance-style
 * comp is a sequence of ELIMINATION rounds over the still-in field until one remains (the winner).
 * Each round, if the player is still in, the loop PAUSES for their per-round approach
 * (compete/play-safe/throw) — committed BEFORE the round resolves, then locked (anti-sycophancy:
 * adaptation is forward-only, never a retroactive re-label). The engine resolves each round from the
 * structured selection (never prose), eliminates the lowest-scoring houseguest, and re-asks as the
 * field narrows. NPCs choose their per-round approach by soul motivation (relationship-driven, as
 * comp decisions already are; for now: always compete). Persisted + restart-safe (0030). Vault-free
 * by construction (ids only; no score, lean, or hidden number is ever stored here).
 */
/** ORW-269 - how hard a competitor was SEEN to fight in a round (what a witness could see; no number, no hidden stat). */
export type CompEffort = "all-out" | "steady" | "light";
/** Per competitor: rounds they were in, and rounds they were seen all-out. */
export type CompEffortTally = Record<EntityId, { rounds: number; hard: number }>;

export interface CompetitionProgress {
  /** Which competition this stages — for the resume after a per-round pause + the right beat transition. */
  comp: "hoh-competition" | "veto-competition";
  /** ORW-269: the visible-effort tally so far (played games only; absent otherwise). Observability only - never read by the outcome. */
  effort?: CompEffortTally;
  /** ORW-269: the player's approach as first committed this comp (consumed from `compIntent` at the first reveal), so later rounds still show how they carried themselves. */
  playerApproach?: "compete" | "throw" | "play-safe";
  /** The competition type (0006/0042) — the resolution math's governing aptitude. */
  type: CompetitionType;
  /** The FULL original field that began the comp — surfaced on the crown event so the existing
   *  comp-loss inflection (the contested field) is preserved (engine bookkeeping; public ceremony fact). */
  field: EntityId[];
  /** Who is STILL IN (the field this round competes over). Shrinks by one each resolved round. */
  stillIn: EntityId[];
  /** 1-based round counter — drives the per-round seeded rng fork (restart-stable) + the decision surfaced. */
  round: number;
  /** The houseguests eliminated so far, in drop order (engine bookkeeping; never crosses the wall). */
  eliminated: EntityId[];
  /** ORW-1189: the exits a narrator reply has VOICED, marked by the front end after the reply (`markCompetitionVoiced`); persisted with the competition, so a restart mid-competition keeps what was told. Absent until the first reply ends. */
  voiced?: EntityId[];
  /**
   * The CALIBRATED winner of this competition (anti-sycophancy, the 0006 single-outcome authority).
   * The outcome is decided ONCE, up front, by the EXACT pre-staging single-shot resolution: the comp
   * def is drawn and `resolveCompetition` rolls over the FULL field directly on the fresh per-beat rng,
   * with the player's committed approach — BYTE-IDENTICAL to the non-staged model for the same seed,
   * so the full game trajectory (every winner, eviction, jury reach) is unchanged. The staged rounds
   * are a RE-TELLING of this outcome; they can never overturn it. Set the moment the comp resolves.
   */
  winner?: EntityId;
  /**
   * The pre-computed VISIBLE ELIMINATION ORDER of the LOSERS (everyone but `winner`), the drop drama —
   * derived PURELY from the single roll's scores (`eliminationOrder`, consuming ZERO randomness), so it
   * can never perturb the winner OR any downstream seeded roll. The per-round loop reveals one entry at a
   * time; `winner` is never in this list, so the crown survives every round by construction. Empty until
   * the outcome is decided.
   */
  dropOrder?: EntityId[];
  /**
   * C1 (#1788, Q8 hybrid greenlight) — the Wipeout Reel: a seeded, archetype-flavored `failureStyle`
   * fact per DROPPED entrant in `dropOrder` (never the winner), computed ONCE at `beginStaged` from a
   * stream FORKED after the single up-front outcome-fixing roll — PRESENTATION ONLY, so `dropOrder`/
   * `winner`/every downstream seeded draw stay byte-identical (`stagedTrajectoryNeutral.test.ts`).
   * Vault-free by construction (ids + composed strings only). Present only when `ORWELL_WIPEOUT_REEL`
   * is on; absent ⇒ the pre-feature `comp-elimination` content stands untouched.
   */
  failureStyles?: Record<EntityId, WipeoutFailureFact>;
  /**
   * L-F4 (#1743) — the theme's live-varying INPUTS, FROZEN at draw/stage time. The 0125 seeded-theme
   * skin the adapter lays over the library floor is a pure function of (gameSeed, phase, week, cycle);
   * `week` is stable across a comp, but the twist `cycle` (0, or 1 while a double-eviction twist is
   * "running") can flip MID-comp, which would silently re-skin an in-progress competition round to round
   * (the L-F4 finding's twist-phase variant). Freezing both here pins the resolved name/premise for the
   * comp's whole duration — the adapter reads these instead of the live `week`/`twist`. Absent on a legacy
   * save (or when themes are off) ⇒ the adapter falls back to live resolution (back-compat, byte-identical
   * when the twist never changes). Seed-NEUTRAL projection inputs — no rng, no fold. Vault-free.
   */
  themeWeek?: number;
  themeCycle?: number;
  /**
   * L-F4 (#1743) — the presentation SOURCE decision, FROZEN at draw. #1400 model fiction is authored a
   * turn or more AFTER the roll stages (the model dresses a decided result), so a first-fiction write-back
   * that lands mid-comp would otherwise flip the name/premise from the seeded theme to the authored one
   * PART-WAY through the comp — the same flip-flop this feature prevents. This pins the choice at draw:
   * `true` only if VALIDATED fiction already existed when the comp staged (in practice only after a reload
   * of a comp whose fiction was authored before the save); `false` ⇒ the comp is committed to the frozen
   * seeded theme for its whole duration and a LATE fiction is still stored (its per-drop lines ride the
   * `comp-elimination` beats) but never re-skins the active comp's name/premise. Absent on a legacy save ⇒
   * live resolution (back-compat). Seed-NEUTRAL. Vault-free.
   */
  themeAuthored?: boolean;
}

/**
 * Feature #1400 — GENERATIVE COMPETITION DESIGN. The MODEL-AUTHORED presentation for the current
 * staged competition, validated against the engine's ALREADY-FIXED `dropOrder` and stored so it can
 * be re-told round by round. This is PRESENTATION ONLY — it dresses a decided result and can never
 * touch it: the winner + drop order were fixed up front by the single calibrated `resolveCompetition`
 * roll (`beginStaged`), and every id in `eliminations` is validated to equal `dropOrder` EXACTLY
 * (`validateCompetitionFiction`) before this is ever stored. Absent ⇒ the deterministic 0042 library
 * floor stands, byte-identical to the pre-feature model. Cleared when the comp crowns. Vault-free by
 * construction (ids + public flavor only; no score/lean/number). Persisted with the season (0030).
 */
export interface CompetitionFiction {
  /** Which staged comp this dresses (matched against `s.competition.comp` at render time). */
  comp: "hoh-competition" | "veto-competition";
  /** The week it was authored for (a staleness guard so a late write-back never dresses the wrong comp). */
  week: number;
  /** The invented competition theme/name (e.g. "The Gauntlet of Whispers"). */
  theme: string;
  /** The staging premise — how the comp is set up + played (overrides the 0042 library premise). */
  premise: string;
  /** Optional "how a win reads" line (overrides the library's `winReads`). */
  winReads?: string;
  /**
   * The per-elimination fiction, ORDERED, one entry per `dropOrder` entry — validated to name the SAME
   * ids in the SAME order as the engine's fixed drop order. The reveal loop looks each dropped id up
   * here (by id) to compose that round's `comp-elimination` content; a batched round joins its lines.
   */
  eliminations: Array<{ id: EntityId; fiction: string }>;
}

/** ORW-611 follow-up: what a speech step aimed at the player says (engine-only; the claim is made when the houseguest steps up). */
export interface AimedSay { kind: string; about?: string; truthful: boolean; salt: string }

export interface LiveSeasonState {
  week: number;                 // 1-based HOH reign
  beat: Beat;                   // the next beat to resolve
  active: EntityId[];
  /** 0128 (flag-gated, persisted 0030): the THREE-PART Final HOH's live-or-next part (1|2|3), and the Part 1 / Part 2 winners once decided. Absent everywhere else. */
  finalHohPart?: 1 | 2 | 3;
  p1Winner?: EntityId;
  p2Winner?: EntityId;
  /**
   * FEATURE 0111 — THE CHAMPAGNE CIRCLE (the premiere's opening GATHERED set-piece). Reuses the 0106
   * whole-house-event machinery: `"gathered"` = the game has convened the whole house in the living
   * room for the champagne toast, so `houseEventInSession()` reports a `champagne-circle` event — the
   * player is PINNED (movePlayer no-ops) and `whereabouts()` shows the whole house co-present, so the
   * narrator cannot stage the toast elsewhere and cannot fire it while the player is away. `"done"` =
   * the toast has resolved (the model's first `advanceGame`); the player un-pins into free-roam premiere
   * (bedroom pick, settling in) — it does NOT auto-advance to the first HOH. Cleared once the premiere
   * ends. Seed-NEUTRAL (a projection flag only — no rng, no fold), so all calibration is byte-identical;
   * absent on a pre-0111 save / outside the premiere ⇒ byte-identical to the pre-feature flow. Persisted
   * with the live state (0030), so a reload mid-toast resumes gathered.
   */
  champagneCircle?: "gathered" | "done";
  /**
   * A9 (`ORWELL_PREMIERE_ENTRANCES`, default ON; `=0` opts out) - the premiere staged as sixteen INDIVIDUAL entrances then the toast.
   * `order` is a seeded side-stream permutation of all 16 ids; `arrived` counts those entered (incl. the player); `spoke`
   * the toast speakers released ("host" or an id). Persisted (0030); ABSENT when the flag is off (byte-identical).
   * Premiere-scoped: cleared the instant the phase leaves "premiere".
   */
  /** ORW-466 (Ryne 2026-11-15): assigned beds - each houseguest's bed and the append-only claim history. A played game only; absent on older saves and headless games. */
  beds?: import("./beds").BedsState;
  /** ORW-672 / 0201: the bed rush (who races for which room, when they reach it, the claims made). Append-only log, monotonic tick; absent unless the rush ran. */
  bedRush?: import("./bedRush").BedRushState;
  /** ORW-466 themes: the season's house theme id (`HOUSE_THEMES`); absent => plain room labels. Set by the themes wiring slice. */
  houseTheme?: string;
  /** ORW-509: the full definition when the season's house was authored by the writer (accepted by `acceptHouseThemeDraft`); re-registered on load so `houseTheme` resolves. Absent for a library theme or none. */
  houseThemeDef?: import("./data/houseThemes").HouseTheme;
  /** ORW-466: the player's recent seasons' house themes (most recent first, bounded), so this season draws a different one. Carried across a confirmed restart. */
  priorHouseThemes?: string[];
  premiereEntrance?: { order: string[]; playerPos: number; arrived: number; stage: "entrances" | "toast" | "done"; spoke: string[]; /** ORW-1573: houseguests a delivered reply showed toasting before the engine released them (append-only); they are never released afterwards. */ toastShown?: string[]; /** ORW-1616: houseguests held back from the release by a DRAFT reading only: NOT in `toastShown` (so they neither close the circle nor count as introduced) and not told (no event, no introduction) until the shown reply confirms them (they join `toastShown`) or does not (they are let go and toast at their own release). */ toastDraft?: string[]; /** ORW-1616: who was in the room when each held toast was voiced (the witnesses the player's shown reply had), kept so a late arrival never learns it */ toastDraftSeen?: Record<string, string[]>; /** ORW-653 / 0205: the houseguests officially introduced at the circle (the player's own id once their slot has come up); append-only. Present only when the meet-the-cast circle is armed. */ introduced?: string[]; /** ORW-997: how many toast speakers the latest release handed over (a release may carry several batches); absent = the old fixed batch. */ lastRelease?: number; /** ORW-1130: houseguests the player already spoke with before the circle (a recorded scene); their toast is not a first introduction. Append-only. */ spokeWithPlayer?: string[]; /** ORW-1140: arrivals a delivered reply has named while the entrances ran (append-only); the circle is not called while a committed arrival is still unnamed. Present only once a narrator echo has been seen. */ voicedArrivals?: string[]; /** ORW-1140: how many times the call to the circle was held for an unvoiced arrival (bounded, so a narrator that never names someone cannot stall the premiere). */ circleHolds?: number; /** ORW-1524: the absolute game minute of production's next release (an arrival, or the call to the circle). Played games with the clock running only. */ nextAt?: number };
  /** ORW-654 / 0206 (`ORWELL_HOUSE_TOUR`): the self-guided tour, armed when a person starts playing during the premiere. `seen` = the rooms the player has stepped into (append-only; the first entry into each is the one-time room card). Absent when the flag is off or the game is headless (byte-identical). */
  houseTour?: import("./houseTour").HouseTourState;
  /** The player's declared intent for the upcoming competition (B46); consumed when it resolves. */
  compIntent?: Intent;
  hoh?: EntityId;
  nominees?: [EntityId, EntityId];
  /**
   * #1948 — the NPC HOH's actual TARGET from nominations (the top strategic read; OFF the block on a
   * backdoor). `replacementPick` branches on this identity instead of inferring pawn-vs-target from scores.
   * Absent for a human HOH's nominations and on a pre-#1948 save ⇒ the score inference, as before. Engine-only,
   * no rng; cleared at the week roll. Persisted with the live state.
   */
  nominationTarget?: EntityId;
  /**
   * 0024 — the NPC MEMORY ledger (`holder → subject → entries`), written only while `ORWELL_NPC_MEMORY` is on (absent
   * otherwise ⇒ flags-off saves are byte-identical). Engine-only; persisted with the live state; never projected.
   */
  npcMemory?: NpcMemoryLedger;
  /** ORW-319 (ORW-253 slice 5): what the utility model wrote at cast time - habits + aim hints per houseguest, and the house culture. Write-once; engine-side. */
  npcMindsAuthored?: NpcMindsAuthored;
  /** ORW-551 / spec 0168: the season's house culture - a seeded blend of a few leans (ids + weights only). Vault-class, engine-only, write-once, drawn only in a played game (ORWELL_HOUSE_CULTURE). Nothing reads it in slice 1. */
  houseLeans?: import("./houseLeans").HouseLeans;
  /** ORW-566 / spec 0183: the identity FLOOR of the house's private habits and alliance names (a pair key or an alliance id -> a name / spot / kind / since). Vault-class, engine-only, hidden, monotonic (write-once), persisted optional; never projected. */
  groupIdentity?: import("./groupIdentity").GroupIdentityStore;
  /** 0172 / ORW-603, ORW-611 (Theme 3 slice 6; VAULT-CLASS, engine-only, persisted, never projected): per NPC alliance id, its hidden group life (roles, inner circle, purpose, private cut orders, a spy, a shadow link). Absent unless ORWELL_GROUP_ROLES drew one. */
  groupLife?: Record<string, import("./groupLife").GroupLife>;
  /** ORW-648 (0211; VAULT-CLASS, engine-only, persisted, never projected): each houseguest's OWN view of the player, one sample per week (the latest of that week; trust and affinity, two decimals). Played games with ORWELL_YOUR_STORY only; read only after the crown. */
  viewOfPlayer?: Record<string, Array<{ week: number; trust: number; affinity: number }>>;
  /** 0172: the last in-game day the group-life pass ran (it runs once a day). */
  groupLifeDay?: number;
  /** ORW-566 part c2 (VAULT-CLASS, engine-only): alliances whose secret name still waits for an authored one (oldest first); the open sealed naming tickets; the last night a batch was issued. */
  namePending?: string[];
  nameTickets?: import("./allianceNaming").NameTickets;
  nameNight?: number;
  /** ORW-566: the absolute in-game hour the last ceremony beat (nominations, veto ceremony, eviction) resolved at; opens the after-ceremony debrief window. Played games only; absent otherwise. Engine-only. */
  lastCeremonyAbsHour?: number;
  /** ORW-561 / spec 0176 part 2: hidden TENURE - hours each houseguest has spent in each room (monotonic, engine-only, never in a projection). A played game only; absent on older saves and headless games. */
  tenure?: import("./territory").Tenure;
  /** 0207 A1 (ORW-658; VAULT-CLASS, engine-only, never projected): the private chemistry ceiling per ORDERED pair (`chem:from>to`), drawn on a keyed side roll; only pairs with any chemistry are stored, and an entry is never removed
   *  (non-degradation). `together`: the house-life stretches each such pair has spent in the same room (monotonic). Played games only; absent otherwise and on older saves. */
  chemistry?: Record<string, number>;
  together?: Record<string, number>;
  /** 0173 (Theme 3 slice 11): the hidden pecking order (coarse tiers), the informal leader and lieutenants, any open vacuum, and the history. VAULT-CLASS, engine-only, monotonic count, never projected. A played game only. */
  status?: import("./hohCourt").StatusRecord;
  /** ORW-610: the player's own recorded talk to the sitting HOH this week (counts as a pitch on the NPC terms). Engine-only; played games only. */
  playerPitch?: import("./hohCourt").PlayerPitchRecord;
  /** ORW-779: this reign's private answer to the player's plea to be left off the block (`pitchAnswer`). A yes stands for the reign; `sincere: false` is a yes the HOH does not mean. Engine-only, never projected. */
  pitchAnswer?: { week: number; hoh: EntityId; agreed: boolean; sincere: boolean };
  /** ORW-317 (ORW-253 slice 4): each NPC's latest mood CAUSE (a settled goal they cared about), with the week it happened. Vault-class; voiced only when the NPC chooses to share it. */
  moodCauses?: Record<EntityId, MoodCause & { week: number; day?: number }>;
  /** 0194 / ORW-626: every other mood CAUSE a houseguest has had (a lie found out, a friend gone, a bad night, a win or loss), append-only. Vault-class; voiced only when the houseguest chooses to say it. Played games only; absent otherwise. */
  moodCauseLog?: import("./moodCauses").MoodCauseEntry[];
  /** ORW-735: the mood causes (goal or logged, by key) each houseguest has already voiced to the player, marked when the shown reply passed the record step. Later looks drop that cause line and keep the mood. Engine-only; keys carry no number. */
  moodCausesVoiced?: Record<EntityId, string[]>;
  /** ORW-735: how many spoken hand-overs of each mood cause (by key) each houseguest has made to the player; the second marks it voiced. Engine-only; never projected. */
  moodCauseHandovers?: Record<EntityId, Record<string, number>>;
  /** 0197 / ORW-631: every lead a houseguest gave the player when asked where someone is (the room they named, whether they misled, how it later resolved by what the player saw). Append-only. Vault-class: the truth and the misled flag are never projected. Played games only; absent otherwise. */
  toldLeads?: import("./toldLeads").ToldLead[];
  /** ORW-686: the evictions whose vote talk has already been had (`week:evictee`, append-only), so a save/restore mid-week does not let the same houseguests lobby again. Absent in an old save (loads as empty). Engine-only, never projected. */
  votesTalked?: string[];
  /** ORW-686: the (week:HOH) crownings whose lobbying has been recorded (append-only), so a restart does not re-roll it. Absent in an old save (loads as empty). Engine-only, never projected. */
  lobbiesRecorded?: string[];
  /** ORW-686: the (week:day) days whose NPC house-meeting call has been decided (append-only), so a restart does not re-roll it. Absent in an old save (loads as empty). Engine-only, never projected. */
  meetingCallsDecided?: string[];
  /** 0203 / ORW-646 (VAULT-CLASS, engine-only, persisted, append-only): every coming-clean act (a confession, a loop-in), each naming the claim it is about. Absent until one is done. */
  cleanActs?: import("./comingClean").CleanAct[];
  /** ORW-1705 / ORW-1706 (VAULT-CLASS, engine-only, persisted, append-only): the player's denials, one per (holder, claim) per week; a `lie` is a denial of a true claim that moved the holder. Absent until one is made. */
  denials?: import("./denial").DenialAct[];
  /** 0203: the last in-game day the NPC coming-clean pass ran (it runs once a day). */
  cleanDay?: number;
  vetoField?: EntityId[];
  /** ORW-565: the absolute in-game hour ((day-1)*24 + clock hour) the veto DRAW finished (the field was published). Played games only; the competition waits a minimum gap after it. Re-armed each week. */
  vetoDrawnAtAbs?: number;
  /** ORW-840: the in-game day the open competition began (its round-1 card, or the roll when the player is not in the field); cleared at the crown. Played games only; absent ⇒ none. */
  compStartDay?: number;
  vetoHolder?: EntityId;
  vetoUsed: boolean;
  saved?: EntityId;
  replacement?: EntityId;
  finalNominees?: [EntityId, EntityId];
  outgoingHoh?: EntityId;
  evictionOrder: EntityId[];
  /** ORW-1087: the jury as a stable fact, assigned once when each houseguest is evicted (their place in the record at that moment is at or after the jury start). Never recomputed from list positions, so a battle-back that removes an earlier entry cannot move anyone on or off the jury. Absent on older saves, which fall back to the positional rule until their next eviction. */
  jurorIds?: EntityId[];
  /** ORW-1079: the puppet-master steering record (engine-only, Vault class). Absent until the first eviction of a played game with the flag on. */
  steering?: import("./mentorPuppet").SteerState;
  evictee?: EntityId;
  finished: boolean;
  winner?: EntityId;
  finalTwo?: [EntityId, EntityId];
  jury?: EntityId[];
  pending?: PendingDecision;
  /**
   * Self-eviction (0061). `selfEvictPending` = the OOC confirmation is raised and awaiting the
   * player's explicit confirm/cancel — it changes NO game state and lives ALONGSIDE any ceremony
   * `pending` (it never overrides one, so it is legal at any beat and corrupts no ceremony, §4.6).
   * `selfEvicted` = a confirmed walk-out resolved: the player forfeits and EXITS ENTIRELY (owner
   * decision #1 — terminal, never a juror's seat), so the seat read is forced to "evicted" by phase.
   * Both persist with the season (0030). ENGINE-ONLY booleans — no number/hidden state, Vault-free.
   */
  selfEvictPending?: boolean;
  selfEvicted?: boolean;
  /**
   * 0123 — an NPC-initiated deal offer awaiting the player's accept/decline. Lives ALONGSIDE any ceremony
   * `pending` but is only ever RAISED at a lull (no ceremony pending), so it never preempts a ceremony.
   * Vault-free: who floated it, the deal `kind`, a Vault-safe `terms` paraphrase, and the week it anchors
   * to (the deal's horizon on accept). `lastDealOfferWeek` caps offers to at most one per in-game week.
   * Both persist with the season (0030). Absent unless the `ORWELL_NPC_DEAL_OFFERS` layer is on ⇒
   * byte-identical when off.
   */
  /** 0178 (Theme 3 slice 1): each NPC's SECRET PLAN for each deal they agreed to (`dealPlans.ts`). Append-only, engine-only (Vault class), never projected; the retrospective shows it after the crown. */
  dealPlans?: PlanStore;
  /** 0195 (ORW-628): evictees whose holdings were settled (deals lapsed, favors passed or lapsed, assurances lapsed). Engine-only, once each. */
  evictedTaken?: EntityId[];
  dealOffer?: { id: string; from: EntityId; kind: DealKind; terms: string; madeWeek: number; /** 0142 idea 4: the open deal this offer would REPLACE (a houseguest renegotiating instead of breaking). Accepting retires that deal neutrally. */ replacesDealId?: string; /** 0171 (ORWELL_FAVORS): a counter in play - the round it is and what the houseguest asks for instead. Rides the one standing offer slot. */ counter?: { round: number; ask: { kind: "target" | "protect"; target: EntityId } | { kind: "vote" } }; /** 0171: this standing offer is a FAVOR between the houseguest and the player: `favorId` set = the houseguest calls in a favor the player owes them; absent = they ask the player for a new one. */ favor?: { favorId?: string }; /** ORW-614: the player countered and was refused, and the houseguest kept this offer open. Append-only mark. */ counterRefused?: true; /** ORW-963 (played games): the in-game day the offer was first seen standing, and the day the offerer asked again. */ madeDay?: number; chasedDay?: number };
  /** 0171: counters the player accepted whose condition (a rival goes up / someone is kept safe) is not yet true. Booked as a favor only when the condition holds at that week's eviction; otherwise lapsed. Append-only, engine-only. */
  favorConditions?: Array<{ id: string; owedBy: EntityId; owedTo: EntityId; origin: string; kind: "target" | "protect"; target: EntityId; week: number; state: "waiting" | "booked" | "lapsed" }>;
  lastDealOfferWeek?: number;
  /** 0174 (ORWELL_TRIADS): the vote pitch an NPC camp makes the player when their ballot could decide an eviction. Its OWN offer slot, apart from `dealOffer`: a pitch neither displaces nor is displaced by another approach, and it never sets `lastDealOfferWeek`. One per vote (the courted-once guard); the player accepts or declines it, the engine never answers. Absent unless a pitch stands. */
  votePitch?: NonNullable<LiveSeasonState["dealOffer"]>;
  /**
   * 0142 / ORW-88 idea 2 - favors the PLAYER is owed: a houseguest (`debtor`) kept a deal with the player, which banked one favor (`n`, capped) the player can call in
   * with `callInFavor`. Vault-free (it is the player's own deal history). Banked for played games only; absent otherwise => byte-identical. Persists with the season.
   */
  owedFavors?: Array<{ debtor: EntityId; n: number; madeWeek: number }>;
  /**
   * How each evictee read the manner of their eviction toward each responsible houseguest
   * (0037): mannerByEvictee[evictee][responsible]. Recorded live at each eviction so jury
   * management has genuine effect at the finale. ENGINE-ONLY: never crosses the wall.
   */
  mannerByEvictee?: Record<EntityId, Record<EntityId, EvictionManner>>;
  /**
   * The accumulated JURY-HOUSE grudge adjustment (feature 0100): juryGrudge[juror][finalist] is the
   * BOUNDED (0..`JURY_HOUSE.adjustmentCap`), MONOTONIC amount the sequestered jury house has hardened
   * this juror's hidden read of the responsible finalist — what a grievance, spread juror-to-juror in
   * the room the player can't enter, did to it AFTER the snapshot frozen at eviction. Consumed at the
   * finale by `edgeAsJuryRel` ALONGSIDE the recorded manner: it lowers the juror's bond read of that
   * finalist, sized UNDER the manner lean so it DEEPENS (never swamps) jury management. ENGINE-ONLY:
   * never crosses the wall — the player feels it only as a colder juror and a vote that breaks. Absent
   * unless `ORWELL_JURY_HOUSE` is enabled and a grievance diffused ⇒ byte-identical to the pre-feature
   * vote (the grudge is computed on a DEDICATED rng; off ⇒ no draw, no grudge). Persisted with the
   * season (rides on this `live` state), so a restored mid-jury game resumes with the bitterness intact.
   */
  juryGrudge?: Record<EntityId, Record<EntityId, number>>;
  /**
   * #1790 — engine-only per evictee, the POSSIBLY-WRONG voters they deduced (0110). Stored at each
   * eviction by commitStagedEviction so the jury-house blame-diffusion pass (AC1) can seed a
   * named-blame belief into that juror's knowledge. NEVER projected to any surface — no player-visible
   * change, not even behind the flag (the flag OFF path skips the whole jury-house blame pass, and the
   * field itself is absent unless commit 2 stores it).
   */
  deducedCulprits?: Record<EntityId, EntityId[]>;
  /** A62 (ORWELL_JUROR_PROFILES + vote deduction, engine-only, never projected): per evictee, the houseguests they WRONGLY blame (believed to have voted against them, but did not). */
  mistakenBlame?: Record<EntityId, EntityId[]>;
  /**
   * #2017 S0a — the NPC belief store (`beliefStore.ts`): per-holder typed claims with origin + confidence. ENGINE-ONLY, never projected, read
   * by NOTHING yet (data model + plumbing), no rng. Created ONLY when `ORWELL_NPC_BELIEFS` is on (absent ⇒ byte-identical season state). Rides on
   * this `live` state, so it is persisted and restored with the season exactly like `juryGrudge`.
   */
  beliefs?: BeliefStore;
  /**
   * 0175 (Theme 3 Core 1, ORW-552) - the BOND RECORD per ordered pair (`bondRecord.ts`): warmth, debts, resentment, strain, shared history, commitment.
   * Folded by the engine from the event record and the deal ledger (`bondsCursor` = events folded so far; `bondsSeen` = deal and save marks already
   * folded; `bondsDay` = the last day night-repair ran). ENGINE-ONLY (Vault class), never projected. Absent => no bond record yet (old saves read neutral).
   */
  bonds?: BondStore;
  /** 0199 (ORW-629): HOH room visits already held (`week:hoh`) and backstory facts already revealed (`hoh|text`, each a true public facet of that HOH). Engine-only, idempotent, only grows. */
  hohRoom?: { done: string[]; used: string[]; /** ORW-1076: reigns (`week:hoh`) whose open-house visit the player has used. */ playerUp?: string[]; /** ORW-1677: the player's photos-and-letter fact for the current crown, held until they walk up (`key` = `week:hoh`); `slighted` once the open window closed with no visit. */ held?: { key: string; hoh: string; field: string; text: string; slighted?: boolean } };
  /** 0180 (Theme 3 slice 12, house norms): per `observer|subject`, how many known breaches of word have already been folded into the observer's read (never re-applied). Engine-only. */
  normsApplied?: Record<string, number>;
  /** 0186 (Theme 3 slice 14): exposures already applied (`holder|doubleDealer|rival`) and twists already reopened (`twistKey`, plus `dealId|twistKey` per deal handled). Engine-only (Vault class), never projected; idempotent. */
  dealExposed?: string[];
  dealReopened?: string[];
  /** 0180 part 2: the dissent already noticed, `${week}|${holder}|${dissenter}` (engine-only; idempotent). */
  dissentNoticed?: string[];
  bondsCursor?: number;
  bondsSeen?: string[];
  bondsDay?: number;
  /**
   * 0182 (Theme 3 slice 5, ORW-569) - the GRUDGE BOOK (`grudges.ts`): one row per directed pair `holder|subject` for a wrong the holder remembers. Folded by the engine from the
   * records that already exist (`grudgesSeen` = marks already folded). Monotone, never deleted. ENGINE-ONLY (Vault class), never projected. Absent => no grudges yet (old saves read none).
   */
  grudges?: GrudgeBook;
  grudgesSeen?: string[];
  /** 0182 PR 2: how many events of the record the repair scan (the wrongdoer's bonding scene) has read. Written only once a grudge exists. */
  grudgesCursor?: number;
  /**
   * THEME A / A3 (0207) - the showmances that have been real in the house: the unordered pair key (`heartAgainstGame.pairKey`) -> the in-game day it was first read as one. Written only in a
   * played game with the flag on, only once a pair's record reads as a showmance (a pair with the player only by the player's own acts). Monotone, never deleted. ENGINE-ONLY (Vault class),
   * never projected: a hidden romance is a secret. Absent => none yet (old saves read none).
   */
  romances?: Record<string, number>;
  /**
   * ORW-736 (0207, the slow build): each romance pair's PACE record by unordered pair key (`showmancePace.ts`): the level, the chemistry accrued, the day it entered the level, and the append-only steps (up and down) with who had caught
   * it at each. Written only in a played game with `ORWELL_SHOWMANCE_PACING` on. Engine-only (Vault class), never projected; steps never removed. Absent => none yet (old saves read none).
   */
  showmancePace?: Record<string, import("./showmancePace").PaceRecord>;
  /** 0207 A3: the pairs whose showmance has ENDED in the house (a breakup was folded once for each), by pair key, ordered, never pruned. ENGINE-ONLY. */
  breakups?: string[];
  /** 0207 A3: how many events of the record the breakup scan (a conflict scene between a showmance's two) has read. */
  breakupCursor?: number;
  /**
   * 0181 (Theme 3 slice 4, ORW-568) - the guilt events already felt (`bondFeelings.ts` keys, ordered, never pruned), so a betrayal shakes the betrayer once. ENGINE-ONLY (Vault class), never projected.
   * Optional: absent on old saves and on every game that never felt one. Rides on `live`, so it is persisted and restored with the season.
   */
  feelingsSeen?: string[];
  /**
   * 0181 part 2 (Theme 3 slice 4, ORW-568) - JEALOUSY (`bondJealousy.ts`): a hidden overlay per `holder|rival` (value 0..cap, the close friend it is over, the week it last rose), the dedupe list of mood hits
   * (`jealousySeen`, ordered, never pruned) and the event cursor the nightly tick has read up to (a bonding scene ahead of the tick handles it). ENGINE-ONLY (Vault class), never projected; absent on old saves.
   */
  jealousy?: Record<string, { value: number; week: number; close: string }>;
  jealousySeen?: string[];
  jealousyCursor?: number;
  /**
   * 0149 / ORW-330 (theme 2, slice 1) - the season's CLAIMS (`spokenClaims.ts`): who told whom what about whom, whether it was true and what
   * the speaker meant. ENGINE-ONLY (Vault class), never projected; only `claimsHeardBy(PLAYER)` (the speaker's words, no truth) may go outward.
   * Append-only for the season. Absent until the first claim is told (absent => byte-identical season state).
   */
  claims?: import("./spokenClaims").ClaimLog;
  /** 0156 / ORW-330 slice 7a: the season's house meetings (`houseMeeting.ts`), append-only, kept whole, ENGINE-ONLY and never projected whole (only `houseMeetingThePlayerHeard` as names). Absent until the first meeting. */
  houseMeetings?: import("./houseMeeting").HouseMeeting[];
  /** ORW-57: meetings that accused nobody (append-only, ENGINE-ONLY), and which one the narrator has been handed. */
  housePleas?: import("./houseMeeting").HousePlea[];
  housePleaShown?: { id: string; msg?: string };
  /** ORW-593: the last house meeting handed to the narrator (its id, and the player message it rode on), so a restart cannot replay it. Persisted with the season (it used to be memory-only); absent until one is shown. */
  houseMeetingShown?: { id: string; msg?: string };
  /** B4: the casual-assurance ledger (`assurances.ts` toJSON shape). Created ONLY when ORWELL_ASSURANCES is on (absent => byte-identical season state); persisted with the season. */
  assurances?: { seq: number; items: import("./assurances").Assurance[] };
  /** 0212 / ORW-1340: the bloc vote pacts (`blocPacts.ts` toJSON shape). VAULT-CLASS, engine-only, never projected; the ledger is its own history (rows are resolved or lapsed, never deleted). Created ONLY when ORWELL_BLOC_PACT=1 in a played game (absent => byte-identical season state). */
  blocPacts?: import("./blocPacts").PactLedgerJSON;
  /**
   * The per-week eviction ballot record (E12): who voted to evict whom, kept ENGINE-ONLY for
   * manner/deal reconciliation and for the 0048 retrospective UNSEALING. Eviction votes are
   * secret ballots in Big Brother — no projection attributes a weekly vote to its voter while
   * the season lives; the attribution surfaces only through the post-season retrospective.
   */
  voteRecord?: Array<{ week: number; evictee: EntityId; voteOf: Record<EntityId, EntityId> }>;
  /**
   * 0174 (Theme 3 slice 13, ORWELL_TRIADS) - triads, swing votes and kingmakers. ENGINE-ONLY (Vault class), never projected, never a tool, never a number to the player; shown only in the 0048 retrospective.
   * `day` = the last in-game day the triad drift ran; `drift` = what each pair has drifted so far (kept for good, capped); `courted` = per week, the swing voters pitched this vote with who pitched and the
   * price tier; `kingmakers` = per week, who decided a close vote (history only). Monotone, never deleted. Absent => none yet (old saves read none).
   */
  triads?: {
    day?: number;
    drift?: Record<string, number>;
    courted?: Array<{ week: number; voter: EntityId; bidders: EntityId[]; tier: number; gap: number }>;
    kingmakers?: Array<{ week: number; voter: EntityId; evictee: EntityId; courted: boolean }>;
    /** The firmness of each NPC ballot at the last vote's preview (engine-only; replaced each week). */
    lastGaps?: { week: number; gaps: Record<EntityId, number> };
  };
  /** ORW-342 (Vault-class, engine-only): the open "who voted against me / who flipped" questions the eviction votes leave NPCs with, each with the holder's OWN deduced suspect (never the sealed ballot). Played games only. */
  voteQuestions?: VoteQuestion[];
  /**
   * ORW-305 - the WHY of every NPC decision (nominations, replacement, eviction votes, tie-breaks, the veto use/save, the secret-veto
   * replacement, the Final HOH's eviction): the chosen option and the runner-up, each as named terms with the size they contributed.
   * HIDDEN + ENGINE-ONLY (Vault side, like `voteRecord`): never projected, never handed to the narrator or any admin surface. A RECORD,
   * never an input - it is read by no decision, draws no rng, and is append-only (persisted with the season). Absent until the first NPC decision.
   */
  decisionWhy?: DecisionWhy[];
  /**
   * ORW-314 (ORW-253 slice 2) - for each NPC decision of a played game: the REAL reason (goal, terms, tactic) and the STATED reason (what the decider says aloud, with its candor).
   * HIDDEN + ENGINE-ONLY (Vault side, beside `decisionWhy`): the real reason and the candor never leave the engine. Only the stated reason's kind + subject (`voiceableReason`) is
   * handed to the narrator, under the decider's own voice block, and only for a public act. Append-only, persisted with the season. Absent until the first such decision.
   */
  statedReasons?: StatedReasonRecord[];
  /** ORW-625: each houseguest's stored goal plans (append-only: a finished or dropped plan keeps its record and reason). ENGINE-ONLY, never projected. */
  goalPlans?: Record<EntityId, Array<{ goalId: string; steps: import("./houseLife").PlanStep[]; at: number; madeDay: number; lastDay: number; status: "active" | "done" | "dropped"; reason?: "goal-ended" | "partner-gone" | "stalled" }>>;
  /** ORW-624: the audience outside - the public's view (what the house saw) and the full view (with hidden moments, read only after the crown), what was folded, the crowd at each walk-out and the fan rewards. ENGINE-ONLY, never projected. */
  audience?: { live: import("./audience").Standing; full: import("./audience").Standing; cursor: number; weeks: number[]; /** evictions folded by key (`evictionKey`), so a twist night's second eviction folds too and the exit interview can fold its own week early */ folded?: string[]; crowd: Array<{ week: number; evictee: EntityId; reaction: import("./audience").CrowdReaction }>; perks: Array<{ week: number; to: EntityId }> };
  /** 0188 / ORW-619: the traps houseguests have set (a made-up secret told to one person, watched). ENGINE-ONLY (Vault class), never projected; persisted. */
  traps?: import("./trap").Trap[];
  /** 0184 part 2b (ORW-564): the close pairs faking distance in public this week (pair keys), decided once a week. ENGINE-ONLY, never projected; persisted. */
  hiding?: { week: number; pairs: string[] };
  /** 0188: the last day the trap tick ran (once a day). */
  trapsDay?: number;
  /** 0202 / ORW-645: leverage plays (a held secret leaned on someone, blunt or sneaky). ENGINE-ONLY (Vault class, holds fact ids), append-only (an outcome closes a record, never removes it); persisted. */
  leveragePlays?: import("./leveragePlay").LeveragePlay[];
  /** 0202: the last day the leverage tick ran (once a day). */
  leveragePlaysDay?: number;
  /** 0204 / ORW-647: the facts that have already broken in front of the house (once each). Engine-only, idempotent, only grows. */
  secretBreaks?: string[];
  /** ORW-698: the last in-game day the nightly secret-break pass ran (monotone), so a restart on the same night does not run it again. Absent in an old save (loads as not run). Engine-only, never projected. */
  secretBreakDay?: number;
  /**
   * ORW-743 (0204 part 2): the open "say it yourself first" card - a fact about the PLAYER that enough of the house holds (closing in). Engine-only (Vault class: it names a fact id); the player and
   * the narrator are told one bit only ("people are talking about you"). Absent = no card.
   */
  sayItFirst?: { factId: string; since: number };
  /** ORW-743: who learns a fact the player told the room themselves, waiting for the next tick that has the knowledge layer (engine-only; emptied as it is seeded). */
  sayItFirstSeeds?: Array<{ factId: string; spoken: string; ids: string[] }>;
  /**
   * 0130 — each evictee's exit interview, week by week: their public posture on the way out (a `stance`
   * DERIVED from their manner for an NPC, or the PLAYER's own chosen stance + words). Recorded as the
   * exit-interview beat resolves; resurfaced in the 0048 retrospective as first-person exit accounts.
   * Expressive/retrospective ONLY — it feeds no seeded decision, so it never perturbs the game trajectory.
   */
  exitInterviews?: Array<{ week: number; evictee: EntityId; stance: ExitStance; message?: string; /** ORW-624: the crowd they walked out to (absent = no public) */ crowd?: import("./audience").CrowdReaction }>;
  /**
   * 0133 — early eviction. `spectator` is the pre-jury-evicted player's chosen way to follow the rest of the
   * season (set when they answer the `spectator-choice` card); `spectatorOffered` marks the one-time offer;
   * `weekDigests` is the public one-line-per-week record; `finaleInterview` is the evicted player's finale-night
   * interview (posture + words). All ENGINE state, no rng, no number; the interview feeds no vote or winner.
   */
  spectator?: { mode: SpectatorMode; sinceWeek: number };
  spectatorOffered?: boolean;
  /** ORW-650 (0133 couch): the event-record length when the watching player's season-following began (stamped once by the adapter; flag-gated, absent otherwise). */
  couchFromEvent?: number;
  /** ORW-745 (0129): the event-record length when the player took a juror's seat (stamped once; flag-gated, absent otherwise). The catch-up counts public ceremony lines from here. */
  juryFromEvent?: number;
  /** ORW-745: the juror-player's jury-house pacing record. Absent until first used, so a save without it is byte-identical. `seen` is append-only (juror id -> the beat that first showed their arrival). */
  juryPacing?: { talkDay?: number; talksUsed?: number; seen?: Record<string, number>; /** ORW-1782: the day each juror's arrival was shown. */ seenDay?: Record<string, number>; digest?: { from: number; to: number; seq: number; day: number }; /** ORW-1390: the day's juror who came over, and the beat that showed it; ORW-1782: why (fresh news, or lobbying for their pick). */ approach?: { day: number; seq: number; who: EntityId; why?: "news" | "lobby"; pick?: EntityId; news?: string; /** ORW-1782: the lobby claim was told (when the player talked with that juror that day). */ told?: boolean }; /** ORW-1782: the newcomers who have already come over with their news (once each). */ newsCame?: EntityId[]; /** ORW-1782: the pick each juror last came over to lobby for (once per pick). */ lobbied?: Record<EntityId, EntityId> };
  /**
   * ORW-1609 (0129 jury gossip): `seatedAt` = each NPC juror's event-record length when they took their seat (stamped once; dropped if they return to the house), `told` = the newcomers who have
   * already brought their news to the jury house (or have none to bring: the first juror, who had nobody to tell), `baseline` = the jurors already seated when a save from before jury
   * gossip was loaded (they never tell and are not caught up: their true seat is unknown). Played games with `ORWELL_JURY_HOUSE` on only (from the first commit of the game); absent
   * otherwise, so a headless state is byte-identical.
   */
  juryGossip?: { seatedAt: Record<EntityId, number>; told: EntityId[]; baseline?: EntityId[]; /** ORW-1609 review: how many facts each seated juror held before any juror could tell them anything (their own house reads are the first `heldAt` of their knowledge, which only grows) */ heldAt?: Record<EntityId, number> };
  weekDigests?: WeekDigest[];
  finaleInterview?: { stance: ExitStance; message?: string };
  /**
   * The in-progress STAGED competition sub-loop (0006 staged-rounds evolution); set while an
   * endurance-style HOH/veto comp plays out its elimination rounds, cleared when a winner remains.
   */
  competition?: CompetitionProgress;
  /**
   * Feature #1400 — the MODEL-AUTHORED presentation for the CURRENT staged competition (theme +
   * premise + per-round elimination fiction), validated against the fixed `dropOrder` before storage
   * and cleared when the comp crowns. PRESENTATION ONLY: dresses the decided result, never touches it.
   * Absent (the default; the flag is OFF, or no fiction was authored/validated) ⇒ the deterministic
   * 0042 library floor stands, byte-identical to the pre-feature model. Persisted with the season (0030).
   */
  competitionFiction?: CompetitionFiction;
  /** ORW-509: the titles the writer authored for this season's competitions (newest last, bounded). Handed back to the writer as "already used" so a season does not repeat its own themes; counted refusals in `compThemeRejects`. Absent until one is authored. */
  recentCompThemes?: string[];
  compThemeRejects?: number;
  /** ORW-509: narrator-proposed alliance names the naming rules refused (the engine's name stood). */
  allianceNameRejects?: number;
  /** ORW-509: authored houses refused at adoption (reused the last seasons' rooms); plain labels stood. */
  houseThemeRejects?: number;
  /** The in-progress live finale sub-loop (0037); set when the finale begins. */
  finale?: FinaleProgress;
  /** The in-progress live eviction sub-loop (0047); set while a weekly eviction stages its reveal. */
  eviction?: EvictionProgress;
  /**
   * PO ruling 2026-11-01 — the in-game hours already charged to the current multi-step EVENT (an
   * eviction night or the finale), so the whole event costs ~2h of the day however many presentation
   * steps it stages (it used to charge +3h per reveal batch / goodbye / Q&A — days of in-game time).
   * `key` names the event (`eviction:w<week>` / `finale`). Clock-only bookkeeping: read and written only
   * on the time-of-day path (calibration never touches it). Absent ⇒ no event charged yet.
   */
  eventClock?: { key: string; spent: number };
  /** ORW-281 slice 4a: the STAGED-CEREMONY sub-state (played games only; absent on every headless sim and every older save). See `CeremonyProgress`. */
  ceremony?: CeremonyProgress;
  /** ORW-232 slice 3: the hours a staged competition has already charged (its own slot, so it never collides with the eviction/finale `eventClock` budget). */
  compClock?: { key: string; spent: number };
  /** ORW-269: the finished comp's visible-effort tally, kept for the crown's deal adjudication (played games only; absent in headless sims). */
  lastCompEffort?: { comp: "hoh-competition" | "veto-competition"; week: number; effort: CompEffortTally };
  /**
   * The SEALED reserve twists (0025/B53): what may fire and at which week. ENGINE-ONLY Vault
   * content carried in the loop state so it persists with the season (0030) — no projection
   * ever selects it, and the Vault store holds the audit copy. Often empty (rare by construction).
   */
  reserve?: ReserveTwist[];
  /**
   * The active twist night: `pending` = sealed for THIS week's eviction (still invisible);
   * `running` = the compressed second cycle is live (revealed). Cleared when the night completes.
   */
  twist?: { kind: TwistKind; phase: "pending" | "running" };
  /** Twists that actually fired (exactly-once bookkeeping + the 0048 unsealing payoff). */
  firedTwists?: TwistEvent[];
  /**
   * The REACTIVE per-season twist plan (0025 redesign): the sealed, seeded thresholds that decide
   * WHEN each pooled twist fires + whether each is armed this season. Present ⇒ the reactive path is
   * live (set at setup when ORWELL_REACTIVE_TWISTS is on); absent ⇒ the legacy pre-scheduled `reserve`
   * path. ENGINE-ONLY Vault content, carried on the loop state so it persists with the season (0030).
   */
  twistPlan?: TwistPlan;
  /** Non-player jurors a battle-back has pulled out of the eviction record (0025). The jury-house arrivals target is `jurors now + juryReturns`, so the persisted monotonic arrivals counter never has to be lowered. */
  juryReturns?: number;
  /**
   * A granted-but-unplayed SECRET VETO (0025 redesign): the sealed one-time safety and who secretly
   * holds it. Granted when the secret-veto trigger fires (invisible), consumed when the holder plays
   * it off the block (the reveal). ENGINE-ONLY until played — no projection selects it.
   */
  secretVeto?: { holder: EntityId; used: boolean; declinedWeek?: number };
  /**
   * The running lopsided-eviction streak (0025 redesign) — consecutive near-unanimous evictions, the
   * "the house is steamrolling" signal the secret-veto trigger reads. Reset by a close vote. Vault-free
   * bookkeeping (a count of already-public margins); persisted with the season.
   */
  lopsidedStreak?: number;
  /** The drawn competitions so far, per phase (0042) — feeds the no-immediate-repeat draw; persisted (0030). */
  compHistory?: { hoh: string[]; veto: string[] };
  /**
   * Each houseguest's GAME RESUME — a public-facts tally (HOH reigns + veto wins) the finale jury
   * weighs as "who played harder" (the gameRespect term, ruling 2026-06-11). Engine-internal
   * bookkeeping of already-broadcast events; persisted (0030); legacy saves default to empty.
   */
  resume?: Record<EntityId, number>;
  /** 0193: the endgame weeks whose final-two promises were tested out loud (once each). Engine-only. */
  endgameTested?: number[];
  /** This week's drawn veto comp (def id) — held across a Houseguest's-Choice pause so the resume runs the SAME comp. */
  vetoComp?: string;
  /**
   * ORW-1257: the Head of Household competition's id, drawn when the competition became due (before the approach card was raised) so the
   * announcement names the real one. A READ of the next draw (the stream is not consumed): the result is still rolled, and the draw still taken,
   * only after the player commits. Cleared when the competition stages. Absent on a legacy save (no premise until the commitment, as before).
   */
  hohComp?: string;
  /**
   * The in-game TIME OF DAY (ADR 0006). OPTIONAL by design: the pure seeded sims + legacy saves omit
   * it, and when absent the clock simply isn't running — every outcome is BYTE-IDENTICAL (the golden
   * calibration spine never reads it). Advanced by PLAY on the live turn path; reset to morning when a
   * new day begins. Public, Vault-free.
   */
  timeOfDay?: TimeOfDay;
  /**
   * Sleep bookkeeping (ADR 0006), ENGINE-ONLY (no number crosses the wall). `playerRetired` = the
   * player chose to turn in for the night (NEVER auto-set — §Principle 6), cleared at the new day.
   * `lastSleepPhase` = (legacy field name; now the clock-HOUR the player was last awake to last night) —
   * kept for save round-trip + the adapter's rest-cue read. Persist with the season (0030).
   */
  playerRetired?: boolean;
  /** P4d: the hour the player woke at when they bedded early (< the 8am wake); absent => the normal 8am wake. Cleared at the next day boundary. */
  wakeHour?: number;
  lastSleepPhase?: number;
  /**
   * The 24-hour clock (0066, the #1125 model; gated). `nightDepth` is the legacy field NAME but carries the
   * clock-HOUR (8..32) the public `timeOfDay` is PROJECTED from (`phaseForHour`): 8 = the 8am wake, 32 = the
   * next 8am. It advances by PLAY and clamps at the bitter end (never wraps without an 8am wake or `turnIn`).
   * `lastSleepDepth` = the clock-HOUR the player was last awake to last night (drives the GRADED sleep
   * deficit + their rest cue). Absent ⇒ the clock isn't running ⇒ byte-identical to the pre-feature model.
   * Persist with the season (0030).
   */
  nightDepth?: number;
  lastSleepDepth?: number;
  /** ORW-696 (B2-3): the clock-hour a long double-eviction night began (set only while it runs; absent otherwise). */
  longNightStartHour?: number;
  /** ORW-696 (B2-3): the hours the long night itself ran, which nobody could choose to sleep through. Subtracted from the next night's stamped bed hour for EVERYONE (the player's stamp; the NPCs read the same stamp), then cleared. Absent => byte-identical. */
  longNightForcedHours?: number;
  /** ORW-322: how many conversation ticks the PLAYER has played in the night band (20:00 on) since the last wake. Sleep debt is banked off the clock edge ONLY when this is > 0 - i.e. when the player chose to stay up. Ceremony-beat hours (presentation) alone never bank debt. Undefined (serialization-neutral) when 0. */
  nightTurns?: number;
  /** 0148 / ORW-417: hours the player has napped TODAY (the nap credit `playerRestDeficit` reads). Reset by `playerTurnIn` (a night in bed resets the credit with the night). Absent (serialization-neutral) when 0. Persisted. */
  napHoursToday?: number;
  /** 0148: the player's last nap, for the one-shot "while you slept" read the narrator gets on waking (the room they slept in, who was in it at the start, the hour they woke). Vault-free (ids + hours). Cleared once voiced. */
  napWake?: { room: string; before: string[]; startHour: number; endHour: number; wokenBy?: "event" | "evening"; /** ORW-477: the length the player asked for, hours (set when the nap was cut short, so the narrator can say how much of it they got). */ askedHours?: number; /** ORW-705: set when this was the early-morning doze back to bed (the player woke before the house and slept on to its wake-up call), not a daytime nap. */ doze?: true };
  /**
   * "Hang out until X": how many hang-out calls have run (the side-stream salt), the in-game day the player was last
   * PULLED during a hang-out (at most once a day), and the recorded stop of every call. Written ONLY by the flag-gated
   * `hangOut` lever => absent when off => byte-identical. Persisted with the season.
   */
  /**
   * A8 (desire clock, `ORWELL_DESIRE_CLOCK`): the absolute in-game hour each NPC last approached the player (hours-based cooldown), and the one NPC interruption currently standing
   * (set when an NPC's urge crosses its threshold during a conversation step; shown for exactly the next framing, then cleared). Written ONLY by the flag-gated path => absent
   * when off => byte-identical. Persisted with the season.
   */
  desireApproachedAt?: Record<string, number>;
  /** ORW-423 (played games only): the running run of same-purpose approaches to the player (desire, count, last in-game hour); caps lobbying pile-ups. Absent in headless sims => byte-identical. */
  approachStreak?: { desire: string; count: number; lastHour: number };
  /** ORW-1319 (played games only): how many approaches have reached the player on this game day (the per-day reserve reads it). */
  approachDay?: { day: number; n: number };
  /** ORW-341 (Vault-class, engine-only): `holder>target` -> the week the holder last PITCHED that target in house life for a pull-them-in goal. The alliance tick counts a target pitched this week a little warmer. */
  pitched?: Record<string, number>;
  /** ORW-1080: houseguest -> their first impression of the player, recorded once when a person starts playing (what they took the player for, and their read then). Engine-only (Vault class); played games. */
  firstImpressions?: Record<string, { took: "warm" | "cool" | "threat" | "overlooked"; warmth: number; threat: number }>;
  /** ORW-1080: houseguest -> the morning their first impression came back to them, and how. Once each; engine-only; played games. */
  firstReturns?: Record<string, { day: number; took: "warm" | "cool" | "threat" | "overlooked"; held: boolean }>;
  /** ORW-1367: houseguest -> (other houseguest -> their first impression of them), recorded once when a person starts playing. Engine-only (Vault class); played games. */
  peerImpressions?: Record<string, Record<string, { took: "warm" | "cool" | "threat" | "overlooked"; warmth: number; threat: number }>>;
  /** ORW-1367: `holder>target` -> the day that first impression came back to the holder, and how. Once each; engine-only; played games. */
  peerReturns?: Record<string, { day: number; took: "warm" | "cool" | "threat" | "overlooked"; held: boolean }>;
  /** ORW-963: `holder>target` -> the in-game day of that houseguest pitch, while it is still open (how long depends on the pitcher). Engine-only; played games. */
  pitchedDay?: Record<string, number>;
  /** ORW-48: chore quarrels by pair (sorted ids joined with "|"): how many, and how many of them the player saw. Engine-only; a played game only. */
  choreFeuds?: Record<string, { n: number; seen: number; /** what it is about, kept so a repeat is the same sore point */ subject?: string; /** ORW-1611 review: each side's routine behind it (its key; "" for none) and the first clash's room, so the line can use a side's authored words once the player knows that routine (`subject` never carries them) */ picks?: string[]; place?: string; /** the one that was heard through the house has happened */ blown?: true; /** ORW-1611 slice 2: the step at the last clash (read from the clashes and the pair's reads; engine-only, never projected) */ step?: number; /** ORW-1611 (12-14 ruling): the subject was written from the pair's own earlier clash, slight or betrayal on record (no routine picks then) */ fromHistory?: true; /** ORW-1611 (re-aim ruling): the id of the clash the subject was last aimed at ("" for a routine subject that has had no clash); absent on a feud saved before the rule, which never re-aims */ clashId?: string; /** ORW-1611: what the feud was first about, kept when a later clash re-aims it so the line can say it started with that */ startedWith?: string }>;
  /** ORW-47: waking hours each houseguest with a stake in the player has gone without seeing them (`at` = the last hour counted). Engine-only; a played game only. */
  scarce?: { at: number; hours: Record<string, number>; /** the last in-game day somebody said it out loud */ toldDay?: number };
  /** ORW-821: how heavy today has been for each houseguest (0..1); gone at the wake. Engine-only; a played game only. */
  dayLoad?: { day: number; of: Record<string, number> };
  /** ORW-821 slice 4: the season's count of a night fight sending someone to bed early: `pulled` = the fight moved that houseguest's bedtime (one hour), `capped` = they had already
   *  been pulled tonight, so the one-hour cap held. Counts only (what-fired reads them); engine-only, never projected; a played game only. */
  fightToBed?: { pulled: number; capped: number };
  /** ORW-1603: how many times a houseguest broke in on a private word, and how a pull ended (counted for the what-fired report only: nothing reads it back into play). */
  talkBreaks?: { brokeIn: number; pulledAway: number; pullStayed: number };
  /** ORW-1780: how many directed warm-scene folds a holder's fresh grievance cooled (`toPlayer` = of those, toward the player). Counted for the what-fired report only: nothing reads it back into play. Engine-only, never projected. */
  coldWelcome?: { scenes: number; toPlayer: number };
  /** ORW-1656: overheard facts kept with a `heardAbout` tag for a houseguest (`made`), and how many of those tags the secret-break pass used to name a subject (`used`). Counted for the what-fired report only: nothing reads it back into play. */
  heardHunches?: { made: number; used: number };
  /** ORW-963: alliance id -> the in-game day an unanswered pitch to the PLAYER was first seen open. Engine-only; played games. */
  pitchSince?: Record<string, number>;
  /** ORW-340 (Vault-class, engine-only): an NPC whose hourly plan, made for one of their own goals, named the player: the approach desire it maps to, the goal behind it, and the in-game hour it was made. Cleared when they approach. */
  goalApproaches?: Record<string, { desire: string; goalId: string; hour: number; /** ORW-611 follow-up: a speech step aimed at the player (told when they step up). */ say?: AimedSay }>;
  /** ORW-611 (0172 / 0173; ORWELL_PLAYER_AIMED): the record of a houseguest's goal step AIMED AT the player, so it is felt and answerable like one aimed at an NPC. Append-only (an outcome closes a record, never removes it); ENGINE-ONLY (names the goal kind, never a number or a secret); persisted. `shown` = it surfaced as the approach the player sees; `answered` = the player talked to them or struck a deal after; `ignored` = a hostile one nobody answered (it cost the houseguest's read of the player); `lapsed` = a non-hostile one that faded. */
  aimedAtPlayer?: Array<{ id: string; actor: string; goalId: string; goalKind?: string; step: string; hostile: boolean; day: number; hour: number; status: "open" | "shown" | "answered" | "ignored" | "lapsed"; eventId?: string }>;
  /** ORW-709 (engine-only, persisted, played games only): each houseguest's last approach to the player: the QUESTION it carried (purpose + beat or goal), the week, how many times they have pressed this week (their wish to press rises slowly with it), when it surfaced, and whether the player answered. An asked question is never asked again by the same houseguest (answered or awaiting). Append-only per houseguest: an entry is replaced by a later question, never removed, and `answered` never reverts for the same question. */
  approachAsked?: Record<string, { q: string; week: number; n: number; shownAt: number; answered?: true; withdrawn?: true }>; // withdrawn: a world-first waiting approach move was dropped (the asker never came): the question was never put
  /** ORW-1171 (engine-only, persisted, played games only): each time a houseguest let a private alliance or deal slip in front of people not in on it (the engine's discretion call): the tie, who slipped, who learned it, the in-game day and the beat. Append-only. */
  discretionSlips?: Array<{ tie: string; by: string; learnedBy: string[]; day: number; beat: number }>;
  /** ORW-727b (engine-only, persisted, played games only): the houseguest who agreed to a private word or to come over: the room they wait in and the in-game hour the hold lapses. One at a time (a newer ask replaces it). `private` = the room is closed to everyone else while it holds. */
  /** ORW-1313 (TC-5.3 acceptance 4): the rooms houseguests invited the player to (open-ledger entry id, who, which room, the game hour it was said). Engine-only; a stand ends after `APPOINTMENT_HOURS` or once the player has been there with them. */
  appointments?: Array<{ entry: string; npc: string; room: string; hour: number; /** set once the houseguest has reached the room */ there?: true }>;
  /** ORW-1313: invitations that ended without the player coming, waiting to be handed to the narrator once (engine-only, played games only). */
  invitationBroke?: Array<{ npc: string; why: "pulled-away" | "room-unavailable" | "lapsed" }>;
  talkHold?: { npc: string; room: string; until: number; private: boolean; /** ORW-1167: the player went off alone (`npc` is the player's own id): the room is held closed to everyone. */ alone?: true; /** ORW-1169: set when the hold came from a recorded one-to-one scene, not an askToTalkAlone. */ scene?: true; /** ORW-1523: the game hour the talk began. */ since?: number; /** ORW-1599: houseguests the engine would have put in the room while the two were still arriving; each comes in by a normal entrance one stretch later (never seated silently, never dropped). */ deferred?: string[]; /** ORW-1629: the approach step the arrival window held back for a deferred houseguest (a step aimed at the player), kept so the entrance still raises it: the goal, the aimed step and what they meant to say. */ deferredApproach?: Record<string, { plan: import("./houseLife").PlannedAction; hostile: boolean; day: number; salt: string }>; /** ORW-1523: who has walked in on it: `left` / `listening` gave it room (since `at`), `stayed` did not; no answer = not asked. */ joined?: Record<string, { at: number; answer?: "left" | "stayed" | "listening"; drawnIn?: true }>; /** ORW-1604: `drawnIn` = the partner drew them into the talk (an ally). */ /** ORW-1604: the recorded scene kind that made it private (absent: an ask made it, read as strategy). */ topic?: string; /** ORW-1604: who the talk's recorded scenes were about (engine-only, never projected). */ about?: string[]; /** ORW-1535: who broke in on it by their own want (once a talk). */ brokenIn?: string; /** ORW-1599/1535: the game hour a kept-out houseguest last came in (one entrance per stretch: a break-in and a deferred entrant never both land in one). */ deferredAt?: number; /** ORW-1603 slice 3: the one who broke in has asked the partner to go with them and the partner has not answered yet (`turn` = the player turn it was asked on). */ pullTry?: { by: string; turn: number } };
  /** ORW-1604 (engine-only, persisted, chat-side): the recent recorded player scenes by event id, with who they were with and the room and game hour they were shown in, so a fold that lands later (even after a restart) can tell whether the talk is still going on. The last few only. */
  scenesShown?: Array<{ eventId: string; partners: string[]; room: string; hour: number }>;
  /** ORW-52 slice 2 (engine-only, persisted, chat-side): the holder/fact pairs (`holder|factId`) that have already used the player's own words back at them; each pair echoes at most once. */
  phraseEchoed?: string[];
  /** ORW-52 slice 2 (engine-only, persisted, chat-side): the echo picked on the last tick, offered to that holder's voice for the ONE next message only (`msg` = the message it was picked after). */
  phraseEchoNext?: { holder: string; words: string; msg: string };
  /** ORW-1664 acceptance 4 (engine-only, persisted, played games): for each echoed fact (`factId`), the chain of who heard it from whom, starting at the houseguest who echoed it and walking back toward the player (the last id may be the player). */
  echoChains?: Record<string, string[]>;
  /** ORW-1664 acceptance 4 (engine-only, persisted): how many members of that chain the player may now ask "who told you that?" (starts at 1, the echoer; each true answer reveals one more). */
  echoReveal?: Record<string, number>;
  /** ORW-1664 acceptance 4 (engine-only, persisted; counted for the what-fired report): a houseguest named someone else as their teller. A recorded lie, never shown. */
  echoLies?: Array<{ factId: string; holder: string; said: string }>;
  /** ORW-727b (engine-only, persisted, played games only): a houseguest's OWN ask for a private word, standing until the hour it lapses; the player accepts it through the same lever (the room, when the houseguest has one in mind). */
  talkAsk?: { npc: string; until: number; /** ORW-1174: the room they have in mind (a new HOH's own room); the player's yes goes there unless they name another. */ room?: string };
  /** ORW-701 (engine-only, persisted): the running sequence that keeps every aimed-at-player record's id unique. Only ever grows. */
  aimedSeq?: number;
  /** ORW-611: the last day the aimed-at-player tick ran (once a day). */
  aimedAtPlayerDay?: number;
  /** ORW-581 (Fable T1-14, played games only): the absolute in-game hour of the last house-life stretch and how many stretches came before it in that same hour (0 = it was the first). Keys a repeated hour's rolls fresh. */
  lifeHour?: { at: number; n: number };
  /** ORW-668 (0210 C2, played games only): the Diary Room calls - who is in there now, the append-only record of finished calls (`diaryCallSeen`, no content field), calls per day, the player's last recorded visit. Engine-only. Absent in headless sims => byte-identical. */
  diaryCalls?: import("./diaryCalls").DiaryCallsState;
  /** ORW-651 / spec 0209 (VAULT-CLASS, engine-only, never projected): each houseguest's routines, composed once and kept (never replaced or thinned); and the days the player has seen each kept (3 separate days = known). A played game only. */
  routines?: Record<EntityId, import("./routines").Routine[]>;
  routineSightings?: import("./routineLife").RoutineSightings;
  /** ORW-960 (B2-8): each NPC onlooker's own routine sightings (engine-only; monotone like the player's). */
  npcRoutineSightings?: Record<EntityId, import("./routineLife").RoutineSightings>;
  /** ORW-981: the days each houseguest was in the room with the PLAYER at a time of day (`slot:room` -> distinct in-game days). Hidden, engine-only, monotonic; kept apart from `npcRoutineSightings` (those are a houseguest's sightings of someone's ROUTINE and each one becomes a learned fact; the player has no routine row). */
  playerHaunts?: Record<EntityId, Record<string, number[]>>;
  /** ORW-1160: houseguest moves into or out of the player's room that a DELIVERED reply voiced (shown to the player), until the next brief hands them over once. Hidden-free (ids and a direction); absent after a restart means "not yet shown" (announced once more, never hidden). */
  shownMoves?: Record<EntityId, "in" | "out">;
  /** 0208 / ORW-663 (B1, engine-only): the houseguest seats that carry a RETURNER from a season this player played, by seat id: which archived season, how many seasons ago, and the public finish (placement, juror). Fixed at casting; never thinned. The feelings and claims they carried live only in the hidden layer. */
  returners?: Record<EntityId, { season: number; seasonsAgo: number; placement: number; juror: boolean }>;
  /** ORW-1603 (engine-only, persisted): the last answer a partner gave to being asked away by one who broke in, with the player turn it was given on. */
  pullSettled?: { by: string; partner: string; went: boolean; turn: number };
  interruption?: { npc: string; desire: string; atHour: number; /** ORW-261: a VOLUNTEERED (nobody asked) private-orientation disclosure the houseguest chose to make as they step in (the engine-authored sentence; also recorded as a told-by fact). */ tells?: string; /** ORW-611 follow-up: a speech step aimed at the player, told once this framing's view is built. */ say?: AimedSay; /** ORW-1535: they broke in on the player's private word with this houseguest. */ breaksInOn?: string };
  /** ORW-443: the #2736 cap withheld an approach THIS turn (per-turn; cleared at the next conversation tick). Vault-free flag, narration-only. */
  approachHeld?: true;
  hangOutCount?: number;
  hangOutPulledDay?: number;
  hangOutLog?: Array<{ n: number; day: number; hour: number; beats: number; minutes: number; stopReason: string; detail?: Record<string, unknown> }>;
  /** ORW-873: one entry per night the player turned in: the clock hour they went to bed and the hour they woke (wake = min(8am, bed + 8h), so an evening bed wakes early); `day` is the day number when the bed is stamped (the live turnIn has already rolled it to the day they wake to). Telemetry for a wake that looks wrong in play. */
  turnInLog?: Array<{ day: number; bedHour: number; wakeHour: number }>;
  /**
   * #1320 night-gate one-shot: set once the pre-nominations day-break has fired for the CURRENT HOH reign,
   * so the "a new day dawns" beat is inserted exactly once between the HOH crown and the nominations
   * (cleared each reign by `rollWeek`). Written ONLY when the clock-pacing night-gate is active
   * (`SeasonCtx.nightGate`), so a clock-off / calibration game never sets it ⇒ absent ⇒ byte-identical.
   * Persisted with the season like the rest of the clock state (0030).
   */
  preNomsNightPassed?: boolean;
  /** ORW-258 (Ryne's one-event-per-day cadence): the night between an eviction and the NEXT week's HOH competition has passed (re-armed each reign; week 1 uses `firstNightPassed`). */
  preHohNightPassed?: boolean;
  /** ORW-652 (ORWELL_LONG_NIGHT, played games only): this game keeps a double eviction as ONE continuous night. Stamped by the adapter on a played message (cleared when the flag is off); while a twist runs, the clock charges a fraction of each beat, never rolls the day, and no schedule or bedtime hold applies. Absent => byte-identical. */
  longNight?: true;
  /** P4b — set once the one-shot day-1 `day-break` (the premiere exit that starts the first morning WITHOUT staging the HOH comp) has fired. Clock-live only; absent ⇒ byte-identical. */
  firstMorningPassed?: boolean;
  /** ORW-116 (a): set once the first NIGHT (premiere evening -> first morning) has been crossed, so the first HOH can be due that afternoon. Clock-live only; absent => byte-identical. */
  firstNightPassed?: boolean;
  /** ORW-116 (b): true once a PLAYER conversation has ticked the clock. The night-hold only protects a night the player is actually playing; a headless driver that never talks keeps the pre-hold day-breaks. Serialization-neutral (undefined). */
  clockInteractive?: boolean;
  /** ORW-258: a PERSON is playing this game (set by their first announced message; persisted). `clockInteractive` is not enough - a staged premiere sets it for headless drivers too - so the event-per-day cadence keys on THIS, keeping calibration sims byte-identical. */
  playedGame?: boolean;
  /** ORW-312 (ORW-253 slice 1, spec 0145): every NPC houseguest's lasting AGENDA (goals, why, history). VAULT-CLASS hidden state: never projected to any surface. Played games only (seeded when the person starts playing); absent => byte-identical. Persisted with the season (0007/0030); `sessionCoreSupersetViolation` refuses a save that thins any agenda's history. NOTHING READS IT YET (slice 2 makes decisions read it). */
  agendas?: Record<EntityId, Agenda>;
  /** ORW-261 (spec 0141): houseguests who have already told the player their private orientation by their own choice (once each; persisted so a reload never re-tells). Played games only; absent => byte-identical. */
  orientationTold?: Record<string, true>;
  /** ORW-685 (ORWELL_COVER_SLIPS): the ids of spoken claims whose teller's cover slipped when the player asked who told them - append-only, so a repeat question folds nothing twice. */
  coverSlips?: string[];
  /** ORW-687 (ORWELL_COVER_SLIPS): the questions a houseguest put to the player ("who told you that?") about a claim the player passed on, with the engine's own record of who really told the player. Append-only; a question once read keeps its read. Engine-only (never projected). */
  sourceAsks?: import("./sourceAsk").SourceAsk[];
  /**
   * Phase 3a — the same one-shot day-break gate, extended to the REST of the weekly cadence so every
   * major beat lands on its OWN in-fiction day (day order WEEKLY_CADENCE.dayOf, within-day slot DAY_SCHEDULE: Day 1 HOH → 2 noms → 3 veto → 4 veto
   * ceremony → 5 eviction), never two ceremonies in one day. Each is set the first time its beat resolves
   * for the current reign and cleared per reign by `rollWeek`. Written ONLY under the clock-pacing
   * night-gate (`SeasonCtx.nightGate`) ⇒ a clock-off / calibration game never sets them ⇒ byte-identical.
   */
  preVetoNightPassed?: boolean;
  preVetoCeremonyNightPassed?: boolean;
  preEvictionNightPassed?: boolean;
  /** 0066 Phase-2: the COMPOUNDING multi-night fatigue meter (0..1) — an EMA of nightly deficits, so a
   *  STRING of late nights wears a houseguest down beyond the single-night cost. Persisted (0007/0030 —
   *  non-degradation); absent ⇒ 0 ⇒ byte-identical when the clock is off. `npcFatigue` is keyed by id. */
  playerFatigue?: number;
  npcFatigue?: Record<EntityId, number>;
  /**
   * 0102 (PO review 2026-06-27 redesign, #884) — the daily "day in review" bookkeeping, dormant unless
   * the clock (`timeOfDay`) is running. `dayNumber` is the 1-based in-game day counter (bumped each
   * `turnIn`, ADR 0006's bedtime lever). `dailyRecapEventCursor`/`dailyRecapKnowledgeCursor` are the
   * event-log / player-knowledge array LENGTHS already folded into a materialized recap, so the next
   * `turnIn` slices only the tail that closed TODAY (never re-scans, never double-counts). `lastDailyRecap`
   * is the MATERIALIZED digest for the day that most recently closed — computed once, at `turnIn`, and
   * served back verbatim by `dailyRecap()`/`AdvanceView.dailyRecap` so a re-read (a fresh context, a
   * restore) reproduces the exact same recap for that day (determinism/non-degradation). Absent on a
   * pre-0102 save or whenever the clock has never rolled a day ⇒ no recap, byte-identical to today.
   */
  dayNumber?: number;
  /** ORW-859: player messages since the due event opened and the engine began holding the player's card (see `noteMessage`); absent when 0. */
  dueHeldMessages?: number;
  /** ORW-927: houseguests a comp-round approach press eliminated with no narrator turn in between (not yet voiced); cleared one player message after the first framing that told it. Played games only. */
  compSilentOut?: string[];
  compSilentSeen?: boolean;
  /** ORW-927: when that same press CROWNED the competition (so `competition` is already gone), the crowned winner and every houseguest the comp put out, kept so the next message can still be told the exits and the winner. Cleared with `compSilentOut`. */
  compSilentCrown?: { winner: string; out: string[]; told?: string[] };
  dailyRecapEventCursor?: number;
  /** ORW-1165: per closed day, the [from, to) slice of the append-only record its recap read (so the day's digest can be rebuilt). Absent on a save from before this. */
  dailyRecapRangeCursor?: Record<number, [number, number]>;
  dailyRecapKnowledgeCursor?: number;
  lastDailyRecap?: DailyRecapEntry;
  /**
   * ORW-275 (week chapters) - the last week a chapter boundary was surfaced for (default 1), and how many of `evictionOrder`
   * that chapter's recap already covered. Both advance only at the played-game `turnIn` that detects `week > chapterWeek`.
   * Persisted with the live state; absent on an older save or an unplayed sim => byte-identical.
   */
  chapterWeek?: number;
  chapterEvictCursor?: number;
  /**
   * ORW-282 — the highest game day that HAS a recap, and the append-only log of every day's digest (capped). Days that roll by the production schedule, the all-night wrap or a player who never turns in
   * used to get none (and the next bedtime recap lumped them under one label); a played game now catches up one recap per crossed day (`GameSessionAdapter.catchUpDailyRecaps`). Absent on a save from
   * before this field, and always absent in a headless sim ⇒ byte-identical there.
   */
  dailyRecapDay?: number;
  /**
   * ORW-401 follow-up - overnight drift (played games): the player's edges' feelings [trust, affinity, threat] as they stood at the last night roll, keyed `from->to`,
   * so the next roll can tell which edges moved during the day (those do not drift), plus the last day rolled (a re-read never drifts twice). Numbers only; absent on older saves and in a headless sim.
   */
  feelRef?: Record<string, [number, number, number]>;
  feelDriftDay?: number;
  dailyRecapLog?: DailyRecapEntry[];
  /**
   * ORW-271 — the append-only per-night DAY LEDGER (never trimmed, never overwritten except a day's own
   * text being filled in once). A floor entry is pushed at each played-game `turnIn`; the FE-driven
   * `recordDaySummary` write-back adds model-authored `text` and week-tier merges. Vault-free by
   * construction (built only from the already-player-visible recap). Absent until the first turnIn.
   */
  dayLedger?: DaySummaryEntry[];
  /** ORW-807 (0200): the narrator's authored episode titles, by week, written back after the crown (first title per week stands). Absent until one is written. */
  episodeTitles?: Record<string, string>;
  /**
   * C1 (#1788) — the season-spanning, MONOTONIC Wipeout Reel history per houseguest (mandate #4:
   * appended only, never trimmed or overwritten). Fed by each REVEALED staged-comp drop's failure-style
   * fact so the SAME houseguest's later wipeouts can call back to earlier ones ("the third time this
   * season..."). Absent unless `ORWELL_WIPEOUT_REEL` has fired at least once; persisted with the season
   * (0030), plain JSON (ids + strings only) so save/restore round-trips losslessly.
   */
  wipeoutHistory?: Record<EntityId, WipeoutHistoryEntry[]>;
}

/** ORW-271 — one ledger entry (mirrors the port's `DaySummary`). */
export interface DaySummaryEntry {
  day: number;
  tier: "day" | "week";
  events: string[];
  themes: string[];
  text?: string;
  coversDays?: [number, number];
  merged?: boolean;
}

/** 0102 — the non-committal cliffhanger a `DailyRecapEntry` may carry (see `DailyRecapHook` in the port). */
export interface DailyRecapHook {
  thread: string;
  framing: string;
}

/** 0102 — the pure-data shape of a materialized daily recap (mirrors the port's `DailyRecapView`). */
export interface DailyRecapEntry {
  day: number;
  highlights: string[];
  surfaced: string[];
  hook?: DailyRecapHook;
}

/** What the live loop reads about the house — kept narrow so the core stays pure/testable. */
export interface SeasonCtx {
  player: EntityId;
  statsOf: (id: EntityId) => Stats;
  rel: RelationshipModel;
  /**
   * The houseguest's LIVE soul emotional state (0041): 0..1, 0.5 = calm baseline. Drives the
   * competition emotional modifier (0006/0028) and the rattled-HOH nomination leaning. Optional so
   * pure tests can omit it (a calm 0.5 default leaves outcomes byte-stable). ENGINE-ONLY — a number
   * that never crosses the wall.
   */
  emotionalOf?: (id: EntityId) => number;
  /**
   * The houseguest's hidden REST deficit (0..1) entering a competition (ADR 0006): staying up into
   * late-night the night before a comp dulls performance — the social game pays for its scheming, the
   * comp-focused protect their sleep. Optional — omitted ⇒ 0, so the outcome (and the whole seeded
   * calibration spine) is BYTE-IDENTICAL to the pre-feature model. ENGINE-ONLY: never crosses the wall.
   */
  restOf?: (id: EntityId) => number;
  /**
   * The houseguest's derived LOYALTY (0043: disposition × soul state). When present, decisions
   * gain the emergent BLOC term — bloc-mates shield each other and vote together, scaled by the
   * bloc's loyalty strength. Optional: pure tests omit it and the loop stays byte-stable. The
   * blocs themselves are recomputed every read and NEVER stored (decision 0002).
   */
  loyaltyOf?: (id: EntityId) => number;
  /**
   * ORW-972 (player parity in a bloc's pick): the vote the PLAYER has told `holder` they will cast between the nominees `fn` (a this-week "voted against / voted to keep" claim the player
   * told them), or undefined. The player counts in their bloc's majority only as `holder` knows it; an NPC mate's read is their own. Absent = the player is never counted.
   */
  playerStatedVoteFor?: (holder: EntityId, fn: readonly [EntityId, EntityId]) => EntityId | undefined;
  /** ORW-551 slice 3: the house culture's paranoia dial (multiplies the rattled-voter / rattled-HOH terms). Absent = 1, byte-identical. */
  paranoiaMult?: number;
  /**
   * 0107 — the NAMED-ALLIANCE cement fed into bloc detection: a bounded boost to a pair's mutual bond
   * when they share a named alliance. Optional: omitted ⇒ 0 for every pair ⇒ the bloc read (and the
   * votes it bends) is BYTE-IDENTICAL — the calibration spine holds when no alliances exist.
   */
  allianceTie?: (a: EntityId, b: EntityId) => number;
  /**
   * The houseguest's static relationship DISPOSITION (0044): gates WHICH nomination tactic an HOH
   * plays (a loyalist sits a pawn; a schemer backdoors; neutral plays direct). Optional: pure
   * tests omit it and every HOH plays the direct, threat-primary read — byte-stable.
   */
  dispositionOf?: (id: EntityId) => RelationshipDisposition;
  /**
   * PO 2026-11-02 — the houseguest's own NOMINATION STYLE (threat hunter / floater cleaner / duo breaker /
   * loyalist), fixed by archetype. Optional: absent ⇒ every HOH reads as a threat hunter.
   */
  nominationStyleOf?: (id: EntityId) => NominationStyle;
  /**
   * #1320 — the HOH→nominations NIGHT-GATE is live for this turn. When true, the advance that would
   * resolve the nominations first crosses the night to the next morning as its own diegetic `day-break`
   * beat, so nominations land the NEXT in-fiction day (Day-1-HOH → Day-2-noms) instead of the same
   * moment as the crown. The adapter sets it to `perConversationClockEnabled && timeOfDayEnabled` — the
   * clock-pacing pair — so it is the "deeper half" of the fast-forward pacing fix and rides the SAME
   * gate the per-conversation clock does. Optional/absent (pure tests, calibration harness, a clock-off
   * game) ⇒ the gate is fully inert ⇒ BYTE-IDENTICAL to the pre-feature model.
   */
  nightGate?: boolean;
  /** ORW-116 (b): with the clock live, a night-gate day-break only runs once the NIGHT IS OVER (the player turned in, or the clock reached the next 8am). Unset (calibration, spectator, admin fast-forward) => the day-breaks run as before. */
  nightHold?: boolean;
  /**
   * The OPEN deals binding a houseguest (0039 → 0044): an eviction vote leans away from evicting
   * a party the voter promised to protect — and breaking that lean anyway is a real betrayal the
   * ledger reconciles downstream. Optional: omitted ⇒ no deal term.
   */
  dealsOf?: (id: EntityId) => readonly Deal[];
  /**
   * 0085 — the per-listener CAMPAIGN tilt: the summed, CHARACTER-mediated push (`campaignTilt` =
   * persuasiveness(owner) × susceptibility(voter) × trust × progress) from campaigns to EVICT `target`
   * that `voter` is AWARE of (on a pathway — the symmetric-perspective spine). A sustained, well-pitched
   * campaign raises its target's eviction odds; the engine TALLIES it, narration only voices it
   * (anti-sycophancy). Optional: omitted ⇒ 0, so the seeded vote — and the whole `juryReach` calibration
   * spine — is BYTE-IDENTICAL to the pre-feature model. ENGINE-ONLY (a bounded number; never crosses the
   * wall). Wired only by the LIVE adapter (Phase B2); the calibration/UAT harness leaves it unset, so
   * campaigns never shift the baseline gates.
   */
  campaignTiltFor?: (target: EntityId, voter: EntityId) => number;
  /**
   * #1937 — the signed, bounded campaign PUSH on `target` as seen by `decider` (the NPC HOH naming nominees, the NPC
   * veto holder): evict adds, protect subtracts, aware campaigns only (`campaignPushFor`). Feeds the nomination /
   * replacement scores and the veto-save read. Omitted ⇒ 0, so flags-off stays BYTE-IDENTICAL. Returns 0 for the
   * PLAYER as decider. ENGINE-ONLY — never crosses the wall.
   */
  campaignPushFor?: (target: EntityId, decider: EntityId) => number;
  /** B51 (ORWELL_DRIVE_DECISIONS): the decider's OWN drive toward `target` as a nomination / veto-save push (positive = toward evicting). */
  drivePushFor?: (target: EntityId, decider: EntityId) => number;
  /** ORW-314 (ORW-253 slice 2, played games only): the decider's AGENDA pull on `target` (`goalPull`, signed: + wants them out, - wants them kept), FULL STRENGTH (goals count as much as the threat read). 0 for the player. Absent => byte-identical. ENGINE-ONLY. */
  agendaPullFor?: (target: EntityId, decider: EntityId, at?: "veto") => GoalPull;
  /** ORW-314: turn an NPC decision's REAL reason into the reason the decider gives aloud (`explainDecision`; deterministic, no shared rng). Present only with `agendaPullFor`. ENGINE-ONLY: the candor never crosses. */
  statedReasonFor?: (real: RealReason, day: number) => StatedReason;
  /**
   * 0024 — the signed, bounded RESIDUAL memory tilt of `holder` toward acting AGAINST `subject` (`+grudge − favor`,
   * net of what the relationship edge still carries): a broken deal, a trusted friend who nominated/replaced them,
   * a veto save. Feeds the NPC eviction vote and the NPC HOH's nomination / replacement scores. Omitted ⇒ 0, so
   * flags-off stays BYTE-IDENTICAL. 0 for the PLAYER as holder. ENGINE-ONLY — never crosses the wall.
   */
  memoryTiltFor?: (subject: EntityId, holder: EntityId) => number;
  /**
   * ORW-269 - how hard `id` is SEEN to fight in `round` of the current staged comp. Supplied only for a game a person is playing; drawn on a dedicated side stream by the adapter. Omitted => no tally kept
   * (headless sims byte-identical). Observability only: the winner and the drop order are already fixed.
   */
  /** ORW-655: tell the effort a witness SAW in each round as behaviour on the drop beat (words only, never a number). Absent => no line, byte-identical. ENGINE-ONLY switch. */
  showCompEffort?: boolean;
  /** ORW-642: a quiz competition's drop beats ask a question from the season's own public record and give its true answer. Absent => no line, byte-identical. ENGINE-ONLY switch. */
  seasonQuiz?: boolean;
  compEffortFor?: (id: EntityId, comp: "hoh-competition" | "veto-competition", round: number, playerApproach?: string) => CompEffort;
  /** B29 (ORWELL_TELL_REACTIONS): the holder's small, decaying exploit tilt toward `subject`, whom they saw visibly rattled. Absent => 0, byte-identical. */
  moodTiltFor?: (subject: EntityId, holder: EntityId) => number;
  /** B3 / #2017 — the holder's belief that `subject` is targeting them, as a nomination tilt (`ORWELL_NPC_BELIEF_NOMS`, default ON; `=0` opts out). Absent ⇒ byte-identical. */
  beliefTiltFor?: (subject: EntityId, holder: EntityId) => number;
  /** 0163 / ORW-539: the bond between two OTHER houseguests as `holder` can see it (witnessed bonding + allied-with beliefs). Absent => the hidden truth, byte-identical. */
  perceivedBondFor?: (holder: EntityId, from: EntityId, to: EntityId) => number;
  /** ORW-574 (Fable T1-6): how much `from` trusts `to`, as `holder` can see it (their own read, their beliefs, the bonds they saw) - never `from`'s hidden edge. Played games only; absent => the hidden read, byte-identical. */
  perceivedTrustFor?: (holder: EntityId, from: EntityId, to: EntityId) => number;
  /** ORW-574: how much `from` reads `to` as a threat, as `holder` can see it (public menace, their own read, their beliefs). Played games only; absent => the hidden read, byte-identical. */
  perceivedThreatFor?: (holder: EntityId, from: EntityId, to: EntityId) => number;
  /** ORW-573: which of the final two `voter` reads as the HOH's target, from what the voter knows (beliefs, the HOH's public reasons, how the block was set). Absent => the hidden read (byte-identical). */
  hohTargetReadFor?: (voter: EntityId, hoh: EntityId, fn: readonly [EntityId, EntityId]) => EntityId;
  /**
   * ORW-634 (Fable stacking S-1; Ryne's option b): the house's TYPICAL bond (bond strength, averaged over every pair in the house), the centre a voter's
   * alignment with the HOH is read against - so a liked HOH has most of the house aligned and a disliked or isolated one most of it opposed, instead of nearly everyone
   * reading as opposed (the old baseline centre was a standing shield). Played games only; absent => the old baseline centre and no house-power term (byte-identical).
   */
  hohReferendumCentre?: () => number;
  /** 0178: the nominee `voter` votes out because their secret plan was to flip on them at this vote (unless something bigger happened since). Absent => no flip. */
  flipVoteFor?: (voter: EntityId, fn: readonly [EntityId, EntityId]) => EntityId | undefined;
  /** ORW-723: the nominee this voter is BOUND to spare by a kept, sincere vote promise (the pull-keyed verdict said keep, and the voter is legally free to vote it). The vote then goes to the other nominee. Absent => byte-identical. */
  assuranceBindsVoteFor?: (voter: EntityId, fn: readonly [EntityId, EntityId]) => EntityId | undefined;
  /** 0212 / ORW-1340: the nominee this voter's ballot is BOUND to vote out by a bloc pact they agreed and their own keyed roll keeps (legality checked by the adapter: never the player, the HOH or a nominee). Absent => byte-identical. */
  blocPactBindsVoteFor?: (voter: EntityId, fn: readonly [EntityId, EntityId]) => EntityId | undefined;
  /** 0212: the vote is live and the nominees are final - the house's bloc pacts for this week are agreed now (once per week; a no-op after). Absent => nothing. */
  blocPactsAtTally?: (fn: readonly [EntityId, EntityId], voters: readonly EntityId[]) => void;
  /** 0212: the ballots are counted - each open pact resolves on what its members did, and a break the count shows folds (sealed: pool-split, nobody named). Absent => nothing. */
  blocPactsAtCount?: (voteOf: ReadonlyMap<EntityId, EntityId>, votes: Readonly<Record<string, number>>, fn: readonly [EntityId, EntityId]) => void;
  /** 0160 / ORW-330 (Ryne's Q3 ruling: "Low trust in the person would create a low trust deal"): how much a deal with `other` weighs for `holder`, 0..1. Absent => 1, byte-identical. */
  dealTrustFor?: (holder: EntityId, other: EntityId) => number;
  /** B6 slice 2 (ORWELL_LOBBYING): the nomination-score tilt from the pitches other houseguests made to `holder` about `subject`. Absent => byte-identical. */
  pitchTiltFor?: (subject: EntityId, holder: EntityId) => number;
  /** B4 slice 3 (ORWELL_ASSURANCES): does `holder` hold a casual assurance toward `target` that they decided to KEEP? Absent => no protection (byte-identical). */
  assuranceProtects?: (target: EntityId, holder: EntityId) => boolean;
  /** B7 M1 (ORWELL_VETO_MEMORY): how much MORE worth saving `nominee` is to the veto `holder` from what the holder remembers / believes / owes (signed: grudge or 'they target me' lowers, favor or an owed deal raises). Absent => +0, byte-identical. */
  vetoMemoryFor?: (nominee: EntityId, holder: EntityId) => number;
  /** B30 (ORWELL_MOOD_VETO): how the veto holder's visible emotional state shifts how worth saving `nominee` is (a rattled holder rescues the people they are close to; a snapping one is less forgiving). Absent => 0, byte-identical. */
  moodVetoFor?: (nominee: EntityId, holder: EntityId) => number;
  /** B7 M4b (ORWELL_HC_MEMORY, approved tie-in #6): how much more (+) or less (-) an NPC Houseguest's-Choice holder wants `candidate` as the sixth veto player, from what they remember / believe / owe. Absent => +0, byte-identical. */
  hcMemoryFor?: (candidate: EntityId, holder: EntityId) => number;
  /** ORW-87 (ORWELL_ENDGAME_MEMORY): the signed tilt (+ grudge, - favor) of an NPC `decider` toward acting AGAINST `subject` in the Final-3 eviction and the secret-veto replacement, from the NPC memory ledger. Present only for a played game; absent => +0, byte-identical. */
  endgameMemoryFor?: (subject: EntityId, decider: EntityId) => number;
  /** ORW-101 (ORWELL_HC_STRATEGY): how much more (+) or less (-) the NPC Houseguest's-Choice holder's GAME this week wants `candidate` as the sixth veto player (role-aware: a nominee wants a strong player who would save them, the HOH wants one who won't rescue a nominee...), from the hidden relationship layer + competition stats. Deterministic, no rng. Absent => +0, byte-identical. */
  hcStrategyFor?: (candidate: EntityId, holder: EntityId) => number;
  /** ORW-639 (ORWELL_REPLACEMENT_TERMS): the NPC HOH's replacement pick reads the SAME deal / pre-show-tie / lobbying / assurance terms the original nominations read (they were dropped before). Played games only; absent => byte-identical. */
  replacementFullTerms?: boolean;
  /** B7 M3 (ORWELL_DEAL_NOMS): the nomination-score push from the HOH's open protective deals with `target` (<= 0). Absent => byte-identical. */
  dealNomPushFor?: (target: EntityId, holder: EntityId) => number;
  /** ORW-37 half 2 (B41, ORWELL_TIE_BEHAVIOR): the HOH's nomination-score push from a pre-show tie they themselves hold with `target` (family shield, rival push). Absent => 0 => byte-identical. */
  tieNomPushFor?: (target: EntityId, holder: EntityId) => number;
  /** ORW-37 half 2 (B41): the eviction-vote push from a pre-show tie `voter` holds with `nominee` (positive evicts, negative keeps). Absent => 0 => byte-identical. */
  tieVotePushFor?: (nominee: EntityId, voter: EntityId) => number;
  /** B4 slice 4 (ORWELL_ASSURANCES): the bounded shield a KEPT 'vote'/'safe' assurance `voter` made to nominee `n` adds against evicting `n`. Absent => 0, byte-identical. */
  assuranceVoteFor?: (nominee: EntityId, voter: EntityId) => number;
  /** ORW-568 / 0181 (ORWELL_BOND_FEELINGS): how much `voter`'s real feeling for `nominee` keeps them (positive = keep; bounded, from the bond record's warmth and resentment). Played games only; absent => 0, byte-identical. */
  feelingKeepFor?: (nominee: EntityId, voter: EntityId) => number;
  /** 0180 part 2: the herd's pull on `voter` toward evicting `nominee` (signed), from who they heard is going after each nominee this week. Absent => 0 => byte-identical. */
  herdFor?: (nominee: EntityId, voter: EntityId, fn: readonly [EntityId, EntityId]) => number;
  /**
   * ORW-644: the lean of `nominee`'s plea at the ceremony on `voter` (<= 0: toward keeping them; bounded by `DECISION.vote.speechBase`). Read ONLY when the voter is undecided (the two scores within
   * `DECISION.vote.speechSwing`), so a speech never moves a made-up mind. Absent => 0 => byte-identical. ENGINE-ONLY.
   */
  speechTiltFor?: (nominee: EntityId, voter: EntityId) => number;
  /** B4 slice 4: `voter` actually voted `nominee` out - any open assurance they made to `nominee` is broken (resolved + folded by the adapter). */
  assuranceVotedOut?: (voter: EntityId, nominee: EntityId, sealedAmong?: readonly EntityId[]) => void;
  /** ORW-1079: who leads this voter's eviction vote (a puppet-master, else a mentor) and by how much. Absent provider => no term (byte-identical). */
  steerLeadOf?: (voter: EntityId) => { by: EntityId; lean: number } | undefined;
  /** ORW-1079: every eviction's ballots once counted (the steering record reads them). Absent => nothing recorded. */
  votesCast?: (voteOf: ReadonlyMap<EntityId, EntityId>, fn: readonly [EntityId, EntityId]) => void;
  /** B4 slice 3: the HOH actually nominated `nominee` - any open assurance the HOH made to them is broken (resolved + folded by the adapter). */
  assuranceNominated?: (holder: EntityId, nominee: EntityId) => void;
  /** 0154 (caught in a lie): the eviction count is PUBLIC (who left, how many votes read "evict", who was eligible to vote) - never a ballot. The adapter catches any "I voted to keep you" the count rules out. Absent => nothing. */
  evictionCountPublic?: (tally: { evictee: EntityId; evictVotes: number; voters: readonly EntityId[] }) => void;
  /** 0193 (ORW-623): at four left or fewer, "can I beat you?" as a push on evicting / nominating `target` (+ = the decider can't beat them). Absent => 0 => byte-identical. */
  endgameFor?: (target: EntityId, decider: EntityId) => number;
  /** 0207 A2 (ORW-659): the push an NPC HOH puts on `target` because the HOH reads them and another as a couple (the one of the two the HOH finds the bigger threat). Absent => 0 => byte-identical. */
  couplePushFor?: (target: EntityId, hoh: EntityId) => number;
  /** ORW-694 / B1-9: the house's informal leader is a bigger nomination target (status, 0173). Absent => byte-identical. */
  standingPushFor?: (target: EntityId, hoh: EntityId) => number;
  /**
   * ORW-624: the crowd the evictee walks out to, decided as their exit interview begins (the audience folds the week so far; the house hears it through the door, a
   * player-evictee hears their own). Absent / undefined => the exit interview is byte-identical. Reads no rng from the season stream.
   */
  exitCrowd?: (evictee: EntityId) => import("./audience").CrowdReaction | undefined;
  /** B4 slice 8: the HOH's nominations are final and did NOT include the houseguests they had assured 'safe'/'loyal' - those assurances were KEPT (resolved + the assured remembers a favor, by the adapter). */
  assuranceKeptAtNominations?: (holder: EntityId, nominees: readonly EntityId[]) => void;
  /** B4 slice 8: `voter` voted the OTHER nominee out and so spared `spared` - an open 'vote'/'safe' assurance they made to `spared` was KEPT. */
  assuranceKeptAtVote?: (voter: EntityId, spared: EntityId, sealedAmong?: readonly EntityId[]) => void;
  /** B4 slice 8: the eviction nominees are final (after the veto and any replacement) - every open 'safe' assurance whose assured is NOT on the block was kept. */
  assuranceKeptAtTally?: (finalNominees: readonly EntityId[]) => void;
  /** ORW-586 slice 4: the signed lean a KEPT veto promise gives `holder`'s save of `nominee` (use-veto-on +, not-use-veto-on -; 0 when none, or the holder deliberately breaks it). Played games with promise terms only. */
  promiseVetoFor?: (nominee: EntityId, holder: EntityId) => number;
  /** ORW-586 slice 4: the Final-3 rival the final HOH keeps a final-two promise to (undefined = none, or they deliberately break it). */
  promiseFinalTwoFor?: (hoh: EntityId, rivals: readonly EntityId[]) => EntityId | undefined;
  /** ORW-586 slice 4: the veto is decided (the holder used it on `on`, or `on` is absent when it was not used): settle the termed veto promises. */
  promiseVetoSettled?: (holder: EntityId, on: EntityId | undefined) => void;
  /** ORW-586 slice 4: the Final 2 is set: settle the termed final-two promises. */
  promiseFinalTwoSettled?: (finalists: readonly EntityId[]) => void;
  /** 0171 / Theme 3 slice 3 (ORWELL_FAVORS): the nominees are final and these houseguests vote - favors owed to a nominee are passed on and called in here, before any ballot is cast (a spoken ask, never a ballot attribution). Played games only; absent => nothing, byte-identical. */
  favorsAtTally?: (finalNominees: readonly EntityId[], voters: readonly EntityId[]) => void;
  /** 0171: the bounded shield a favor `voter` honored for `nominee` at this vote adds against evicting them (>= 0). Absent => 0, byte-identical. */
  favorShieldFor?: (nominee: EntityId, voter: EntityId) => number;
  /**
   * 0174 / Theme 3 slice 13 (ORWELL_TRIADS): the nominees are final and the vote is about to open - what each NPC voter would pick and how firmly (the gap between their two scores, >= 0),
   * so the engine can see which ballot decides it and let both camps court that voter. Read-only preview (no `why` record, no rng); the PLAYER's ballot is never previewed. Played games only; absent => nothing, byte-identical.
   */
  swingAtVote?: (view: { nominees: readonly EntityId[]; voters: readonly EntityId[]; previews: ReadonlyArray<{ voter: EntityId; pick: EntityId; gap: number }> }) => void;
  /** 0174: the eviction is decided - who left, every ballot (`voter -> evicted`) and the HOH, so a close vote's deciding ballot can be recorded as history (never read by a decision). Played games only; absent => nothing. */
  triadsAtResult?: (r: { evictee: EntityId; voteOf: Readonly<Record<EntityId, EntityId>>; hoh: EntityId | undefined }) => void;
  /**
   * 0006b (PO review 2026-06-28) — the NPC's declared COMPETITION INTENT (compete / throw / play-safe)
   * for a comp over `field`. Like the player, an NPC now has an intent, derived from their game (a nominee
   * fights; a lay-low houseguest with a strong ally in the field may throw to hand them the power; a
   * cautious houseguest reading a real threat may play safe). Optional: omitted ⇒ every NPC "compete"s
   * (the pre-feature path), so the seeded competition — and the whole juryReach/UAT calibration spine — is
   * BYTE-IDENTICAL. ENGINE-ONLY (never crosses the wall). Wired only by the LIVE adapter behind
   * `ORWELL_COMP_INTENT`; the calibration/UAT harness leaves it unset.
   */
  compIntentOf?: (id: EntityId, field: readonly EntityId[]) => Intent;
  /**
   * 0110 (PO review 2026-06-28) — when true, the eviction jury grudge folds on WHO THE EVICTEE DEDUCES
   * voted against them (process of elimination over the public count + their reads), not the true secret
   * ballot. Absent/false ⇒ the grudge folds the true `votesToEvict` exactly as before ⇒ BYTE-IDENTICAL
   * (no deduction runs, no sub-rng is drawn) — the seeded jury spine is unmoved. Wired live behind
   * `ORWELL_VOTE_DEDUCTION`; the calibration/UAT harness leaves it off.
   */
  voteDeduction?: boolean;
  /** #2017 S0a — record belief claims (data model + plumbing only; nothing reads them). Default ON (`ORWELL_NPC_BELIEFS`; `=0` opts out). */
  npcBeliefs?: boolean;
  /**
   * 0126 — fold the expanded mechanic pool (9 HOH + 9 veto extra) into the competition draw. Absent/false
   * ⇒ the bare base 12, byte-identical (the seeded spine is unmoved). Wired live behind
   * `ORWELL_COMP_MECHANICS_PLUS`; the calibration/UAT/golden harness leaves it off.
   */
  expandedComps?: boolean;
  /** ORW-530: also draw from the 20 more mechanics (needs `expandedComps`). */
  moreComps?: boolean;
  /**
   * ORW-509 — season memory: the competition mechanic ids the previous season(s) on this install drew, oldest first. The
   * expanded draw continues its rolling shuffle across the season boundary, so a new season opens on the mechanics the last
   * one never played. Absent/empty ⇒ byte-identical (headless and seeded runs never pass it).
   */
  priorCompMechanics?: readonly string[];
  /**
   * 0127 — blend a hybrid comp's SECONDARY aptitude into its outcome (a physical-with-a-puzzle-element
   * veto rewards the well-rounded houseguest). Absent/false ⇒ the pure single stat, byte-identical (the
   * seeded spine is unmoved). Wired live behind `ORWELL_COMP_MIXED`; the calibration/UAT/golden harness
   * leaves it off.
   */
  mixedComps?: boolean;
  /**
   * 0128 - the Final 3 HOH is the real show's THREE-PART tournament (endurance for all three -> a physical+mental hybrid between the two Part-1 losers -> a quiz
   * between the two part-winners) instead of ONE competition. Absent/false => the single-comp 0045 path, byte-identical (the seeded spine is unmoved). Wired
   * live behind `ORWELL_FINAL_HOH_THREE_PART` (default ON; `=0` opts out); the calibration/UAT harness leaves it off.
   */
  finalHohThreePart?: boolean;
  /**
   * A2 (design §13, `ORWELL_JUROR_PROFILES`, default ON) - each juror votes by their OWN profile (archetype weights + friend-forgives) instead of the one global weight
   * vector. Absent/false => the global ballot, byte-identical (the seeded spine is unmoved). `jurorProfileSalt` (the game seed) keeps profiles stable per game.
   */
  /** B26 (ORWELL_JURY_MEMORY): a juror's signed MEMORY lean toward a finalist (+ favors them, - holds a grudge), bounded. Absent => +0, byte-identical. */
  juryMemoryFor?: (juror: EntityId, finalist: EntityId) => number;
  /** 0182 PR 3 (ORWELL_GRUDGES, played games only): a BITTER juror's signed lean (<= 0) from the grudge book (fresher and graver hits harder), bounded under the manner term. Netted against the manner and memory terms in `precomputeVotes` (no double count). Absent => +0, byte-identical. */
  juryGrudgeFor?: (juror: EntityId, finalist: EntityId) => number;
  /** ORW-1694: how many deals this houseguest has kept (a move that worked). The jury's game respect counts them beside competition wins, capped and at half a win each. Absent => none counted. */
  movesOf?: (id: EntityId) => number;
  jurorProfiles?: boolean;
  jurorProfileSalt?: string | number;
  /** ORW-1609 (0129, `ORWELL_JURY_ROUNDTABLE`): the jury roundtable - each NPC juror's finale read leans a little toward how the jurors they talk to see the finalists (`roundtableNudges`). Absent => no term, byte-identical. */
  juryRoundtable?: boolean;
  /**
   * ORW-318 (ORW-253 slice 6, Ryne approved 2026-11-12): the juror's voting style from their CHARACTER (`juryMinds.jurorArchetypeFor`) instead of an id hash.
   * Read only when `jurorProfiles` is on. Absent => the id-hash profile (pre-ORW-318).
   */
  jurorArchetypeFor?: (juror: EntityId) => JurorArchetype | undefined;
  /**
   * ORW-318: the NPC Final HOH's choice from their character (`juryMinds.finalHohChoice`) - who they can beat in front of the jury vs threat vs bond. Returns the
   * evictee, or undefined to fall back to the pre-ORW-318 threat read. Absent => "evict the higher-threat rival" (+ ORW-87 memory).
   */
  finalHohMind?: (hoh: EntityId, rivals: readonly EntityId[], jury: readonly EntityId[], why?: WhySink) => EntityId | undefined;
  /**
   * C1 (#1788, Q8 hybrid-greenlit) — the WIPEOUT REEL layer is live for this turn
   * (`ORWELL_WIPEOUT_REEL`). Off/absent ⇒ `beginStaged` computes no `failureStyle` fact for any staged-
   * comp drop ⇒ the `comp-elimination` content is BYTE-IDENTICAL to the pre-feature template/authored-
   * fiction path (`tests/unit/stagedTrajectoryNeutral.test.ts` covers the OUTCOME axis regardless — this
   * layer never touches rng, `dropOrder`, or the winner, only presentation).
   */
  wipeoutReelEnabled?: boolean;
  /**
   * C1 — the houseguest's byte-stable genesis `CHARACTER` archetype (`characterFactory.ts`'s 12-member
   * enum), read ONLY to pick which failure-style phrase bank a Wipeout Reel drop draws from (a comic
   * SIGNATURE, per houseguest). Optional: omitted ⇒ every drop draws from the generic pool — still
   * byte-identical on the outcome axis (presentation only; no rng/fold/dropOrder touched either way).
   */
  archetypeOf?: (id: EntityId) => string | undefined;
  /**
   * #1790 — when true, the finale vote REVEAL sequence is regrouped for drama (clustering by
   * bearing/finalist instead of simple juror order). The tally (`tallyJury`) and winner are
   * UNCHANGED — this flag gates ONLY the presentation-time `f.script.revealOrder` reordering.
   * Absent/false ⇒ `f.script.revealOrder` is used as-is ⇒ byte-identical with the pre-feature path
   * (no additional rng draws, no vote perturbation).
   */
  traitorsFury?: boolean;
}

/** A meaningful, player-witnessed beat event (daily-event invariant, 0008). */
export interface BeatEvent {
  beat: Beat;
  content: string;
  participants: EntityId[];
  /**
   * ORW-830: the LAST batch of a staged comp's drops, told as the same inert `comp-elimination` event the earlier rounds are, carried on the crown beat (the crown is reached on the same advance, so no extra step and
   * no clock charge). The adapter records it just before the crown. Absent on every other beat and on a non-staged crown (byte-identical there).
   */
  lastDrops?: BeatEvent;
}

export type DecisionInput =
  | { kind: "nominations"; choice: [EntityId, EntityId] }
  | { kind: "veto-decision"; use: boolean; save?: EntityId }
  | { kind: "comp-intent"; intent: Intent }
  // --- STAGED competition round (0006 staged-rounds evolution): the player's approach for THIS round ---
  | { kind: "comp-round"; intent: Intent }
  | { kind: "houseguests-choice"; pick: EntityId }
  | { kind: "replacement"; replacement: EntityId }
  | { kind: "eviction-vote"; vote: EntityId }
  | { kind: "tie-break"; evict: EntityId }
  | { kind: "final-eviction"; evict: EntityId }
  // --- eviction night (E34): the tone is the player's CHOICE; the prose is the model's to voice ---
  | { kind: "goodbye-message"; tone: GoodbyeTone; message?: string }
  | { kind: "exit-interview"; stance: ExitStance; message?: string }
  | { kind: "spectator-choice"; mode: SpectatorMode }
  | { kind: "finale-interview"; stance: ExitStance; message?: string }
  // --- finale (0037) ---
  | { kind: "finale-statement"; statement: string }
  | { kind: "finale-answer"; appeal: FinaleAppeal }
  // --- finale (E37): scoreless free text — the juror's moment, never a tally input ---
  | { kind: "juror-question"; question?: string }
  | { kind: "juror-vote"; vote: EntityId }
  // --- self-eviction (0061): ONLY `confirmed:true` executes the irreversible walk-out (§4.2) ---
  | { kind: "self-evict"; confirmed: boolean }
  // --- secret veto (0025 reactive redesign): the player, on the block and secretly holding the
  // one-time safety, chooses to play it (pull off the block) or hold it for later ---
  | { kind: "secret-veto"; use: boolean };

/** Draw this week's competition from the curated library (0042) — seeded, no immediate repeats.
 *  `ctx.expandedComps` (0126) folds in the extra mechanic pool; off ⇒ the base 12 (byte-identical). */
const drawFor = (s: LiveSeasonState, phase: CompetitionPhase, rng: RandomnessSource, ctx: SeasonCtx): CompetitionDef =>
  drawCompetition(phase, s.week, rng, s.compHistory?.[phase] ?? [], ctx.expandedComps, ctx.moreComps, ctx.priorCompMechanics);

/** Record a resolved draw into the persisted history (0030) — what the NEXT draw must avoid. */
function recordDraw(s: LiveSeasonState, phase: CompetitionPhase, def: CompetitionDef): void {
  (s.compHistory ??= { hoh: [], veto: [] })[phase].push(def.id);
}

/** The eligible HOH field (Final 3 lifts the outgoing-HOH restriction — everyone plays). */
function hohField(s: LiveSeasonState, ctx: SeasonCtx): EntityId[] {
  const finalThree = s.active.length === 3;
  return eligibleForHOH(weekState(s, ctx), finalThree ? { specialAllowsOutgoingHoh: true } : undefined);
}

/**
 * Resolve a competition with the EXACT pre-staging single-shot RNG consumption — the def is drawn
 * (one rng draw) then `resolveCompetition` rolls over the full field DIRECTLY on the beat rng. This
 * is BYTE-IDENTICAL to the non-staged model for the same seed/field, so the crown (and therefore the
 * whole downstream game trajectory) is unchanged: the staged rounds are pure presentation over it.
 *
 * Returns the drawn def, the field (original order), and the full `CompetitionResult` (winner +
 * scores) — the scores feed the PURE, zero-rng `eliminationOrder` that drives the visible drop drama.
 */
function resolveComp(
  field: EntityId[], def: CompetitionDef, ctx: SeasonCtx, rng: RandomnessSource, playerApproach: Intent, forceSecondary = false,
): CompetitionResult {
  // 0127: a hybrid comp (def carries a `secondary`) blends that secondary aptitude into the score ONLY
  // when `ctx.mixedComps` is on; off ⇒ undefined ⇒ the pure single stat ⇒ byte-identical.
  const secondaryStat = (ctx.mixedComps || forceSecondary) ? def.secondary : undefined; // 0128 Part 2 passes the blend directly (no 0127 flag dependency)
  return resolveCompetition(
    competitorsOf(field, ctx), def.type, roundIntents(field, ctx, playerApproach), rng, undefined, secondaryStat,
  );
}

/**
 * The HOH competition outcome, NON-mutating — the eligible field + the engine-decided winner, drawn
 * with the baseline RNG pattern (def draw then resolve). `peekCompetition`/`runCompetition` reuse this
 * to PREVIEW the same crown the loop commits (single authority, B37), with the player competing (the
 * preview default; the committed approach is folded into the live crown when the comp resolves).
 */
function resolveHoh(s: LiveSeasonState, ctx: SeasonCtx, rng: RandomnessSource, playerApproach: Intent = "compete"): { def: CompetitionDef; field: EntityId[]; result: CompetitionResult } {
  const def = drawFor(s, "hoh", rng, ctx);
  const field = hohField(s, ctx);
  return { def, field, result: resolveComp(field, def, ctx, rng, playerApproach) };
}

/**
 * Resolve the HOH competition beat — a STAGED elimination (0006 staged-rounds evolution) that is a
 * PRESENTATION-ONLY re-telling of the single calibrated outcome. The comp is resolved ONCE (the moment
 * the player commits their approach, or immediately when they aren't in the field) with the baseline
 * RNG consumption, then the field narrows one houseguest at a time until the crowned winner stands.
 * Pauses for the player's per-round approach (`comp-round`) BEFORE the staged outcome resolves; that
 * first approach is the binding intent the single roll honors (anti-sycophancy, committed-before).
 */
/** 0128 - the field for a part of the three-part Final HOH: Part 1 all three; Part 2 the two Part-1 losers; Part 3 the two part-winners. */
function finalHohPartField(s: LiveSeasonState, ctx: SeasonCtx, part: 1 | 2 | 3): EntityId[] {
  if (part === 1) return hohField(s, ctx);
  if (part === 2) return s.active.filter((id) => id !== s.p1Winner);
  return [s.p1Winner!, s.p2Winner!];
}

/** 0128 - the competition for a part: endurance (physical) / physical+mental hybrid / quiz (mental), drawn (one rng draw) from the HOH library. */
export function finalHohPartDef(part: 1 | 2 | 3, rng: RandomnessSource): CompetitionDef {
  const matches = (d: CompetitionDef): boolean =>
    d.phase === "hoh" && (part === 1 ? d.type === "endurance" : part === 2 ? (d.governing === "physical" && d.secondary === "mental") : d.type === "quiz");
  const pool = [...COMPETITION_LIBRARY, ...COMPETITION_LIBRARY_PLUS].filter(matches);
  return pool[rng.int(pool.length)]!;
}

/** ORW-840: remember the day this competition began, so the schedule can tell it has since crossed the 8am wake. */
function stampCompStartDay(s: LiveSeasonState): void {
  if (s.playedGame === true) s.compStartDay ??= s.dayNumber ?? 1;
}

function resolveHohBeat(s: LiveSeasonState, ctx: SeasonCtx, rng: RandomnessSource): BeatEvent | null {
  stampCompStartDay(s);
  const threePart = !!ctx.finalHohThreePart && s.active.length === 3;
  const part: 1 | 2 | 3 = threePart ? (s.finalHohPart ?? 1) : 1;
  if (!s.competition) {
    const field = threePart ? finalHohPartField(s, ctx, part) : hohField(s, ctx);
    // Anti-sycophancy: the player commits their approach BEFORE the comp resolves. If they are in the
    // field and have not committed one, pause for round 1 (no rng consumed — exactly the baseline pause).
    if (field.includes(ctx.player) && s.compIntent === undefined) {
      // ORW-1257: WHICH competition is drawn now, so the narrator announces and stages the real one. The draw is read from a COPY of the stream
      // (`clone`), consuming nothing: the commitment below takes the very same draw from the same position, and only then rolls the result.
      if (s.hohComp === undefined && rng instanceof SeededRandom) {
        const ahead = rng.clone();
        s.hohComp = (threePart ? finalHohPartDef(part, ahead) : drawFor(s, "hoh", ahead, ctx)).id;
      }
      s.pending = { kind: "comp-round", by: ctx.player, comp: "hoh-competition", round: 1, stillIn: [...field], binding: true };
      return null;
    }
    // Resolve ONCE with the baseline RNG pattern (byte-identical crown), then stage the reveals. The
    // committed `s.compIntent` (round 1's approach) is NOT cleared here — `advanceCompetition` consumes
    // it as round 1's expression and reveals the first drop, so round 1 is asked exactly once.
    // ORW-1257: the competition announced at the card is the one staged. The draw is STILL taken from the real stream (so every later roll
    // is unchanged) but its value is discarded when the card stored one - a setting changed between card and commitment cannot swap it.
    const drawn = threePart ? finalHohPartDef(part, rng) : drawFor(s, "hoh", rng, ctx);
    const def = (s.hohComp ? competitionById(s.hohComp) : undefined) ?? drawn;
    const result = resolveComp(field, def, ctx, rng, s.compIntent ?? "compete", threePart && part === 2);
    if (threePart) s.finalHohPart = part; // 0128: the live part (crownCompetition advances it); persisted so a restart resumes
    else recordDraw(s, "hoh", def); // committed for the week — the next hoh draw avoids it (0042)
    s.vetoComp = undefined;
    s.hohComp = undefined; // ORW-1257: staged now - the recorded draw (compHistory) is the record from here
    s.competition = beginStaged(s, ctx, rng, "hoh-competition", def, field, result);
    freezeCompTheme(s); // L-F4 (#1743): pin the theme inputs at draw so the presentation can't flip mid-comp
  }
  return advanceCompetition(s, ctx);
}

/**
 * L-F4 (#1743) — freeze the 0125 theme's live-varying inputs (week + twist cycle) at DRAW/STAGE time,
 * onto the just-created staged-comp state. The adapter's `themedScaffold` reads these frozen inputs for
 * an in-progress comp instead of the live `week`/`twist`, so the surfaced name/premise stays byte-
 * identical across every round even if the twist flips to "running" mid-comp (a double-eviction night).
 * Presentation-only: pure projection inputs — no rng, no fold, byte-identical to before when the twist
 * never changes (the common case) and off entirely when themes are off.
 */
function freezeCompTheme(s: LiveSeasonState): void {
  if (!s.competition) return;
  s.competition.themeWeek = s.week;
  s.competition.themeCycle = s.twist?.phase === "running" ? 1 : 0;
  // Pin the presentation SOURCE too: whether this comp is dressed by authored #1400 fiction or the frozen
  // seeded theme is decided NOW. In normal play no fiction exists yet at draw ⇒ false ⇒ the comp is
  // committed to the seeded theme, and a late first-fiction write-back cannot re-skin it mid-comp.
  const f = s.competitionFiction;
  s.competition.themeAuthored = !!(f && f.comp === s.competition.comp && f.week === s.week);
}

/**
 * L-F4 (#1743) — LAZY-FREEZE for a LEGACY save. An in-progress staged comp loaded from a pre-#1743 save
 * carries no frozen theme fields, so every read would fall back to MUTABLE live state (a twist-phase
 * change or a late fiction write-back could then re-skin its remaining rounds — the flip this feature
 * closes). Freeze them ONCE, at the FIRST read, from the current live state, and persist onto the comp,
 * so from that point the presentation is pinned for the comp's remaining rounds. STRICTLY idempotent: a
 * comp that already carries the fields is NEVER re-frozen (a later live twist/week change must not shift
 * an already-pinned comp), and a pre-stage / no-comp state is left to live resolution. Presentation-only
 * (freezeCompTheme consumes no rng, folds nothing) — the frozen values equal what a fresh draw would have
 * pinned, so nothing calibration-relevant changes. Called at the top of every presentation read.
 */
export function ensureCompThemeFrozen(s: LiveSeasonState): void {
  const c = s.competition;
  if (!c || c.themeWeek !== undefined) return; // no staged comp, or already frozen ⇒ never re-freeze
  freezeCompTheme(s);
}

/**
 * Resolve the veto competition beat — STAGED exactly like the HOH beat (the chip-draw ceremony, E35,
 * still precedes it). Presentation-only over the single calibrated outcome; crowns the Power of Veto.
 */
function resolveVetoComp(s: LiveSeasonState, ctx: SeasonCtx, rng: RandomnessSource): BeatEvent | null {
  stampCompStartDay(s);
  if (!s.competition) {
    const field = s.vetoField!;
    if (field.includes(ctx.player) && s.compIntent === undefined) {
      s.pending = { kind: "comp-round", by: ctx.player, comp: "veto-competition", round: 1, stillIn: [...field], binding: true };
      return null;
    }
    // The SAME comp drawn at stage A (0042) — looked up, never re-drawn (restart-safe, 0030).
    const def = (s.vetoComp ? competitionById(s.vetoComp) : undefined) ?? drawFor(s, "veto", rng, ctx);
    const result = resolveComp(field, def, ctx, rng, s.compIntent ?? "compete");
    recordDraw(s, "veto", def); // committed for the week — the next veto draw avoids it (0042)
    // `s.compIntent` (round 1's approach) carries into advanceCompetition as round 1's expression.
    s.competition = beginStaged(s, ctx, rng, "veto-competition", def, field, result);
    freezeCompTheme(s); // L-F4 (#1743): pin the theme inputs at draw so the presentation can't flip mid-comp
  }
  return advanceCompetition(s, ctx);
}

/**
 * Build the staged sub-state from the ALREADY-RESOLVED outcome: winner fixed, drop order derived
 * PURELY from the roll's scores (zero rng), so the reveals can never perturb anything (PR #395).
 *
 * C1 (#1788): when `ctx.wipeoutReelEnabled`, ALSO precomputes each dropped entrant's `failureStyle`
 * fact from a stream FORKED off `rng` right here — AFTER `resolveComp` already fixed the crown/scores,
 * and BEFORE anything downstream draws from `rng` again. `RandomnessSource.fork` derives its child
 * purely from the parent's CURRENT internal position + a label — it never calls the parent's `next()`
 * — so this consumes ZERO draws from `rng` itself; the outcome axis (winner, `dropOrder`, every later
 * seeded roll) is untouched whether the flag is on or off (`stagedTrajectoryNeutral.test.ts`).
 */
function beginStaged(
  s: LiveSeasonState, ctx: SeasonCtx, rng: RandomnessSource,
  comp: "hoh-competition" | "veto-competition", def: CompetitionDef, field: EntityId[], result: CompetitionResult,
): CompetitionProgress {
  const dropOrder = eliminationOrder(field, result);
  const progress: CompetitionProgress = {
    comp, type: def.type, field: [...field], stillIn: [...field], round: 1, eliminated: [],
    winner: result.winner, dropOrder,
  };
  if (ctx.wipeoutReelEnabled && dropOrder.length > 0) {
    const wipeoutRng = rng.fork(`wipeout-reel:${comp}:${s.week}`);
    const facts: Record<EntityId, WipeoutFailureFact> = {};
    for (const id of dropOrder) {
      facts[id] = deriveFailureFact(
        wipeoutRng, ctx.archetypeOf?.(id), ctx.emotionalOf?.(id), def.format,
        priorWipeoutCount(s.wipeoutHistory?.[id]),
      );
    }
    progress.failureStyles = facts;
  }
  return progress;
}

/**
 * Staged-competition pacing (audit 2026-06-20, owner ruling): an endurance comp reveals its drops in
 * FEWER, BIGGER rounds — roughly this many rounds total regardless of field size — instead of one drop
 * per round (which made a 15-player HOH a ~14-round slog, repeated for the veto every week). The batch
 * size is sized so the round count lands near this target; small fields (a six-player veto) stay near
 * one drop per round, which is already inside the 4-8 band. Tunable.
 */
const STAGED_TARGET_ROUNDS = 5;

/** Drops to reveal per staged round so a comp resolves in ~STAGED_TARGET_ROUNDS rounds (≥1). */
function stagedBatchSize(fieldSize: number): number {
  return Math.max(1, Math.ceil((fieldSize - 1) / STAGED_TARGET_ROUNDS));
}

/**
 * Staged-eviction-reveal pacing (live-verify 2026-06-27, mirrors the staged-comp ruling above): a
 * 14-voter eviction read one ballot per `advanceGame` is a ~14-advance slog of mostly-empty
 * "producers deliberating" beats — and that flood of inert beats lets the narration model race ahead
 * of the engine and pre-announce the result. Instead the votes are revealed in FEWER, BIGGER batches —
 * roughly this many rounds total — so a big eviction lands in ~4-8 reveal beats. A small ballot set (a
 * Final-3/4 two-or-three-vote eviction) stays at one ballot per round, already inside the band. Like the
 * comp staging this is PRESENTATION ONLY: the same seeded reveal ORDER, the same precomputed tally, the
 * same evictee on the same last ballot, and ZERO randomness consumed — only how many ballots a single
 * advance reveals changes. Tunable.
 */
// PO ruling (Ryne, 2026-11-04): the eviction-night vote reveal is ALL IN ONE TURN. Once the player has voted (their card confirmed) every anonymized
// ballot is read in ONE reveal beat (the narrator reads them all in one suspenseful message), then the result beat. The 5-round drip made eviction night a
// ~10-turn slog and let the narrator voice the finished eviction while the engine was still reading ballots (the dominant scene-cut class in the 2026-11-04
// A/B). Still PRESENTATION ONLY: same seeded reveal order, same precomputed tally, same evictee, ZERO randomness; still anonymized (never the voter).
const STAGED_EVICTION_TARGET_ROUNDS = 1;

/** Ballots to reveal per staged eviction round so the votes stage resolves in ~target rounds (≥1). */
function stagedEvictionBatchSize(voteCount: number): number {
  return Math.max(1, Math.ceil(voteCount / STAGED_EVICTION_TARGET_ROUNDS));
}

/**
 * The anonymized summary of the ballots read in ONE batched reveal round (E12: names the nominee a
 * ballot evicts, NEVER the voter, and never a cumulative tally or the evictee). Each ballot in the
 * batch reads individually, IN REVEAL ORDER — "a vote to evict X. a vote to evict Y. a vote to evict
 * X." — rather than pre-summed into "N votes to evict X" (BB-11, audit 2026-07-03): a live vote reveal
 * is read one card at a time, building suspense as the count grows; a pre-aggregated clump reads like
 * a raffle result and invited the narrator to just recap the total instead of playing the reveal.
 */
function batchedRevealContent(e: EvictionProgress, from: number, to: number): string {
  const parts: string[] = [];
  for (let i = from; i < to; i++) {
    const votedFor = e.voteOf[e.revealOrder[i]!]!;
    parts.push(`a vote to evict ${votedFor}.`);
  }
  return parts.join(" ");
}

/**
 * Advance the staged competition ONE step (0006 staged-rounds evolution) — PRESENTATION ONLY. The
 * outcome (winner + drop order) is already fixed; this reveals a batch of eliminations at a time,
 * narrowing the field, WITHOUT pausing the player. The binding approach was declared ONCE up front
 * (round 1, in resolveHohBeat/resolveVetoComp); the later reveals are drama over an already-decided
 * result, so re-asking each round was removed (PO review 2026-06-28 — it was non-binding flavor). The
 * engine beat/RNG stream is byte-identical to the non-staged model (it consumes NO randomness here).
 * When one houseguest remains, crown them (HOH / veto holder) and transition the beat.
 */
/**
 * Format-appropriate elimination-round vocabulary (COMP-3/BB-9, audit 2026-07-03): every staged comp
 * previously described its drops with the SAME wall-endurance grammar ("X is eliminated") regardless
 * of the drawn def's format — a race, a scavenger hunt, and a trivia buzzer all read identically even
 * though `CompetitionFormat` was already carried on every def. PRESENTATION ONLY: only the verb
 * changes; the drop order, the winner, and the rng stream are byte-identical (the
 * `stagedTrajectoryNeutral` guard still holds — this never touches `dropOrder`/`eliminated`/rng).
 */
const ELIMINATION_VERB: Record<CompetitionFormat, { one: string; many: string }> = {
  endurance: { one: "drops", many: "drop" },
  skill: { one: "falls behind and is out", many: "fall behind and are out" },
  quiz: { one: "answers wrong and is out", many: "answer wrong and are out" },
  puzzle: { one: "comes up short and is out", many: "come up short and are out" },
  crapshoot: { one: "comes up empty-handed and is out", many: "come up empty-handed and are out" },
  social: { one: "misreads the room and is out", many: "misread the room and are out" },
};

/** The per-round drop content, format-varied when the drawn def is known (falls back to the original
 *  "is/are eliminated" phrasing when it isn't — e.g. an older persisted save with no compHistory entry). */
function eliminationContent(dropped: readonly EntityId[], stillInCount: number, format?: CompetitionFormat): string {
  const verb = format ? ELIMINATION_VERB[format] : undefined;
  if (!verb) {
    return dropped.length === 1
      ? `${dropped[0]} is eliminated; ${stillInCount} remain`
      : `${dropped.join(", ")} are eliminated; ${stillInCount} remain`;
  }
  return dropped.length === 1
    ? `${dropped[0]} ${verb.one}; ${stillInCount} remain`
    : `${dropped.join(", ")} ${verb.many}; ${stillInCount} remain`;
}

/**
 * ORW-655 (Ryne 2026-11-18, "4 sounds great"): the effort a witness could SEE this round, as behaviour on the drop beat - who fought it out, who went down without a fight. Words only (no number, no band name);
 * the effort is the ORW-269 seen-effort draw, so a skilled thrower who hides it simply reads as steady and says nothing. At most two lines, in drop order. Presentation: no rng, no fold; the outcome is already fixed.
 */
export function effortLines(dropped: readonly EntityId[], seen: Readonly<Record<EntityId, CompEffort>>): string {
  const out: string[] = [];
  for (const id of dropped) {
    if (out.length >= 2) break;
    if (seen[id] === "all-out") out.push(`${id} fights it out to the last`);
    else if (seen[id] === "light") out.push(`${id} goes down without much of a fight, and it looks a little too easy`);
  }
  return out.length ? `. ${out.join("; ")}` : "";
}

function advanceCompetition(s: LiveSeasonState, ctx: SeasonCtx): BeatEvent | null {
  const c = s.competition!;
  // The crowned winner stands alone — crown them.
  if (c.stillIn.length <= 1) return crownCompetition(s);
  // Intent is asked ONCE, up front (round 1, in resolveHohBeat/resolveVetoComp) — that single binding
  // approach is what the one calibrated roll honored. The later elimination rounds are PRESENTATION ONLY
  // (the outcome is already fixed), so we no longer pause to re-ask the player each round (PO review
  // 2026-06-28: the per-round ask was non-binding flavor that only added taps it could never change).
  // The reveals now play out as drama without interrupting the player for a choice that cannot matter.
  const seenThisRound: Record<EntityId, CompEffort> = {};
  if (ctx.compEffortFor) { // ORW-269: tally what a witness could see this round, for everyone still in (no rng here; the hook owns its side stream)
    if (s.compIntent && !c.playerApproach) c.playerApproach = s.compIntent as "compete" | "throw" | "play-safe";
    const tally = (c.effort ??= {});
    for (const id of c.stillIn) {
      const t = (tally[id] ??= { rounds: 0, hard: 0 });
      t.rounds += 1;
      const seen = ctx.compEffortFor(id, c.comp, c.round, c.playerApproach);
      seenThisRound[id] = seen;
      if (seen === "all-out") t.hard += 1;
    }
  }
  s.compIntent = undefined; // round 1's committed approach is consumed on the first reveal, then cleared
  // Reveal a BATCH of the scheduled drops this round — FEWER, BIGGER rounds (audit 2026-06-20 owner
  // ruling: ~4-8 rounds per comp, not one drop per round which made a 15-player HOH a ~14-round slog).
  // PRESENTATION ONLY: the winner and the full drop ORDER are unchanged (still the single up-front
  // roll), so the trajectory/calibration is byte-identical — only how many drops group per reveal
  // changes. The winner is never in `dropOrder`, so the crown survives every batch by construction.
  const remaining = c.dropOrder!.length - c.eliminated.length;
  const batch = Math.min(stagedBatchSize(c.field.length), remaining);
  const droppedThisRound: EntityId[] = [];
  for (let i = 0; i < batch; i++) {
    const dropped = c.dropOrder![c.eliminated.length]!;
    c.stillIn = c.stillIn.filter((id) => id !== dropped);
    c.eliminated.push(dropped);
    droppedThisRound.push(dropped);
  }
  c.round += 1;
  // ORW-830: when this batch leaves one player the comp crowns on THIS advance (no extra step): the crown carries the batch as its `lastDrops` event, told exactly like any other round.
  const crowning = c.stillIn.length === 1;
  // #1400: when the model authored + the engine VALIDATED fiction for THIS comp, tell the drop as the
  // model's per-round fiction (looked up by the exact dropped ids) instead of the deterministic 0042
  // template. PRESENTATION ONLY — `droppedThisRound` and its order come straight from the fixed
  // `dropOrder`, so this can never rename who goes or reorder them (`comp-elimination` is NOT a
  // TRAJECTORY_BEAT; the winner/order/rng are untouched). Absent/mismatched fiction ⇒ the template.
  const authored = fictionalDropContent(s, c, droppedThisRound);
  const template = eliminationContent(droppedThisRound, c.stillIn.length, competitionDefFor(s, c)?.format);
  // C1 (#1788): append each dropped entrant's failure-style FACT-TO-VOICE after the template — always-on
  // content (not a callable tool, per the I6 lesson), exactly the same delivery mechanism as the format
  // verb above. Only when no authored fiction already dressed this round (avoids a templated sentence
  // clashing with the model's own richer prose for the SAME drop — #1400's precedence rule: authored
  // fiction is never displaced) and the layer is on.
  const wipeout = authored ? undefined : wipeoutContentFor(c, droppedThisRound);
  const effortSaid = authored || !ctx.showCompEffort ? "" : effortLines(droppedThisRound, seenThisRound); // ORW-655
  const quizFact = ctx.seasonQuiz && competitionDefFor(s, c)?.format === "quiz" ? quizFactForRound(seasonQuizFacts(s.weekDigests, s.week), s.week, c.round) : undefined; // ORW-642
  const quizSaid = quizFact ? quizLine(quizFact) : ""; // also after authored fiction: the question and its true answer are the season record, never invented
  // C1 (#1788, P1 fixes — PR #1831 review, both leaks): record the reveal into the season-spanning,
  // monotonic history ONLY when the failure-style text actually RIDES the emitted beat below.
  // INVARIANT: wipeoutHistory ⊆ AIRED reel moments. Two paths previously violated it:
  //   (1) the FINAL batch of a comp (narrows `stillIn` to 1) returns via `crownCompetition` above —
  //       a crown beat, never a `comp-elimination` beat (COMP-13: the crown carries no drop flavor) —
  //       so its facts never air; recording them is prevented by this append sitting PAST that return;
  //   (2) an AUTHORED-fiction round (#1400) emits the model's own prose INSTEAD of the reel text
  //       (`wipeout` is undefined when `authored` is set), so its facts never air either; recording
  //       them is prevented by gating on `wipeout` — the exact composed text the beat carries.
  // Either leak let a houseguest's NEXT wipeout wrongly read as a callback ("the second time this
  // season") to a moment the player never saw. Gating on `wipeout` keeps `priorWipeoutCount` — and the
  // callback clause — an honest count of what actually aired. Post-roll bookkeeping either way: no rng,
  // no fold, no effect on `dropOrder`/the winner (`stagedTrajectoryNeutral.test.ts` stays the guard).
  if (wipeout) {
    for (const dropped of droppedThisRound) {
      const fact = c.failureStyles?.[dropped];
      if (fact) appendWipeoutHistory((s.wipeoutHistory ??= {}), dropped, { week: s.week, comp: c.comp, text: fact.text });
    }
  }
  const dropEvent: BeatEvent = {
    // A per-round DROP — NOT the crown (which keeps the comp beat key so its consequence still folds).
    // `comp-elimination` falls through every commit side-effect switch (no fold, no soul inflection, no
    // confessional, no rng) — so a reveal is inert to the game state, keeping the trajectory unchanged.
    beat: "comp-elimination",
    content: (authored ?? (wipeout ? `${template}. ${wipeout}` : template)) + effortSaid + quizSaid,
    participants: [...droppedThisRound, ...c.stillIn],
  };
  if (!crowning) return dropEvent;
  const crown = crownCompetition(s);
  return { ...crown, lastDrops: dropEvent };
}

/**
 * C1 (#1788) — the composed Wipeout Reel text for THIS round's drops, or `undefined` when the layer is
 * off (no `failureStyles` computed) or a defensive miss (a dropped id somehow has no precomputed fact —
 * `beginStaged` covers every `dropOrder` entry when the flag is on, so this is a pure safety net).
 */
function wipeoutContentFor(c: CompetitionProgress, droppedThisRound: readonly EntityId[]): string | undefined {
  if (!c.failureStyles) return undefined;
  // ORW-543: each fact text is a bare predicate ("apologizes mid-round, ..."), so every one is voiced with ITS OWN subject (the id, humanized to a name downstream) and ends as its own sentence. The text itself
  // is unchanged (wipeoutHistory must trace to an aired line verbatim). Presentation only: no rng.
  const parts: string[] = [];
  for (const id of droppedThisRound) {
    const fact = c.failureStyles[id];
    if (fact) parts.push(`${id} ${fact.text}`);
  }
  return parts.length > 0 ? parts.join(" ") : undefined;
}

/**
 * #1400 — the authored fiction line(s) for the ids dropped THIS round, or `undefined` when no VALIDATED
 * fiction is stored for the current comp. PRESENTATION ONLY: the engine looks each dropped id up in the
 * stored, drop-order-validated `eliminations` map — so the fiction it tells is exactly the fiction the
 * model wrote for the houseguest the ENGINE decided drops here. Every dropped id is guaranteed present
 * (validation covered all of `dropOrder`), but a defensive miss falls back to the template.
 */
function fictionalDropContent(
  s: LiveSeasonState, c: CompetitionProgress, droppedThisRound: readonly EntityId[],
): string | undefined {
  const f = s.competitionFiction;
  if (!f || f.comp !== c.comp || f.week !== s.week) return undefined;
  const lineOf = new Map(f.eliminations.map((e) => [e.id, e.fiction]));
  const parts: string[] = [];
  for (const id of droppedThisRound) {
    const line = lineOf.get(id);
    if (!line) return undefined; // a gap in the authored fiction ⇒ fall back to the deterministic template
    parts.push(line);
  }
  return parts.length > 0 ? parts.join(" ") : undefined;
}

/** The crowned winner stands alone (HOH / veto holder); the beat transitions + the resume is credited. */
function crownCompetition(s: LiveSeasonState): BeatEvent {
  const c = s.competition!;
  // The CALIBRATED winner — the up-front single-roll crown (byte-identical to the non-staged model). A
  // trivial one-competitor field never decided an outcome — fall back to the lone id.
  const winner = c.winner ?? c.stillIn[0]!;
  if (c.effort) s.lastCompEffort = { comp: c.comp, week: s.week, effort: c.effort }; // ORW-269
  s.competition = undefined;
  s.compStartDay = undefined;
  s.compIntent = undefined;
  s.competitionFiction = undefined; // #1400: the authored fiction is per-comp — clear it as the comp crowns
  creditResume(s, winner); // a broadcast win — the jury's gameRespect read counts it (2026-06-11)
  // NOTE (COMP-13, audit 2026-07-03): we deliberately do NOT append the drawn def's name to this
  // beat's content — `hoh-competition`/`veto-competition` are TRAJECTORY_BEATS in
  // tests/unit/stagedTrajectoryNeutral.test.ts, which asserts byte-identical ceremony CONTENT against
  // a frozen pre-#395 baseline fixture (tests/unit/fixtures/liveSeasonBaseline.ts) that never carries
  // the name. The comp's name already reaches the model via `runCompetition`/`peekCompetition`
  // (CompetitionPeek.def.name) earlier in the same turn; the `veto-draw` beat (below, not a
  // TRAJECTORY_BEAT) and the per-round `comp-elimination` verb DO carry the drawn def's flavor.
  if (c.comp === "hoh-competition") {
    const finalThree = s.active.length === 3;
    // 0128: Parts 1 and 2 of the three-part Final HOH ADVANCE the tournament - the structural beat stays `hoh-competition`; only Part 3 crowns the Final HOH below.
    if (finalThree && s.finalHohPart === 1) {
      s.p1Winner = winner; s.finalHohPart = 2;
      return { beat: "final-hoh-part", content: `${winner} wins Part 1 of the final Head of Household and skips ahead to Part 3`, participants: [winner, ...c.field.filter((id) => id !== winner)] };
    }
    if (finalThree && s.finalHohPart === 2) {
      s.p2Winner = winner; s.finalHohPart = 3;
      return { beat: "final-hoh-part", content: `${winner} wins Part 2 of the final Head of Household and advances to Part 3`, participants: [winner, ...c.field.filter((id) => id !== winner)] };
    }
    if (finalThree && s.finalHohPart === 3) { s.finalHohPart = undefined; s.p1Winner = undefined; s.p2Winner = undefined; } // the tournament is over
    s.hoh = winner;
    s.beat = finalThree ? "final-eviction" : "nominations"; // Final 3 (0045) skips noms/veto
    return {
      beat: "hoh-competition",
      content: `${winner} wins ${finalThree ? "the final Head of Household" : "Head of Household"}`,
      participants: [winner],
    };
  }
  s.vetoHolder = winner; s.beat = "veto-ceremony";
  // The crown event carries the FULL field in its ORIGINAL draw order (the participants) so the
  // contested-loss soul inflection (evolveFromBeat's veto case) fires for the whole six, byte-identically
  // to the single-shot model (whose event was `participants: field`). Order matters: the inflect/fold
  // paths must consume identically to keep the diversity-isolation golden stream byte-stable.
  return { beat: "veto-competition", content: `${winner} wins the Power of Veto`, participants: [...c.field] };
}

/**
 * Stage A of the veto beat (E35): the chip draw is a WITNESSED ceremony of its own — the player
 * experiences who plays and who held Houseguest's Choice, before any winner exists. Stores the
 * drawn comp + the field; the competition itself resolves on a later advance (`resolveVetoComp`),
 * after any player intent declaration. Pauses (pending set, event still returned) when the
 * PLAYER drew the Houseguest's Choice chip (B45).
 */
/** The NPC Houseguest's-Choice holder's additive pick bias: memory (B7 M4b) + game strategy (ORW-101). Both absent => undefined => byte-identical, and neither draws rng. */
function hcBias(mem: SeasonCtx["hcMemoryFor"], strat: SeasonCtx["hcStrategyFor"], holder: EntityId): ((c: EntityId) => number) | undefined {
  if (!mem && !strat) return undefined;
  return (c) => (mem ? mem(c, holder) : 0) + (strat ? strat(c, holder) : 0);
}
/** The veto draw's seeded rolls, in their ONE order (comp first, then the chips + any NPC Houseguest's Choice) - shared by the one-beat resolution and the staged ceremony so both consume the same rng identically. */
function rollVetoDraw(s: LiveSeasonState, ctx: SeasonCtx, rng: RandomnessSource) {
  const def = drawFor(s, "veto", rng, ctx);
  const draw = vetoParticipants(weekState(s, ctx), rng, {
    houseguestsChoiceChip: true,
    choose: (holder, cands) => {
      const seen: Array<{ c: EntityId; bond: number; wobble: number; bias: number; score: number }> = [];
      const pick = ctx.rel.chooseStrongestBond(holder, cands, rng, undefined, hcBias(ctx.hcMemoryFor, ctx.hcStrategyFor, holder), (c, parts, score) => seen.push({ c, ...parts, score }));
      if (holder !== ctx.player) recordHcWhy(s, holder, pick, seen);
      return pick;
    },
    playerChoosesOwn: ctx.player, // the player picks their own sixth player; the engine never reads their bonds
  });
  const hc = draw.houseguestsChoice;
  if (hc && hc.picked !== undefined) noteHcPickReason(s, ctx, hc.holder, hc.picked); // ORW-578 part 3 (a record only: no rng, the pick is already made)
  return { def, draw };
}
/** ORW-639 (S-11): the hidden WHY of an NPC's Houseguest's-Choice pick - the chosen sixth player and the best other candidate, each with the bond, the temperature wobble and the memory / strategy bias the pick was ranked by. A record only (the draws are already made). */
function recordHcWhy(s: LiveSeasonState, holder: EntityId, picked: EntityId, seen: ReadonlyArray<{ c: EntityId; bond: number; wobble: number; bias: number; score: number }>): void {
  const names = ["bond", "wobble", "bias"];
  const row = (x: { bond: number; wobble: number; bias: number }): number[] => [x.bond, x.wobble, x.bias];
  const chosen = seen.find((x) => x.c === picked);
  if (!chosen) return;
  const ru = runnerUp(seen, chosen, (x) => x.score);
  recordWhy(s, holder, { kind: "houseguests-choice", rule: "strongest-bond", options: [whyOption(chosen.c, "chosen", names, row(chosen), chosen.score), ...(ru ? [whyOption(ru.c, "runner-up", names, row(ru), ru.score)] : [])] });
}
/**
 * ORW-578 part 3: an NPC who draws Houseguest's Choice gives a reason aloud for the sixth player they pick (a public pick). The real reason's terms are the
 * pick's own inputs - the bond, the B7 memory bias and the ORW-101 strategy bias (as the `goal` term) - read without any rng. NPC holders in a played game only; once per week.
 */
export function noteHcPickReason(s: LiveSeasonState, ctx: SeasonCtx, holder: EntityId, picked: EntityId): void {
  if (!ctx.statedReasonFor || !ctx.agendaPullFor || holder === ctx.player || picked === holder) return;
  const log = (s.statedReasons ??= []);
  if (log.some((r) => r.week === s.week && r.decider === holder && r.decision === "hc-pick")) return;
  const terms: RealReason["terms"] = [
    { name: "bond", value: ctx.rel.bondStrength(holder, picked) },
    ...(ctx.hcMemoryFor ? [{ name: "memory" as const, value: ctx.hcMemoryFor(picked, holder) }] : []),
    ...(ctx.hcStrategyFor ? [{ name: "goal" as const, value: ctx.hcStrategyFor(picked, holder) }] : []), // the holder's own game plan
  ];
  const real: RealReason = { decision: "hc-pick", decider: holder, choice: picked, terms };
  const day = s.dayNumber ?? s.week;
  log.push({ week: s.week, day, decider: holder, decision: "hc-pick", public: true, real, stated: ctx.statedReasonFor(real, day) });
}
function resolveVetoDraw(s: LiveSeasonState, ctx: SeasonCtx, rng: RandomnessSource): BeatEvent {
  // The comp is drawn FIRST (one rng draw) and held in `vetoComp` so every later stage —
  // including a restart mid-pause (0030) — resolves the SAME drawn competition (0042).
  const { def, draw } = rollVetoDraw(s, ctx, rng);
  s.vetoComp = def.id;
  s.vetoField = draw.participants;
  const hc = draw.houseguestsChoice;
  if (hc && hc.picked === undefined) {
    // The player drew Houseguest's Choice (B45): the draw is still a witnessed beat — the five
    // drawn players and the chip in the player's hand are public — and the loop pauses for THEM
    // to name the sixth. The candidates were snapshotted AFTER the full draw (C1).
    s.pending = { kind: "houseguests-choice", by: ctx.player, options: hc.candidates };
    return {
      // COMP-13 (audit 2026-07-03): name the drawn comp in its own ground-truth content — `veto-draw`
      // is not a `TRAJECTORY_BEATS` member (stagedTrajectoryNeutral.test.ts), so this is content-safe.
      beat: "veto-draw",
      content: `the veto players are drawn for ${def.name}: ${draw.participants.join(", ")} — ${hc.holder} draws Houseguest's Choice and will name the sixth houseguest to play`,
      participants: [...draw.participants],
    };
  }
  const hcNote = hc?.picked !== undefined
    ? ` — ${hc.holder} draws Houseguest's Choice and picks ${hc.picked}`
    : "";
  return {
    beat: "veto-draw",
    content: `the veto players are drawn for ${def.name}: ${draw.participants.join(", ")}${hcNote}`,
    participants: [...draw.participants],
  };
}


/** The current competition beat's deterministic outcome (single authority, B37) — or null if the
 *  loop is not at a competition beat. PURE: it does not advance the loop; `advance` crowns the same
 *  winner (same seed) when the beat resolves. */
export interface CompetitionPeek {
  beat: "hoh-competition" | "veto-competition";
  type: CompetitionType;
  /** The drawn library definition (0042): name, format, and the Vault-free narrative scaffold. */
  def: CompetitionDef;
  field: EntityId[];
  winner: EntityId;
}
export function peekCompetition(s: LiveSeasonState, ctx: SeasonCtx, rng: RandomnessSource): CompetitionPeek | null {
  if (s.pending || s.finished) return null;
  // If the staged comp is ALREADY in progress, the outcome is fixed — the preview reports the SAME
  // crown the loop will reveal (single authority, B37). The drop reveals never move it.
  if (s.competition?.winner) {
    const c = s.competition;
    const def = competitionDefFor(s, c);
    if (!def) return null;
    return { beat: c.comp, type: c.type, def, field: [...c.field], winner: c.winner! };
  }
  // The comp has NOT resolved yet: preview the crown with the player COMPETING (the default — `advance`
  // crowns the same one when the player competes), replaying the exact baseline RNG consumption from a
  // fresh position-zero stream (def draw then resolve), so the preview and the live crown agree exactly.
  if (s.beat === "hoh-competition") {
    const { def, field, result } = resolveHoh(s, ctx, rng);
    return { beat: s.beat, type: def.type, def, field, winner: result.winner };
  }
  if (s.beat === "veto-competition") {
    // E35: before the chips are drawn there IS no field — nothing to preview (the draw is a
    // witnessed ceremony of its own). Once drawn, the preview replays the comp exactly: the same
    // stored comp over the same completed field, with no def draw (it was drawn at stage A).
    if (!s.vetoField || !s.vetoComp) return null;
    const def = competitionById(s.vetoComp);
    if (!def) return null;
    return { beat: s.beat, type: def.type, def, field: s.vetoField, winner: resolveComp(s.vetoField, def, ctx, rng, "compete").winner };
  }
  return null;
}

/** The library def backing an in-progress staged competition — the LAST recorded draw for its phase. */
export function competitionDefFor(s: LiveSeasonState, c: CompetitionProgress): CompetitionDef | undefined {
  const phase: CompetitionPhase = c.comp === "hoh-competition" ? "hoh" : "veto";
  const recent = s.compHistory?.[phase] ?? [];
  const last = recent[recent.length - 1];
  return last ? competitionById(last) : undefined;
}

/**
 * L-F4 (#1743) — THE PINNED COMP PRESENTATION. Once a competition is drawn, its format/premise is FIXED
 * for the whole event; this is the single engine-side pin the outward ground truth surfaces on EVERY
 * comp-beat turn (the first reveal AND every staged `comp-elimination` round), so the narrator can never
 * re-author "what kind of comp this is" turn to turn (the finding: "Piece by Piece" on one beat, "Center-
 * Ring Trivia" the next — a format flip-flop within one comp). COMP-13 already pins the comp NAME + hard-
 * rejects a winner rename (`validateCompetitionFiction`); this pins the FORMAT + PREMISE the same way.
 *
 * Enforcement mirrors those guards' HARDNESS where a write-back exists and can only be SOFT where one
 * cannot:
 *   • FORMAT is HARD-pinned — always the drawn library `def.format`; the #1400 write-back never carries a
 *     format, so the model literally cannot rename it (the analogue of the winner-rename rejection).
 *   • The #1400 authored PREMISE is HARD-pinned per comp — stored once, immutable until crown (the
 *     `already-authored` reject in `validateCompetitionFiction`), so it too is stable across rounds.
 *   • The free-narration (library-floor) PREMISE is SOFT-pinned — fed on every comp-beat turn's ground
 *     truth. A hard engine-side REJECT of the narration is architecturally impossible: narration runs in
 *     the FE and the engine only emits Vault-free ground truth and never receives the prose, so there is
 *     nothing to reject; feeding the same premise every turn IS the structural pin for that path.
 *
 * Pure (NO rng — safe for the observational `whereabouts` read): a lookup of the recorded draw / vetoComp
 * plus the stored authored fiction. Returns `null` before a def is drawn (the HOH comp before it stages —
 * its premise genuinely does not exist yet) and off a comp beat. Vault-free (public flavor only — never a
 * score / lean / number). The `def` is surfaced so the adapter can dress it in the 0125 seeded theme,
 * matching `runCompetition`'s precedence (model fiction > seeded theme > 0042 library floor).
 */
export interface CompetitionPresentation {
  comp: "hoh-competition" | "veto-competition";
  /** The drawn 0042 library def — the floor the adapter themes; carries the canonical `format`. */
  def: CompetitionDef;
  /** The comp NAME the ground truth shows: the #1400 authored theme, else the library name (pre-theme). */
  name: string;
  /** The comp FORMAT — ALWAYS `def.format`; never model-overridable (the HARD format pin). */
  format: CompetitionFormat;
  /** The comp PREMISE: the #1400 authored premise, else the library premise (pre-theme). */
  premise: string;
  /** Whether #1400 fiction is pinned for THIS comp (the adapter then skips the theme skin, like runCompetition). */
  authored: boolean;
}

export function competitionPresentation(s: LiveSeasonState): CompetitionPresentation | null {
  // L-F4 (#1743): a legacy in-progress comp (no frozen fields) is pinned ONCE here, on first read, so it
  // can't flip for its remaining rounds. A comp drawn under this change is already frozen ⇒ a no-op.
  ensureCompThemeFrozen(s);
  let comp: "hoh-competition" | "veto-competition" | undefined;
  let def: CompetitionDef | undefined;
  if (s.competition) {
    // A staged comp is running — the def is the recorded draw for its phase (a pure lookup).
    comp = s.competition.comp;
    def = competitionDefFor(s, s.competition);
  } else if (s.pending && (s.pending.kind === "comp-intent" || s.pending.kind === "comp-round")) {
    // A comp has surfaced but not yet staged. The VETO def was drawn at the chip-draw stage (`vetoComp`);
    // the HOH def is drawn when the comp becomes due (`hohComp`, ORW-1257); a legacy save without it has no premise to pin yet (null).
    comp = s.pending.comp;
    if (comp === "veto-competition") def = s.vetoComp ? competitionById(s.vetoComp) : undefined;
    else def = s.hohComp ? competitionById(s.hohComp) : undefined; // ORW-1257: the HOH def is drawn when the comp becomes due
  }
  if (!comp || !def) return null;
  const f = s.competitionFiction;
  const fictionPresent = !!(f && f.comp === comp && f.week === s.week);
  // L-F4 (#1743) — the presentation SOURCE is FROZEN at draw for a staged comp, so a first-fiction
  // write-back that lands AFTER staged rounds began cannot retroactively re-skin the in-progress comp
  // (the authored-fiction variant of the flip-flop). Honor the frozen decision; fall back to the live
  // read only for a legacy save (no frozen field) or a pre-stage comp (no `s.competition`). A frozen
  // "authored" still requires the fiction to actually be present (it always is — cleared only at crown).
  const sourceAuthored = s.competition && s.competition.themeAuthored !== undefined
    ? s.competition.themeAuthored
    : fictionPresent;
  const authored = sourceAuthored && fictionPresent;
  return {
    comp, def,
    name: authored ? f!.theme : def.name,
    format: def.format, // the HARD pin — the model can never rename the format
    premise: authored ? f!.premise : def.narrative.premise,
    authored,
  };
}

// --- Feature #1400: generative competition design (the model DRESSES the fixed roll) -----------------

/**
 * #1400 — the pure engine's "what to hand the model" data for the CURRENTLY-STAGING competition: the
 * comp + type + the FULL field + the ALREADY-FIXED winner + the ALREADY-FIXED drop order + the drawn
 * 0042 library def (the scaffold the model riffs ON). `null` unless a staged comp has RESOLVED its roll
 * (winner + dropOrder set) — the model dresses a decided result, so there is nothing to hand it before
 * the roll commits (the structural "no outcome-adjacent text before the roll" ordering). Vault-free by
 * construction (ids + the public drop ORDER + public flavor only — never a score/lean/number). The
 * adapter projects the ids to names for the outward view.
 */
export interface CompetitionStagingData {
  comp: "hoh-competition" | "veto-competition";
  type: CompetitionType;
  field: EntityId[];
  winner: EntityId;
  /** The fixed elimination order of the losers (earliest-out first) — the model authors one line per entry. */
  dropOrder: EntityId[];
  /** The drawn 0042 library def (name/format/narrative scaffold) — the deterministic floor + the model's muse. */
  def?: CompetitionDef;
  /**
   * Whether VALIDATED fiction is ALREADY stored for THIS (comp, week). This is the persistent, engine-owned
   * "author exactly once" signal: the staged comp stays surfaced across every reveal round until it crowns,
   * so the FE — which fires its kickoff after EVERY advance/decision — must no-op once this is true, or it
   * would re-author (a fresh utility call + an overwrite) every round. True the moment a fiction write-back
   * lands; back to false only when the comp crowns (which clears `s.competitionFiction`). Vault-free.
   */
  alreadyAuthored: boolean;
}

export function competitionStagingData(s: LiveSeasonState): CompetitionStagingData | null {
  const c = s.competition;
  if (!c || c.winner === undefined || c.dropOrder === undefined) return null;
  const def = competitionDefFor(s, c);
  const f = s.competitionFiction;
  const alreadyAuthored = !!(f && f.comp === c.comp && f.week === s.week);
  return {
    comp: c.comp, type: c.type, field: [...c.field], winner: c.winner,
    dropOrder: [...c.dropOrder], alreadyAuthored, ...(def ? { def } : {}),
  };
}

/** #1400 — the model-authored fiction the FE writes back (structurally compatible with the port's req). */
export interface CompetitionFictionInput {
  comp?: string;
  week?: number;
  theme?: string;
  premise?: string;
  winReads?: string;
  eliminations?: Array<{ id?: string; fiction?: string }>;
}

/** #1400 — a validation outcome: the sanitized fiction to store, or a Vault-free reason it was rejected. */
export type CompetitionFictionValidation =
  | { ok: true; fiction: CompetitionFiction }
  | { ok: false; reason: "no-competition" | "not-resolved" | "comp-mismatch" | "week-mismatch" | "already-authored" | "drop-order-mismatch" | "empty-fiction" };

const clampLen = (v: string, max: number): string => (v.length > max ? v.slice(0, max).trimEnd() : v);

/**
 * #1400 — the HARD validation gate (pure, unit-testable): the model-authored fiction is accepted ONLY
 * when every elimination it names maps to the engine's ALREADY-FIXED `dropOrder` EXACTLY — same ids, in
 * the same order. Any divergence (a renamed houseguest, a reordering, a wrong count, a comp/week that no
 * longer matches, a resolved comp missing) is REJECTED, so the generated fiction can never rename who
 * goes or in what order — on a reject the caller stores nothing and the deterministic 0042 library floor
 * stands. On success returns the sanitized (trimmed-to-bounds), storable `CompetitionFiction`. This never
 * reads or exposes a score/lean/number — only the public drop ORDER the reveal already tells round by round.
 */
export function validateCompetitionFiction(
  s: LiveSeasonState, req: CompetitionFictionInput,
): CompetitionFictionValidation {
  const c = s.competition;
  if (!c) return { ok: false, reason: "no-competition" };
  if (c.winner === undefined || c.dropOrder === undefined) return { ok: false, reason: "not-resolved" };
  if (req.comp !== c.comp) return { ok: false, reason: "comp-mismatch" };
  if (req.week !== s.week) return { ok: false, reason: "week-mismatch" };
  // ENGINE-SIDE EXACTLY-ONCE (idempotence, Greptile P1): validated fiction is ALREADY stored for THIS
  // (comp, week). The staged comp stays surfaced across every reveal round until it crowns, so a second
  // `recordCompetitionFiction` — from a re-driven FE kickoff OR a direct MCP caller — must be REFUSED, not
  // silently overwrite the stored staging (which would make later rounds render different fiction than
  // earlier ones). Authoring is exactly once per competition; the stored fiction is immutable until crown.
  const existing = s.competitionFiction;
  if (existing && existing.comp === c.comp && existing.week === s.week) return { ok: false, reason: "already-authored" };

  const named = req.eliminations ?? [];
  // THE DROP-ORDER BRIGHT LINE: same length, same ids, same order as the fixed drop order. Exact map.
  if (named.length !== c.dropOrder.length) return { ok: false, reason: "drop-order-mismatch" };
  const eliminations: Array<{ id: EntityId; fiction: string }> = [];
  for (let i = 0; i < c.dropOrder.length; i++) {
    const entry = named[i];
    const fiction = typeof entry?.fiction === "string" ? entry.fiction.trim() : "";
    if (entry?.id !== c.dropOrder[i]) return { ok: false, reason: "drop-order-mismatch" };
    if (!fiction) return { ok: false, reason: "empty-fiction" };
    eliminations.push({ id: c.dropOrder[i]!, fiction: clampLen(fiction, GEN_COMPETITION_BOUNDS.maxFictionLen) });
  }

  const theme = (req.theme ?? "").trim();
  const premise = (req.premise ?? "").trim();
  if (!theme || !premise) return { ok: false, reason: "empty-fiction" };
  const winReads = (req.winReads ?? "").trim();

  return {
    ok: true,
    fiction: {
      comp: c.comp, week: s.week,
      theme: clampLen(theme, GEN_COMPETITION_BOUNDS.maxThemeLen),
      premise: clampLen(premise, GEN_COMPETITION_BOUNDS.maxPremiseLen),
      ...(winReads ? { winReads: clampLen(winReads, GEN_COMPETITION_BOUNDS.maxWinReadsLen) } : {}),
      eliminations,
    },
  };
}

export function newLiveSeason(active: EntityId[]): LiveSeasonState {
  return {
    week: 1, beat: active.length > 2 ? "hoh-competition" : "finale",
    active: [...active], vetoUsed: false, evictionOrder: [], finished: false,
  };
}

// --- Staged (endurance-style) competition: visible elimination rounds (0006 staged-rounds evolution) ---
//
// FULL-TRAJECTORY outcome-neutrality (the anti-sycophancy backstop, mandate #3 + the jury calibration
// band, PR #395): the staged rounds are a PRESENTATION-ONLY re-telling of the single-shot 0006 outcome.
// The comp resolves ONCE with the EXACT pre-staging RNG consumption (def draw then `resolveCompetition`
// directly on the beat rng), so the crown — and therefore EVERY downstream HOH/veto winner, nomination,
// eviction, eviction order, and who reaches jury — is BYTE-IDENTICAL to the non-staged model. The drop
// ORDER of the losers is the only new drama, derived PURELY from that roll's scores (`eliminationOrder`,
// consuming ZERO randomness), and the per-round reveals + the player's per-round approach (recorded as
// expression, committed-before/locked-after) consume no rng and mutate no game state — so nothing the
// staging adds can perturb the seeded trajectory.

/**
 * Build the competitor `CompetitionIntents` applying the player's approach. The math is verbatim
 * 0006/0028: stat-vs-type + bounded temperature + the LIVE soul emotional modifier (0041) + the declared
 * intent penalties (0028). NPCs compete (their approach is soul-motivated; for now they always compete,
 * matching the single-shot model's NPC path). The player is declared even when not in the field — it is
 * harmless (never read for a non-competitor) and keeps the resolution byte-identical to the baseline.
 */
function roundIntents(field: readonly EntityId[], ctx: SeasonCtx, playerApproach: Intent): CompetitionIntents {
  const intents = new CompetitionIntents();
  intents.declare(ctx.player, playerApproach);
  // 0006b: every NPC in the field gets a derived intent too, when the provider is wired (live only). With
  // it absent (pure tests + the calibration/UAT harness), NPCs fall through to CompetitionIntents' own
  // "compete" default ⇒ the roll is BYTE-IDENTICAL to the pre-feature model — the calibration spine holds.
  if (ctx.compIntentOf) {
    for (const id of field) {
      if (id === ctx.player) continue;
      intents.declare(id, ctx.compIntentOf(id, field));
    }
  }
  return intents;
}

/** The competitor projection (LIVE soul emotional modifier 0041 + hidden rest deficit, ADR 0006) the 0006 resolve reads. */
function competitorsOf(field: readonly EntityId[], ctx: SeasonCtx): Competitor[] {
  return field.map((id) => ({
    id, stats: ctx.statsOf(id), emotionalState: ctx.emotionalOf?.(id) ?? 0.5, restPenalty: ctx.restOf?.(id),
  }));
}

/** A throwaway WeekState for the legality helpers (they only read the fields they need). */
function weekState(s: LiveSeasonState, ctx: SeasonCtx): WeekState {
  const noms = s.nominees ?? [s.active[0]!, s.active[1]!];
  return {
    houseguests: s.active, player: ctx.player, hoh: s.hoh ?? s.active[0]!,
    nominees: noms, ...(s.outgoingHoh ? { outgoingHoh: s.outgoingHoh } : {}),
    ...(s.vetoHolder ? { vetoWinner: s.vetoHolder } : {}),
  };
}

/** Replacement nominees the HOH may name after a save (excludes HOH, noms, veto winner, the saved). */
function replacementOptions(s: LiveSeasonState, ctx: SeasonCtx, saved: EntityId | undefined = s.saved): EntityId[] {
  return selectableReplacements(weekState(s, ctx)).filter((h) => h !== saved);
}

function otherNominee(s: LiveSeasonState, saved: EntityId | undefined = s.saved ?? s.ceremony?.vetoOutcome?.saved): EntityId {
  return s.nominees!.find((n) => n !== saved)!;
}

/**
 * Resolve the eviction once a final vote target exists for the player (or none if NPC-only),
 * RECORDING the manner toward each responsible houseguest so jury management has live effect
 * (0037). `votesToEvict` is filled with each voter who voted for the evictee — those voters,
 * plus the HOH who put the nominees up, are the "responsible" houseguests the evictee reads.
 */
/** Tally one broadcast competition win into the holder's game resume (gameRespect, 2026-06-11). */
function creditResume(s: LiveSeasonState, id: EntityId): void {
  s.resume = s.resume ?? {};
  s.resume[id] = (s.resume[id] ?? 0) + 1;
}

/**
 * ORW-305: append an NPC decision's WHY to the hidden, append-only record (see `LiveSeasonState.decisionWhy`). A decision the engine
 * re-derives identically (a staged ceremony re-planned, a probe) is recorded once: same kind / decider / week / chosen / total ⇒ skipped.
 */
export function recordWhy(s: LiveSeasonState, by: EntityId, w: Omit<DecisionWhy, "by" | "week">): void {
  const log = (s.decisionWhy ??= []);
  const c = w.options[0];
  for (let i = log.length - 1; i >= 0 && i >= log.length - 64; i--) {
    const x = log[i]!;
    if (x.week !== s.week) break;
    if (x.kind === w.kind && x.by === by && x.options[0]?.option === c?.option && x.options[0]?.total === c?.total && x.options[1]?.option === w.options[1]?.option) return;
  }
  log.push({ ...w, by, week: s.week });
}
/** A `WhySink` bound to a live season + decider. */
const whySinkFor = (s: LiveSeasonState, by: EntityId): WhySink => (w) => recordWhy(s, by, w);

const WHY_DECISION: Partial<Record<DecisionWhy["kind"], { decision: DecisionKind; public: boolean }>> = {
  "nomination-target": { decision: "nominate", public: true }, "nomination-seat": { decision: "nominate", public: true }, replacement: { decision: "replacement", public: true },
  vote: { decision: "vote", public: false }, "tie-break": { decision: "vote", public: true }, veto: { decision: "veto", public: true }, "final-hoh-eviction": { decision: "final-hoh-evict", public: true },
};
/**
 * ORW-314: from a finished ORW-305 breakdown, build the decision's REAL reason (the goal that pulled, the named terms, the tactic), run `explainDecision`
 * through the adapter's seam and store both as hidden engine metadata. A record only: reads the breakdown and the agenda, draws no rng, changes no choice.
 */
function noteStatedReason(s: LiveSeasonState, ctx: SeasonCtx, by: EntityId, w: Omit<DecisionWhy, "by" | "week">): void {
  if (!ctx.statedReasonFor || !ctx.agendaPullFor || by === ctx.player) return; // NPC deciders only: a person's own choice is never given a stated reason
  const map = WHY_DECISION[w.kind];
  const chosen = w.options[0];
  if (!map || !chosen || chosen.role !== "chosen") return;
  // A backdoor names its REAL target off the block: the target record is skipped, the seat record (the two on the block) is the decision the house sees and the stated reason is the pawn line.
  if (w.kind === "nomination-target" && w.tactic === "backdoor") return;
  // ORW-578 part 2: the SECOND nominee gets a reason too (it used to get none outside a backdoor). A seat filled for being the house's biggest floater, or whose
  // floater pull outweighs every other push, is a pawn; a seat filled to break a duo, or on the reads, is direct.
  if (w.kind === "veto" && (w.rule === "holder-on-block-saves-self" || chosen.option === "hold")) return;
  const choice = chosen.option as EntityId;
  if (choice === by || !s.active.includes(choice)) return;
  const log = (s.statedReasons ??= []);
  if (log.some((r) => r.week === s.week && r.decider === by && r.decision === map.decision && r.real.choice === choice)) return;
  const pull = ctx.agendaPullFor(choice, by);
  const terms = termsFromWhy(chosen.terms, chosen.inputs);
  if (!terms.some((t) => t.name === "goal") && pull.value !== 0) terms.push({ name: "goal", value: map.decision === "veto" ? -pull.value : pull.value }); // a breakdown that did not carry the agenda term (a rule-based seat)
  const tactic: RealReason["tactic"] | undefined = w.kind === "nomination-seat" ? seatTacticOf(w.rule, chosen.terms) : w.tactic === "pawn" && w.kind === "replacement" ? "pawn" : w.kind === "nomination-target" || w.kind === "replacement" ? "direct" : undefined;
  const real: RealReason = { decision: map.decision, decider: by, choice, ...reasonGoalOf(map.decision, pull, terms), terms, ...(tactic ? { tactic } : {}) };
  const day = s.dayNumber ?? s.week;
  log.push({ week: s.week, day, decider: by, decision: map.decision, public: map.public, real, stated: ctx.statedReasonFor(real, day) });
}
/**
 * ORW-578 part 2: the tactic behind the SECOND nominee's seat. A backdoor seat is a backdoor; a seat filled for being the house's biggest floater, or whose
 * floater pull outweighs every other push (and is not breaking up a duo), is a pawn; anything else (a duo partner, the next read) is direct.
 */
export function seatTacticOf(rule: string | undefined, terms: ReadonlyArray<readonly [string, number]>): "backdoor" | "pawn" | "direct" {
  if (rule === "backdoor-ranks-2-3") return "backdoor";
  const term = (n: string): number => terms.find(([k]) => k === n)?.[1] ?? 0;
  if (term("duo-partner") > 0) return "direct";
  if (rule === "pawn-is-biggest-floater") return "pawn";
  return term("pawn-seat-floater") > 0 && terms.every(([k, v]) => k === "pawn-seat-floater" || v <= term("pawn-seat-floater")) ? "pawn" : "direct";
}
/**
 * ORW-578 part 2b: a veto holder who does NOT use the veto gives a reason aloud at the ceremony, about the HOH whose nominations they leave standing. The same seam as
 * every stated reason (NPC deciders in a played game only): the honest version is "keeping the nominations the same", and the candor roll can soften or cover it.
 */
export function noteVetoHoldReason(s: LiveSeasonState, ctx: SeasonCtx, holder: EntityId): void {
  if (!ctx.statedReasonFor || !ctx.agendaPullFor || holder === ctx.player || !s.hoh || s.hoh === holder || !s.active.includes(s.hoh)) return;
  const log = (s.statedReasons ??= []);
  if (log.some((r) => r.week === s.week && r.decider === holder && r.decision === "veto-hold")) return;
  const real: RealReason = { decision: "veto-hold", decider: holder, choice: s.hoh, terms: [] };
  const day = s.dayNumber ?? s.week;
  log.push({ week: s.week, day, decider: holder, decision: "veto-hold", public: true, real, stated: ctx.statedReasonFor(real, day) });
}
/** `whySinkFor` plus ORW-314's stated-reason record (inert unless the context supplies the agenda seam, i.e. a played game). */
const reasonSinkFor = (s: LiveSeasonState, ctx: SeasonCtx, by: EntityId): WhySink => (w) => { recordWhy(s, by, w); noteStatedReason(s, ctx, by, w); };

/** The house's CURRENT blocs (0043) — derived fresh per decision; [] when loyalty isn't wired. */
function currentBlocs(s: LiveSeasonState, ctx: SeasonCtx): Bloc[] {
  if (!ctx.loyaltyOf) return [];
  return detectBlocs({ rel: ctx.rel, active: s.active, loyaltyOf: ctx.loyaltyOf, ...(ctx.allianceTie ? { tieBoost: ctx.allianceTie } : {}) });
}

/** ORW-1293: the ballot `voter` means to cast between `fn` right now (their own read, blocs and promises included). A pure read: no rng, nothing recorded. */
export function voteIntentOf(s: LiveSeasonState, ctx: SeasonCtx, voter: EntityId, fn: [EntityId, EntityId]): EntityId {
  return voteChoice(voter, fn, ctx, currentBlocs(s, ctx), s.hoh ?? undefined);
}

/**
 * A voter's pick between the two final nominees — the enriched vote model (feature 0044, layered
 * on the 0002 threat read). The blend, every magnitude from `decisionConstants`:
 *
 *   threat × (1 + paranoia·moodWeight)   — self-protection: a rattled voter's nerves shout loudest (0041)
 *   + blocVoteTerm                        — vote WITH your bloc: shield a mate, lean toward the bloc's own majority pick (0043, ORW-972)
 *   − dealHonorWeight (if deal-bound)     — an open promise pulls the vote off the protected party (0039);
 *                                           a strong enough opposing read still BREAKS it — and the ledger
 *                                           reconciles that betrayal with its full consequence downstream
 *   − juryMgmt × trust(nominee → voter)   — light jury management: don't make a bitter juror needlessly (0014)
 *   − bondKeep × bond(voter → nominee)    — keep your own: voters protect the nominee THEY are bonded to,
 *                                           so the unattached houseguest loses the split (D4/E33 calibration)
 *
 * Engine-decided + bounded: the terms shade the threat-primary read, never replace it; voting
 * blocs vote TOGETHER because every member computes the same derived bloc (decision 0002).
 */
/** ORW-617: the ONE honor weight of a promise at a vote, for any holder: a formal deal and an honored called-in favor weigh the same, scaled by how far the voter trusts the other party. */
export function honorWeight(trust = 1): number { return DECISION.vote.dealHonorWeight * trust; }

export function voteChoice(
  voter: EntityId, fn: [EntityId, EntityId], ctx: SeasonCtx, blocs: readonly Bloc[] = [], hoh?: EntityId, why?: WhySink,
): EntityId {
  const V = DECISION.vote;
  // 0178 (Theme 3 slice 1): a voter whose SECRET PLAN is to flip on a nominee at this vote casts that vote - the plan decides it, not a small weight
  // (unless something bigger has happened since; the adapter's `flipVoteFor` checks that). Absent hook => byte-identical.
  const flipOn = ctx.flipVoteFor?.(voter, fn);
  if (flipOn !== undefined && fn.includes(flipOn)) {
    if (why) why({ kind: "vote", rule: "flip-plan", options: [{ option: flipOn, role: "chosen", total: 1, terms: [["deal", 1]] }, { option: fn[0] === flipOn ? fn[1] : fn[0], role: "runner-up", total: 0, terms: [] }] });
    return flipOn;
  }
  // ORW-723: a KEPT sincere vote promise BINDS the vote: the assured is spared and the other nominee takes it (a broken one, a planned betrayal and a faked one never bind; the adapter checks legality).
  const spared = ctx.assuranceBindsVoteFor?.(voter, fn);
  if (spared !== undefined && fn.includes(spared)) {
    const other = fn[0] === spared ? fn[1] : fn[0];
    if (why) why({ kind: "vote", rule: "assurance-bound", options: [{ option: other, role: "chosen", total: 1, terms: [["assurance", 1]] }, { option: spared, role: "runner-up", total: 0, terms: [] }] });
    return other;
  }
  // 0212 / ORW-1340: a bloc pact the voter agreed and their own keyed roll KEEPS binds the ballot to the pact's target (a broken one leaves the voter's own read; the adapter checks legality).
  const pactOut = ctx.blocPactBindsVoteFor?.(voter, fn);
  if (pactOut !== undefined && fn.includes(pactOut)) {
    const spared = fn[0] === pactOut ? fn[1] : fn[0];
    if (why) why({ kind: "vote", rule: "bloc-pact", options: [{ option: pactOut, role: "chosen", total: 1, terms: [["bloc", 1]] }, { option: spared, role: "runner-up", total: 0, terms: [] }] });
    return pactOut;
  }
  // The REFERENDUM ON THE HOH (PO ruling 2026-11-02): the HOH's target is the nominee the HOH reads
  // as the bigger threat. A voter aligned with the HOH gives it to them; an opposed voter keeps the
  // target and sends the pawn home. No HOH (or the voter IS the HOH, e.g. a tie-break) ⇒ no term.
  const B = RELATIONSHIP_CONSTANTS.baseline;
  // ORW-573 (Fable T1-5): in a played game the voter reads the HOH's target from what THEY know (`hohTargetReadFor`: what they were told, what the HOH said
  // aloud, how the block was set) - never the HOH's hidden threat numbers. ORW-574: without that hook, the voter's own read of the HOH's threat edges
  // (`perceivedThreatFor`). A headless sim carries neither hook and keeps the hidden read (byte-identical).
  const hohThreat = (n: EntityId): number => (ctx.perceivedThreatFor ? ctx.perceivedThreatFor(voter, hoh!, n) : ctx.rel.edge(hoh!, n).threat);
  const hohTarget = hoh && hoh !== voter && !fn.includes(hoh)
    ? (ctx.hohTargetReadFor ? ctx.hohTargetReadFor(voter, hoh, fn) : (hohThreat(fn[0]) >= hohThreat(fn[1]) ? fn[0] : fn[1]))
    : undefined;
  const centre = hohTarget ? ctx.hohReferendumCentre?.() : undefined;
  // ORW-634: the BOND only - an HOH is almost always read as more of a threat than the average houseguest (they just won), so folding threat in made every HOH
  // read as disliked (measured: 34 of 34) and kept the standing shield. The voter's own threat reads already sit on the nominees.
  const hohBond = hohTarget ? ctx.rel.bondStrength(voter, hoh!) : 0;
  const hohAlignment = hohTarget
    ? (centre !== undefined
      ? hohBond - centre // ORW-634: against the house's own typical bond
      : (ctx.rel.bondStrength(voter, hoh!) - (B.trust + B.affinity) / 2) - (ctx.rel.edge(voter, hoh!).threat - B.threat))
    : 0;
  const housePower = centre !== undefined ? V.housePowerAfterVeto : 0; // ORW-634: the house keeps the HOH's target unless aligned enough to give it to them
  const paranoia = Math.max(0, (0.5 - (ctx.emotionalOf?.(voter) ?? 0.5)) * 2); // 0 calm … 1 fully rattled
  const deals = ctx.dealsOf?.(voter) ?? [];
  const dealBound = (n: EntityId): boolean =>
    deals.some((d) => d.status === "open" && d.condition.promisors.includes(voter) && d.parties.includes(n) && n !== voter);
  // ORW-305: one pass - the named terms, in the exact order the score adds them; the score IS their left-to-right sum
  // (`a - b` is `a + (-b)` bit for bit, so the signed terms reproduce the original expression).
  // ORW-972: the bloc votes TOGETHER - its pull is toward the bloc's own majority pick (each member's read without the bloc term; the player only as this voter knows their stated vote)
  const blocPick = blocs.length ? blocVotePick(blocs, voter, fn, (m) => (m === ctx.player ? ctx.playerStatedVoteFor?.(voter, fn) : voteChoice(m, fn, ctx, [], hoh))) : undefined;
  // ORW-1079: a puppet-master or mentor leads this vote: the lean goes to the leader's own pick (a nominee leader keeps themself; the player as leader only as this voter knows their stated vote).
  const lead = ctx.steerLeadOf?.(voter);
  const leadPick = lead === undefined || lead.by === voter ? undefined
    : fn.includes(lead.by) ? (fn[0] === lead.by ? fn[1] : fn[0])
    : lead.by === ctx.player ? ctx.playerStatedVoteFor?.(voter, fn)
    : voteChoice(lead.by, fn, { ...ctx, steerLeadOf: undefined }, [], hoh);
  const termVals = (n: EntityId): number[] => [
    ctx.rel.edge(voter, n).threat * (1 + paranoia * (V.moodSelfProtectWeight * (ctx.paranoiaMult ?? 1))),
    blocVoteTerm(blocs, voter, n, blocPick),
    // ORW-37 half 2 (B41): a pre-show tie this voter holds with `n` (positive evicts, negative keeps: family keeps, a rival evicts). Absent provider => 0 => byte-identical.
    ctx.tieVotePushFor?.(n, voter) ?? 0,
    // 0085: a campaign to evict `n` that this voter is aware of pushes the vote toward `n` — bounded,
    // character-mediated, engine-tallied. Absent provider ⇒ 0 ⇒ byte-identical (the juryReach spine).
    ctx.campaignTiltFor?.(n, voter) ?? 0,
    // 0024: this voter's own residual memory of `n` (a grudge raises the odds they evict `n`, a favor lowers them).
    ctx.memoryTiltFor?.(n, voter) ?? 0,
    // B29: this voter's exploit tilt toward a visibly rattled `n` (decaying; absent provider => 0 => byte-identical).
    ctx.moodTiltFor?.(n, voter) ?? 0,
    // B3b / #2017: this voter's BELIEF that `n` is targeting them (`targets-me` claims, sometimes wrong) — read from claims, never the edge. Absent provider ⇒ 0 ⇒ byte-identical.
    ctx.beliefTiltFor?.(n, voter) ?? 0,
    // B4 slice 4: a KEPT casual assurance to `n` shields them (smaller than a formal deal's honor weight). Absent provider => 0 => byte-identical.
    -(ctx.assuranceVoteFor?.(n, voter) ?? 0),
    -(dealBound(n) ? honorWeight(ctx.dealTrustFor?.(voter, n) ?? 1) : 0), // 0160 (Ryne Q3): a deal weighs as much as the voter trusts the other party
    // ORW-574 (Fable T1-6): jury management reads how much `n` trusts the voter AS THE VOTER SEES IT (absent hook => `n`'s hidden edge, byte-identical)
    -(V.juryManagementWeight * (ctx.perceivedTrustFor ? ctx.perceivedTrustFor(voter, n, voter) : ctx.rel.edge(n, voter).trust)),
    -(V.bondKeepWeight * ctx.rel.bondStrength(voter, n)),
    n === hohTarget ? (centre !== undefined ? V.hohAlignmentWeight : V.hohReferendumWeight) * hohAlignment - housePower : 0,
    // ORW-314: this voter's AGENDA pull on `n` (revenge / get-them-out push, protect / alliance shield), full strength. Absent provider => 0 => byte-identical.
    ctx.agendaPullFor?.(n, voter).value ?? 0,
    // ORW-568 / 0181: the voter's real feeling for `n` keeps them (a friend is hard to cut, a stranger or a grudge is not). Absent provider => 0 => byte-identical.
    -(ctx.feelingKeepFor?.(n, voter) ?? 0),
    // 0171: a favor this voter was owed-and-honored to `n` at this vote shields them. Absent provider => 0 => byte-identical.
    -((ctx.favorShieldFor?.(n, voter) ?? 0) * (ctx.dealTrustFor?.(voter, n) ?? 1)), // ORW-617: scaled by trust like a deal, so any holder's honored favor weighs the same
    // 0180 part 2: the herd - where this voter has heard the house is going (tips a close call only). Absent provider => 0 => byte-identical.
    ctx.herdFor?.(n, voter, fn) ?? 0,
    // 0193 (ORW-623): at four left or fewer, the voter's own "can I beat you?" read. Absent provider => 0 => byte-identical.
    ctx.endgameFor?.(n, voter) ?? 0,
    // ORW-644: the nominee's plea, filled in below ONLY for an undecided voter (0 here => byte-identical without the hook).
    0,
    // ORW-1079: the lean toward the leader's pick (a puppet-master's, else a mentor's). Absent => 0 => byte-identical.
    lead !== undefined && leadPick === n ? lead.lean : 0,
  ];
  const v0 = termVals(fn[0]);
  const v1 = termVals(fn[1]);
  if (ctx.speechTiltFor && Math.abs(sumVals(v0) - sumVals(v1)) <= V.speechSwing) { // ORW-644: only an undecided voter is moved by a speech
    const at = VOTE_TERM_NAMES.indexOf("speech");
    v0[at] = ctx.speechTiltFor(fn[0], voter);
    v1[at] = ctx.speechTiltFor(fn[1], voter);
  }
  const s0 = sumVals(v0);
  const s1 = sumVals(v1);
  const pick = s0 >= s1 ? fn[0] : fn[1];
  if (why) {
    const names = VOTE_TERM_NAMES;
    const inputs = { paranoia, ...(centre !== undefined ? { hohBond, houseBond: centre } : {}) }; // ORW-634: the report splits the HOH's outcome by popularity from these
    const [cv, ov, other] = pick === fn[0] ? [v0, v1, fn[1]] : [v1, v0, fn[0]];
    const [cs, os] = pick === fn[0] ? [s0, s1] : [s1, s0];
    why({ kind: "vote", options: [whyOption(pick, "chosen", names, cv, cs, inputs), whyOption(other, "runner-up", names, ov, os, inputs)] });
  }
  return pick;
}

/** ORW-305: the vote score's term names, in the order `voteChoice` adds them. */
export const VOTE_TERM_NAMES = ["threat", "bloc", "pre-show-tie", "campaign", "memory", "mood", "belief", "assurance", "deal", "jury-management", "bond-keep", "hoh-referendum", "agenda", "feeling", "favor", "herd", "endgame", "speech", "steer"] as const;

/** Count the eviction votes (NPCs threat-driven; the player's own vote, if any) WITHOUT breaking a tie. */
function countEvictionVotes(s: LiveSeasonState, ctx: SeasonCtx, playerVote?: EntityId): {
  fn: [EntityId, EntityId]; votes: Record<EntityId, number>; voteOf: Map<EntityId, EntityId>;
} {
  const fn = s.finalNominees!;
  const voters = evictionVoters({ ...weekState(s, ctx), nominees: fn });
  const blocs = currentBlocs(s, ctx); // one derived read for the whole vote — the bloc votes together
  ctx.assuranceKeptAtTally?.(fn); // B4 slice 8: nominees are final here - settle the 'safe' assurances of everyone who stayed off the block
  ctx.favorsAtTally?.(fn, voters); // 0171: pass on and call in the favors owed to a nominee, before the first ballot
  ctx.blocPactsAtTally?.(fn, voters); // 0212: the week's bloc pacts are agreed before the first ballot (once per week)
  const votes: Record<EntityId, number> = { [fn[0]]: 0, [fn[1]]: 0 };
  const voteOf = new Map<EntityId, EntityId>();
  for (const v of voters) {
    const target = v === ctx.player && playerVote ? playerVote : voteChoice(v, fn, ctx, blocs, s.hoh ?? undefined, reasonSinkFor(s, ctx, v));
    votes[target]++;
    voteOf.set(v, target);
    if (ctx.assuranceVotedOut) ctx.assuranceVotedOut(v, target, voters); // B4 slice 4: voting the assured out breaks the assurance (SEALED ballot: ORW-15 - the fold is shared across every voter, never attributed to this one)
    if (ctx.assuranceKeptAtVote) ctx.assuranceKeptAtVote(v, fn[0] === target ? fn[1] : fn[0], voters); // B4 slice 8 (sealed, ORW-15): voting the OTHER nominee out spares this one => kept
  }
  ctx.votesCast?.(voteOf, fn); // ORW-1079: the steering record reads every eviction's ballots
  ctx.blocPactsAtCount?.(voteOf, votes, fn); // 0212: each pact resolves on the count; a break the count shows folds, sealed
  return { fn, votes, voteOf };
}

/**
 * How an evictee reads being moved against by a responsible houseguest (0037). Simple,
 * documented, defensible — the BDD only asserts the directional property. A houseguest the
 * evictee TRUSTED who moved against them ⇒ betrayed; an eviction the evictee did not see
 * coming (they read the houseguest as low-threat) ⇒ blindsided. ENGINE-ONLY (never crosses
 * the wall): it shapes the hidden jury lean, not any player-facing surface.
 */
function mannerToward(evictee: EntityId, responsible: EntityId, ctx: SeasonCtx): EvictionManner {
  const e = ctx.rel.edge(evictee, responsible);
  // PERSIST-2/BE-101: guard NaN → 0 — `intensity` below is written into the persisted
  // `LiveSeasonState.mannerByEvictee`, which the finale jury read consumes. Finite inputs
  // clamp exactly as before.
  const clamp01 = (x: number): number => (Number.isNaN(x) ? 0 : Math.max(0, Math.min(1, x)));
  // SOC-NEW-1/5: the read is GRADED off the actual edge — its severity tracks the relationship.
  const graded = (t: number): number => MANNER_GRADING.grievanceFloor + (1 - MANNER_GRADING.grievanceFloor) * clamp01(t);
  const { trustBetrayal, threatBlindside } = MANNER_THRESHOLDS;
  if (e.trust > trustBetrayal) {
    // Trusted them, yet they moved against me — the deeper the trust, the deeper the betrayal.
    return { betrayed: true, intensity: graded((e.trust - trustBetrayal) / (1 - trustBetrayal)) };
  }
  if (e.threat < threatBlindside) {
    // Read them as no threat — the more harmless they seemed, the bigger the blindside.
    return { blindsided: true, intensity: graded((threatBlindside - e.threat) / threatBlindside) };
  }
  // A clean, expected move — no grievance. SOC-NEW-5: respect is EARNED by threat (a feared rival
  // earns it; an ignored floater nets ~neutral, not a flat lift), graded from 0 at the blindside line.
  return { respected: true, intensity: clamp01((e.threat - threatBlindside) / (1 - threatBlindside)) };
}

/**
 * Record the evictee's manner read toward every responsible houseguest (HOH + evict-voters).
 * Jury management cuts BOTH ways: the player is recorded like any other responsible houseguest
 * (audit A5 — no exemption), so a juror the player blindsided/betrayed on the way out weighs that
 * against them at the player's own finale (0037 §4.2). ENGINE-ONLY: the number never crosses the wall.
 */
function recordEvictionManner(s: LiveSeasonState, evictee: EntityId, responsible: EntityId[], ctx: SeasonCtx): void {
  const map = (s.mannerByEvictee ??= {});
  const row = (map[evictee] ??= {});
  for (const r of responsible) {
    if (r === evictee) continue; // a houseguest is never "responsible" for their own eviction
    row[r] = mergeManner(row[r], mannerToward(evictee, r, ctx));
  }
}

/**
 * #1964: merge a fresh manner read into one already on file for the same (evictee, responsible) pair — OR the
 * booleans, keep the strongest intensity — so an earlier `recordDealBetrayal` flag is never erased by the eviction read.
 */
export function mergeManner(prior: EvictionManner | undefined, fresh: EvictionManner): EvictionManner {
  if (!prior) return fresh;
  const out: EvictionManner = { ...prior, ...fresh };
  for (const k of ["betrayed", "blindsided", "disrespected", "respected"] as const) {
    if (prior[k] || fresh[k]) out[k] = true;
  }
  // Precedence matches `mannerLeanOf`: a grievance (betrayed / blindsided / disrespected) supersedes `respected`, so one
  // eviction never counts toward both the loyalty and the treachery facets.
  if (out.betrayed || out.blindsided || out.disrespected) delete out.respected;
  // An ABSENT intensity means full strength (a boolean-only demerit), so it dominates a graded read.
  if (prior.intensity !== undefined || fresh.intensity !== undefined) {
    out.intensity = Math.max(prior.intensity ?? 1, fresh.intensity ?? 1);
  }
  return out;
}

/**
 * Record a broken-deal demerit (0039): the wronged party will weigh this betrayal against the
 * breaker in their later jury lean. Stored as `manner.betrayed` in the same map the finale reads
 * (`mannerFor`), merged so a later eviction-manner read keeps it rather than clobbering it.
 */
export function recordDealBetrayal(s: LiveSeasonState, wronged: EntityId, breaker: EntityId): void {
  const map = (s.mannerByEvictee ??= {});
  const row = (map[wronged] ??= {});
  row[breaker] = { ...(row[breaker] ?? {}), betrayed: true };
}

/**
 * E89: has the season's FIRST ceremony beat (the week-1 HOH result) resolved yet? Pure and
 * DERIVED — never stored: any of these only exist once at least one ceremony beat committed
 * (rollWeek clears `hoh` but bumps `week` and sets `outgoingHoh`, so the predicate stays true
 * for the rest of the season). Gates NPC approaches (`socialInitiatives`) per ruling #5:
 * move-in gets room to breathe before anyone "wants a word".
 */
export function firstCeremonyBeatResolved(s: LiveSeasonState): boolean {
  return (
    s.finished ||
    s.week > 1 ||
    s.evictionOrder.length > 0 ||
    s.outgoingHoh !== undefined ||
    s.hoh !== undefined ||
    s.nominees !== undefined
  );
}

// --- In-game time of day + the player's bedtime lever (ADR 0006) ----------------
//
// Time advances by PLAY, never a wall-clock (§Principle 1), and the clock NEVER interrupts a
// scene — it only marks how late it is getting (§Principle 2). The diegetic bound (the house
// thins as NPCs reach their bedtimes) lives in `awakeSet` (`./timeOfDay`); these helpers move the
// shared clock and the player's own bedtime/rest. All ENGINE-only mutations; no number crosses the
// wall, and an absent `timeOfDay` keeps the seeded sims byte-identical.

/**
 * Advance the clock by `hours`, projecting the public phase. Shared by the per-BEAT clock (substantive
 * ceremony play) and the per-CONVERSATION clock (Extension 1 — lingering within a beat). The live field
 * `nightDepth` carries the clock-HOUR (8..32) in the 24-hour model (the field name is legacy; the value is
 * the hour-of-day). A fresh day initializes to the 8am wake.
 *
 * `wrapAtEnd` governs the bitter end:
 *  - `true` (the per-BEAT path): crossing the next 8am WRAPS to a new day and banks "running on empty" —
 *    the player outlasted the whole house without turning in (their tiredness today is a full night up).
 *  - `false` (the per-CONVERSATION path): CLAMP just below the 8am wake, never auto-bank — a long engaged
 *    scene can press time to the bitter pre-dawn edge but NEVER skips the player past their own bedtime
 *    choice (ADR 0003 / the lull rule). The night ends only when the player turns in or a ceremony lands.
 */
function advanceClockBy(s: LiveSeasonState, hours: number, wrapAtEnd: boolean): void {
  if (s.finished) return;
  if (s.playerRetired) { s.nightDepth = s.wakeHour ?? WAKE_HOUR; s.timeOfDay = DAY_START; s.playerRetired = false; return; } // P4d: an early riser wakes at their own hour
  if (s.nightDepth === undefined) { s.nightDepth = WAKE_HOUR; s.timeOfDay = DAY_START; return; }
  if (!wrapAtEnd && hours > 0 && s.nightDepth >= CLOCK.phaseStartsHour.night) s.nightTurns = (s.nightTurns ?? 0) + 1; // ORW-322: the player lingered into the night (their own choice)
  const next = s.nightDepth + hours;
  if (next >= DAY_END_HOUR) {
    if (wrapAtEnd) {
      // A full night passed without the player turning in — they were "up" to the 8am forced wake
      // (Principle 6 is theirs: nobody sent them to bed). They wake the next morning running on empty:
      // last awake to the bitter end ⇒ the maximum sleep debt.
      // ORW-322: ...but ONLY if the player actually lingered into the night. Ceremony-beat hours are presentation (felt durations differ from the flat default), and a debt banked off them made the outcome depend on
      // presentation time (0119 "the felt duration never changes who wins"). Debt comes from the player's choice to stay up (night conversation ticks), or their turnIn hour.
      if ((s.nightTurns ?? 0) > 0) {
        s.lastSleepDepth = chosenBedHour(s, DAY_END_HOUR);
        s.lastSleepPhase = s.lastSleepDepth;
      }
      s.longNightForcedHours = undefined;
      s.nightTurns = undefined;
      s.napHoursToday = undefined; s.napWake = undefined; // 0148: a new day - the nap credit resets with the night
      s.wakeHour = undefined;
      s.dayNumber = (s.dayNumber ?? 1) + 1; // A69: a real night passed - it is a new day
      s.nightDepth = WAKE_HOUR;
      s.timeOfDay = DAY_START;
      return;
    }
    // The per-conversation path holds at the bitter pre-dawn edge (no auto-bank): the player owns bedtime.
    s.nightDepth = DAY_END_HOUR - 0.0001;
    s.timeOfDay = phaseForHour(s.nightDepth);
    return;
  }
  s.nightDepth = next;
  s.timeOfDay = phaseForHour(next);
}

/** The beats that make up one eviction night (0047 staged reveal + the F3 final eviction). */
const EVICTION_EVENT_BEATS: ReadonlySet<Beat> = new Set<Beat>([
  "eviction", "eviction-reveal", "eviction-goodbye", "eviction-result", "final-eviction",
]);
/** The beats that make up the finale (0037: statements, Q&A, the vote, the reveal, the winner). */
const FINALE_EVENT_BEATS: ReadonlySet<Beat> = new Set<Beat>(["finale", "finale-reveal", "finale-result"]);

/**
 * PO ruling 2026-11-01 — "eviction night and the finale take about two in-game hours, total". Returns the
 * hours a resolved beat should charge the clock when it belongs to a multi-step event, or `null` when it
 * does not (the caller keeps its normal per-beat cost). The event's whole budget (`budgetHours`, the
 * eviction span) is charged on its FIRST step and every later step costs 0, tracked on `s.eventClock` so
 * it survives a save/restart mid-event. `weekBefore` is the week as it stood BEFORE the beat resolved
 * (the eviction result rolls the week inside the same step). No rng; clock-path only.
 */
export function eventBeatHours(s: LiveSeasonState, beat: Beat, weekBefore: number, budgetHours: number, spreadSteps?: number): number | null {
  const key = EVICTION_EVENT_BEATS.has(beat) ? `eviction:w${weekBefore}`
    : FINALE_EVENT_BEATS.has(beat) ? "finale"
    : null;
  if (key === null) return null;
  // ORW-262 — for a game a person is playing (`spreadSteps` given) the budget is SPREAD over the event's
  // steps (like a staged competition's rounds) so each message moves the clock a believable slice, and the
  // closing step settles whatever is left. Omitted ⇒ the original front-loaded charge (headless sims stay byte-identical).
  const closing = beat === "eviction-result" || beat === "final-eviction" || beat === "finale-result";
  return spreadClockHours(s, "event", key, budgetHours, spreadSteps !== undefined && spreadSteps > 0 ? spreadSteps : 0, closing);
}

/**
 * ORW-281 slice 4a - the ONE clock-spread helper (replaces the old compClock / eventClock copies). An event's whole `budget` hours are SPREAD over `steps` presentation
 * steps (each non-closing step charges budget/steps, the closing step settles whatever is left; `steps <= 0` front-loads everything on the first call). Tracked per `key` in
 * its slot (`comp` = `s.compClock`, `event` = `s.eventClock`) so it survives a save/restart mid-event. Clock path only: no rng, no fold.
 */
export function spreadClockHours(s: LiveSeasonState, slot: "comp" | "event", key: string, budget: number, steps: number, closing: boolean): number {
  const cur = slot === "comp" ? s.compClock : s.eventClock;
  const spent = cur?.key === key ? cur.spent : 0;
  const remaining = Math.max(0, budget - spent);
  const hours = steps > 0 && !closing ? Math.min(remaining, budget / steps) : remaining;
  const next = { key, spent: spent + hours };
  if (slot === "comp") s.compClock = next; else s.eventClock = next;
  return hours;
}

/**
 * ORW-232 slice 3 (Ryne 2026-11-10: "Comps should take several hours. They should never be one message and should always be a full play by play"): a staged competition's
 * hours are SPREAD over its rounds instead of landing as one jump at the crown. A non-final round charges its share (the hours still unpaid / the reveals still to come,
 * itself and the crown included - ORW-838: rounds played before the clock started are never charged, and their share must not pile onto the crown); the crown
 * charges only what is left, so the whole competition still costs `feltHours` in total (a save with no rounds charged still pays all of it at the crown, as before). Tracked
 * on `s.compClock` (key `comp:w<week>:<beat>`), its own slot beside the eviction budget. Clock path only: no rng, no fold; the outcome and the drop order are untouched.
 */
export function competitionRoundHours(s: LiveSeasonState, beat: Beat, feltHours: number): number | null {
  const c = s.competition;
  if (!c || feltHours <= 0) return null;
  const key = `comp:w${s.week}:${beat}`;
  const spent = s.compClock?.key === key ? s.compClock.spent : 0;
  const toCome = Math.max(1, Math.ceil((c.stillIn.length - 1) / stagedBatchSize(c.field.length))); // the later reveals, the crown among them
  const hours = Math.max(0, feltHours - spent) / (toCome + 1);
  s.compClock = { key, spent: spent + hours };
  return hours;
}

/** The crown's share: whatever the rounds left of the competition's felt hours (all of it when no round was charged). */
export function competitionCrownHours(s: LiveSeasonState, beat: Beat, feltHours: number): number {
  const key = `comp:w${s.week}:${beat}`;
  return spreadClockHours(s, "comp", key, feltHours, 0, true);
}

/**
 * Advance the per-beat clock by a resolved SUBSTANTIVE beat. Defaults to the flat `CLOCK.perBeatHours`
 * (byte-identical to the pre-0119 model); 0119 passes the beat's own FELT duration (a quick ceremony ~1h,
 * a comp ~3h, an eviction ~2h) so different events cost different amounts of the in-game day. The felt
 * duration is only ever passed when the per-conversation clock is live (the caller gates it), so golden
 * replay (per-conversation clock off, master on) keeps the flat default and the fixture is unchanged.
 */
export function advanceClock(s: LiveSeasonState, hours: number = CLOCK.perBeatHours): void {
  if (longNightRunning(s) && s.nightDepth !== undefined && !s.finished) { // ORW-652: one continuous night - a fraction of the usual hours, and the day never rolls until the second eviction is done
    s.nightDepth = Math.min(s.nightDepth + hours * LONG_NIGHT_BEAT_SCALE, DAY_END_HOUR - 0.0001);
    s.timeOfDay = phaseForHour(s.nightDepth);
    return;
  }
  advanceClockBy(s, hours, true);
}

/**
 * ORW-696 (B2-3, ADR 0006): the bed hour that counts toward sleep debt for the night just ended. A double-eviction long night is one nobody can turn in during (the player is held, the house
 * is awake), so the hours it ran are waived: the stamp is the real hour minus those forced hours. The stamp is the SAME `lastSleepDepth` every NPC's debt reads as the night's end, so
 * the player and the house are charged alike (only hours anyone chose to stay up after the night count). No long night ran => the hour unchanged (byte-identical). Pure.
 */
export function chosenBedHour(s: Pick<LiveSeasonState, "longNightForcedHours">, hour: number): number {
  return Math.max(WAKE_HOUR, hour - (s.longNightForcedHours ?? 0));
}

/** ORW-652: is the second cycle of a double-eviction night running in a game that keeps it as one long night? Pure read of persisted state (a restore resumes it identically). */
export function longNightRunning(s: Pick<LiveSeasonState, "longNight" | "playedGame" | "twist">): boolean {
  return s.longNight === true && s.playedGame === true && s.twist?.kind === "double-eviction" && s.twist.phase === "running";
}

/**
 * 0066 Phase-2 (Extension 1) — advance the clock as the player lingers/plays WITHIN a beat (one player
 * social turn). `hours` is the scene's committed felt duration (Extension 5 — type-bounded; defaults to the
 * small per-conversation floor). Pacing-only: it presses the day's finite scheming time turn-by-turn but
 * NEVER rushes — it clamps just below the 8am wake and never wraps the night without the player's own
 * `turnIn` (or a ceremony beat), so it can never skip the player past their bedtime decision. A no-op when
 * the clock hasn't initialized (the very first beat starts the day; lingering only matters once running).
 */
export function advanceClockPerConversation(s: LiveSeasonState, hours: number = CLOCK.perConversationHours): void {
  if (s.nightDepth === undefined) return; // the day hasn't started; the per-beat clock initializes it
  advanceClockBy(s, hours, false);
}

/**
 * P4c - tick the clock by ONE message's few in-game minutes. Continuous (no scene lump, no cap/floor), so a scheduled event can interrupt mid-conversation. Clamps at the
 * pre-dawn edge, never wraps the night, no-op before the day starts. Pure, no rng.
 */
export function advanceClockPerMessage(s: LiveSeasonState, hours: number): void {
  if (s.nightDepth === undefined) return;
  if (hours > 0) advanceClockBy(s, hours, false);
}

/** ORW-116 (b): record that the night in front of the CURRENT beat's day-break has been crossed (by the player's own turn-in). */
export function markNightGateCrossed(s: LiveSeasonState): void {
  switch (s.beat) {
    case "hoh-competition": s.firstNightPassed = true; if (s.week > 1) s.preHohNightPassed = true; break; // ORW-258: week 1+ keeps the original firstNightPassed write (headless sims byte-identical); week 2+ also arms its own gate
    case "nominations": s.preNomsNightPassed = true; break;
    case "veto-competition": s.preVetoNightPassed = true; break;
    case "veto-ceremony": s.preVetoCeremonyNightPassed = true; break;
    case "eviction": s.preEvictionNightPassed = true; break;
    default: break;
  }
}

/** ORW-281: is the live loop at the veto DRAW (stage A of the `veto-competition` beat, before the six exist)? The ONE definition of "draw stage" - the schedule, the night gate and the advance all read it. */
export function vetoDrawStage(s: Pick<LiveSeasonState, "beat" | "vetoField">): boolean {
  return s.beat === "veto-competition" && !s.vetoField;
}

/**
 * ORW-565 (Ryne: "the veto draw should always be in the morning"): in a game a person is playing, the draw is due in the MORNING band of the veto day and nowhere else. If the clock is already
 * past the morning (the afternoon starts) and the draw has not begun (no ceremony open, nothing pending), it missed its slot. We do NOT run it late and we do NOT rewind the clock: the day's
 * night gate is simply re-armed, so the draw waits for the next morning through the SAME machinery every event already uses (ORW-258: the house turns in, or the clock reaches the next 8am, and the
 * day-break comes first). That cannot deadlock (the night always ends: the player turns in or the clock runs out) and cannot skip a day of the season structure (the veto day moves one day later;
 * every beat after it keeps its order). It is a pure read of persisted state, so a restore across it holds the same way. Headless sims are never `playedGame`, so they are untouched.
 */
export function drawMissedMorning(s: Pick<LiveSeasonState, "beat" | "vetoField" | "playedGame" | "nightDepth" | "ceremony" | "pending" | "preVetoNightPassed" | "twist">): boolean {
  return s.playedGame === true && s.nightDepth !== undefined && s.preVetoNightPassed === true && vetoDrawStage(s) && !s.ceremony && !s.pending
    && s.twist?.phase !== "running" && s.nightDepth + 1e-6 >= CLOCK.phaseStartsHour.afternoon;
}

/** ORW-116 (b): would the NEXT ordinary advance be a night-gate day-break (the beat that rolls the night)? Pure read of the same one-shot flags `advance` tests. */
export function nightBreakPending(s: LiveSeasonState): boolean {
  if (s.twist?.phase === "running" || s.nightDepth === undefined) return false;
  switch (s.beat) {
    case "hoh-competition": return s.week === 1 ? !s.firstNightPassed && (s.dayNumber ?? 1) < 2 : s.playedGame === true && !s.preHohNightPassed; // ORW-258: only for a game a person is playing (clockInteractive): headless calibration sims keep their cadence // ORW-258: every week's HOH is the day AFTER the eviction
    case "nominations": return !s.preNomsNightPassed;
    case "veto-competition": return vetoDrawStage(s) && (!s.preVetoNightPassed || drawMissedMorning(s)); // ORW-565: a draw that missed its morning waits for the next one // ORW-281: the night before the DRAW (the competition shares the draw day)
    case "veto-ceremony": return !s.preVetoCeremonyNightPassed;
    case "eviction": return !s.preEvictionNightPassed && !s.eviction;
    default: return false;
  }
}

/**
 * ORW-116 (b), Ryne's rule: the night is NEVER auto-run. With the clock live, the people stay social through the evening and the night until the PLAYER turns in, or the clock reaches the next 8am
 * (full sleep debt, no forced bedtime). So a night-gate day-break (the beat that rolls the night) is HELD until the night is over; a plain advance, an NPC-ceremony pre-resolve, or a chained step
 * can no longer slide the game overnight. No clock (`nightDepth` unset) => never held.
 */
export function nightHeld(s: LiveSeasonState): boolean {
  return s.clockInteractive === true && !nightIsOver(s);
}

export function nightIsOver(s: LiveSeasonState): boolean {
  if (s.nightDepth === undefined) return true;
  return s.playerRetired === true || s.nightDepth >= DAY_END_HOUR - 0.01;
}

/** ORW-116 (a): the clock-hour the first night starts at when the premiere ends (the premiere and toast are the evening; the night is the social night after). */
export const FIRST_NIGHT_HOUR = 20;
/** ORW-116: time passes through the premiere entrances/toast (NOT a player conversation, so it does not arm the night-hold). Clamped below the pre-dawn edge. */
export function tickPremiereClock(s: LiveSeasonState, hours: number): void {
  if (s.nightDepth === undefined || hours <= 0) return;
  s.nightDepth = Math.min(s.nightDepth + hours, DAY_END_HOUR - 0.0001);
  s.timeOfDay = phaseForHour(s.nightDepth);
}
/** ORW-116: the houseguests ENTER at 4pm - the evening band starts at this same hour (`CLOCK.phaseStartsHour.evening`), so the premiere and the toast are the EVENING. The in-game clock starts here at the premiere entry and runs for real through the entrances and the toast (no jump). */
export const PREMIERE_ENTRY_HOUR = 16;
/** Hours each premiere entrance / toast release costs (time passing, not a skip): 16 entrances put the toast in the evening. */
export const PREMIERE_STEP_HOURS = 0.15;

/**
 * #1320 night-gate — cross the night to the NEXT MORNING as a clean day boundary (the HOH→nominations
 * gate: nominations must not land the same in-fiction moment as the crown). Unlike the per-beat/per-
 * conversation clock this is not a bounded nudge — it deliberately banks the whole night and resets to
 * the 8am wake, so the nominations resolve on Day 2 (the canonical cadence). PURE, no rng. A no-op until
 * the clock is running (the first ceremony beat starts the day). No sleep debt is stamped here: the night
 * between the crown and the noms is a normal night's rest, and any real deficit is (re)banked by the
 * player's own `turnIn` / the per-beat wraps during the days of play that follow before the next comp.
 */
export function crossToNextDay(s: LiveSeasonState): void {
  if (s.nightDepth === undefined) return; // dormant until the per-beat clock starts the day
  // A69: a REAL night is crossed only if the clock has moved past this morning's wake. Just after the player's turn-in the clock sits AT the wake (the turn-in's recap already moved the day), so
  // crossing again is the same morning - not a second night.
  if (s.nightDepth > (s.wakeHour ?? WAKE_HOUR) + 1e-6) s.dayNumber = (s.dayNumber ?? 1) + 1;
  // ORW-116 (b): the player outlasted the whole night without turning in (the clock sat at the bitter pre-dawn edge) - they wake at 8am running on empty: FULL sleep debt, same as the per-beat wrap.
  if (!s.playerRetired && s.nightDepth >= DAY_END_HOUR - 0.01) { s.lastSleepDepth = chosenBedHour(s, DAY_END_HOUR); s.lastSleepPhase = s.lastSleepDepth; }
  s.longNightForcedHours = undefined;
  s.wakeHour = undefined;
  s.nightTurns = undefined; // ORW-322: a new night starts counting from zero
  s.napHoursToday = undefined; s.napWake = undefined; // 0148: a new day - the nap credit resets with the night
  s.nightDepth = WAKE_HOUR;
  s.timeOfDay = DAY_START;
  s.playerRetired = false;
}

/**
 * The player's bedtime lever (§Principle 6): the player CHOOSES to turn in. Captures the clock-HOUR they
 * retired at as last night's bedtime (an early night ⇒ rested, a pre-dawn riser even; outlasting the house
 * past midnight ⇒ real debt), then rolls to the next 8am wake. Never auto-called — only the player's own
 * action fires it. A no-op once the game is over or the player has left.
 */
export function playerTurnIn(s: LiveSeasonState, player: EntityId): void {
  if (s.finished || playerHasLeft(s, player)) return;
  const clocked = s.nightDepth !== undefined; // ORW-873 (review of #4321): a turn-in before the clock runs is no night to log
  const hour = s.nightDepth ?? WAKE_HOUR;
  s.lastSleepDepth = chosenBedHour(s, hour); // ORW-696: the hours a long night forced awake are not counted against the player (nor, through the shared stamp, any NPC)
  s.lastSleepPhase = s.lastSleepDepth; // legacy field name; now the clock-hour the player was last awake to
  s.longNightForcedHours = undefined;
  s.playerRetired = true;
  s.nightTurns = undefined; // ORW-322: the player chose bed; their debt is the bed hour just stamped
  s.napHoursToday = undefined; // 0148: a night in bed resets the nap credit along with the night
  s.napWake = undefined;
  // ORW-116 (b): the night the player just took IS the night the pending day-break would have rolled. Mark that gate crossed (the turn-in already rolled the day), or the clock ticks that follow (which clear
  // `playerRetired`) would leave the gate held again - a second night nobody asked for.
  if (nightBreakPending(s)) markNightGateCrossed(s);
  // P4d: wake = min(8am, bedtime + 8h) - an EVENING bed wakes early; midnight or later wakes at 8am (debt as before).
  const wake = wakeHourAfterBed(hour);
  s.wakeHour = wake === WAKE_HOUR ? undefined : wake;
  s.nightDepth = wake;
  s.timeOfDay = DAY_START;
  if (clocked) (s.turnInLog ??= []).push({ day: s.dayNumber ?? 1, bedHour: hour, wakeHour: wake }); // ORW-873: bed and wake hour, so a wake that looks wrong in play can be read back
}

/** 0148: the nap factor (0 < f <= 1) on today's deficit: every NAP.halvingHours of nap halves what is left, never to zero. 1 with no nap (byte-identical). Pure. */
export function napFactor(hoursNappedToday: number | undefined): number {
  const h = hoursNappedToday ?? 0;
  return h > 0 ? Math.pow(0.5, h / NAP.halvingHours) : 1;
}

/** The player's hidden sleep deficit from last NIGHT alone (0..1), before any nap credit - what the multi-night fatigue meter accrues (its own history is never rewritten by a nap). */
export function playerNightDeficit(s: LiveSeasonState): number {
  return restDeficitForDepth(s.lastSleepDepth ?? WAKE_HOUR);
}

/** The player's hidden sleep deficit today (0..1) — graded by the clock-hour they were last awake to, eased by any nap taken today (0148). */
export function playerRestDeficit(s: LiveSeasonState): number {
  return playerNightDeficit(s) * napFactor(s.napHoursToday);
}

/**
 * An NPC's hidden sleep deficit (0..1) — keyed off the ACTUAL night, not static aptitude, in the 24-hour
 * model. 0066 Extension 4 (the fairness fix, owner 2026-07-12) makes the NPC's night EMERGENT and
 * INDEPENDENT of the player's bedtime: an NPC is up to their own `emergentBedtimeHour` — a night-owl
 * lingers to their chronotype bedtime ONLY with late-night COMPANY (`company` = other natural owls still
 * up), and beds down at the social floor (midnight, or later if the player kept the house up) ALONE. So an
 * owl who genuinely stayed up (with company) pays their OWN debt whether or not the player did — while a
 * lone owl on a dead night pays nothing (the debt is EARNED, never a flat archetype tax). `bedDepthOverride`
 * (a clock-hour) lets the adapter inject the conflict-drained chronotype bedtime.
 *
 * `company` OMITTED (0) collapses the emergent bedtime to the social floor, whose DEFICIT is byte-identical
 * to the pre-Extension-4 player-capped `min(bedHour, nightRanTo)` — so the seeded calibration spine and the
 * `sleepEconomyFairness` gate are unmoved; the earned-debt behavior fires only when the adapter passes the
 * live co-owl company count. No completed night yet ⇒ 0 (nobody is tired before the first night ends).
 */
export function npcRestDeficit(
  s: LiveSeasonState,
  stats: { physical: number; social: number },
  id?: EntityId,
  bedDepthOverride?: number,
  company = 0,
): number {
  const nightEnd = s.lastSleepDepth ?? WAKE_HOUR;
  if (nightEnd <= WAKE_HOUR) return 0; // no night has completed (or a fresh morning) ⇒ nobody carries debt
  const bedHour = bedDepthOverride ?? bedtimeDepthFor(stats, id);
  return restDeficitForDepth(emergentBedtimeHour(bedHour, company, nightEnd));
}

/** Record the evictee as out (evictionOrder + remove from the live house). Does NOT roll the week. */
function removeEvictee(s: LiveSeasonState, evictee: EntityId): void {
  s.evictee = evictee;
  // ORW-1087: jury membership is decided here, once, from the record as it stands at this eviction.
  s.jurorIds ??= s.evictionOrder.slice(preJuryEvictionCount(s));
  if (s.evictionOrder.length >= s.active.length + s.evictionOrder.length - 11 && !s.jurorIds.includes(evictee)) s.jurorIds.push(evictee);
  s.evictionOrder.push(evictee);
  s.active = s.active.filter((h) => h !== evictee);
}

/** Roll into the next week (or the finale at Final 3 → 2): clear the week's ceremony state. */
function rollWeek(s: LiveSeasonState): void {
  // 0133 — the week's public digest, taken BEFORE the ceremony state clears. No rng, no fold. A twist night's
  // second eviction (same week number) gets its own line.
  (s.weekDigests ??= []).push({
    week: s.week, hoh: s.hoh ?? null, nominees: [...(s.finalNominees ?? s.nominees ?? [])],
    vetoHolder: s.vetoHolder ?? null, vetoUsed: !!s.vetoUsed, evictee: s.evictee ?? null,
    juryCount: jurorsOf(s).length,
    ...(s.vetoUsed && s.replacement ? { replacement: s.replacement } : {}),
    ...(s.vetoUsed && s.saved ? { saved: s.saved } : {}),
  });
  s.outgoingHoh = s.hoh;
  s.hoh = undefined; s.nominees = undefined; s.nominationTarget = undefined; s.vetoField = undefined; s.vetoDrawnAtAbs = undefined;
  s.vetoHolder = undefined; s.vetoUsed = false; s.saved = undefined;
  s.replacement = undefined; s.finalNominees = undefined; s.vetoComp = undefined;
  s.preNomsNightPassed = undefined; // #1320: re-arm the night-gate for the new reign (undefined ⇒ serialization-neutral)
  if (s.preHohNightPassed !== undefined) s.preHohNightPassed = undefined; // ORW-258: the next week's HOH is its own day, after the eviction night
  // Phase 3a — re-arm the rest of the cadence's day-breaks for the new reign (undefined ⇒ serialization-neutral).
  s.preVetoNightPassed = undefined;
  s.preVetoCeremonyNightPassed = undefined;
  s.preEvictionNightPassed = undefined;
  if (s.active.length <= 2) {
    s.beat = "finale";
    return;
  }
  // 0025/B53 — a SEALED double eviction fires NOW: the same night runs a compressed second cycle
  // (HOH → noms → veto → vote, the hard rules verbatim — the outgoing HOH just set above cannot
  // play the second crown). Same week number: one twist night, two eviction ceremonies. Needs a
  // big-enough house (> 3 after the first eviction) to run a meaningful cycle; otherwise the
  // sealed twist simply never fires (0048's "the twist that never fired").
  if (s.twist?.phase === "pending" && s.twist.kind === "double-eviction" && s.active.length > 3) {
    s.twist = { kind: s.twist.kind, phase: "running" };
    if (longNightRunning(s) && s.nightDepth !== undefined) s.longNightStartHour = s.nightDepth; // ORW-696: remember where the forced night began
    s.beat = "twist-reveal";
    return;
  }
  if (s.twist?.phase === "running") {
    // The second evictee just walked out — the twist night is complete (exactly once).
    (s.firedTwists ??= []).push({ kind: s.twist.kind, beat: s.week });
    s.twist = undefined;
    if (s.longNightStartHour !== undefined && s.nightDepth !== undefined) s.longNightForcedHours = Math.max(0, s.nightDepth - s.longNightStartHour); // ORW-696: the hours the night itself ran
    s.longNightStartHour = undefined;
  }
  s.week += 1; s.beat = "hoh-competition";
  // B4 slice 5: an open casual assurance older than the horizon lapses (no longer binding) at the week roll. The ledger exists ONLY when ORWELL_ASSURANCES is on, so off => untouched.
  lapseAssurancesAtRoll(s);
  lapsePactsAtRoll(s); // 0212: last week's open pacts lapse (absent ledger => no-op)
  if (s.twistPlan) {
    // 0025 REACTIVE: the standing pool watches the live house and arms the ONE twist the house
    // has now earned (if any). Evaluated once per roll ⇒ at most one arms per week (the cooldown).
    armReactiveTwist(s);
  } else {
    // Legacy pre-scheduled path (flag off): arm a sealed twist scheduled for the week we just rolled
    // into; it stays invisible until the night's eviction lands (the reveal IS the firing).
    const due = maybeFireTwist(s.week, s.reserve ?? []);
    if (due && !s.twist) s.twist = { kind: due.kind, phase: "pending" };
  }
}

// ── 0025 reactive twists: the live-loop wiring (behind ORWELL_REACTIVE_TWISTS via `s.twistPlan`) ──

/** Jurors seated so far. Cast size is conserved (active + evicted); the first `castSize−11` evictions
 *  are pre-jury, everything after is a juror (a battle-back returnee drops out of this count). */
function juryCountOf(s: LiveSeasonState): number {
  return jurorsOf(s).length;
}

/** The compact live snapshot the reactive triggers read. */
function twistSignalsOf(s: LiveSeasonState): TwistSignals {
  return { activeCount: s.active.length, juryCount: juryCountOf(s), lopsidedStreak: s.lopsidedStreak ?? 0 };
}

/** The already-fired kinds PLUS a granted-but-unplayed secret veto, so neither re-arms (at most once). */
function firedOrGrantedKinds(s: LiveSeasonState): TwistKind[] {
  const set = new Set((s.firedTwists ?? []).map((t) => t.kind));
  if (s.secretVeto) set.add("secret-veto");
  return [...set];
}

/** Grant the sealed one-time safety to an underdog — the fewest-resume active houseguest (engine-only). */
function grantSecretVeto(s: LiveSeasonState): void {
  const holder = [...s.active].sort((a, b) => (s.resume?.[a] ?? 0) - (s.resume?.[b] ?? 0))[0];
  if (holder) s.secretVeto = { holder, used: false };
}

/** Arm whichever twist the reactive plan says the house has just earned (at most one per roll). */
function armReactiveTwist(s: LiveSeasonState): void {
  if (s.twist) return; // a double-eviction is already armed/mid-flight this cycle
  const kind = triggeredTwist(s.twistPlan!, twistSignalsOf(s), firedOrGrantedKinds(s));
  if (kind === "double-eviction") {
    s.twist = { kind, phase: "pending" }; // fires as the compressed second cycle next roll (existing machinery)
  } else if (kind === "battle-back") {
    s.beat = "battle-back"; // resolved in `advance` (needs ctx + rng) before this week's HOH comp
  } else if (kind === "secret-veto" && !s.secretVeto) {
    grantSecretVeto(s); // sealed; "fires" only if/when the holder plays it off the block
  }
}

/**
 * E-1 (2026-11-04) — re-raise the `spectator-choice` card for a player who chose WATCH, so they can switch to SKIP ON THE CARD (the card-only binding stays: the model
 * still cannot commit it). Pure state change, no rng. `true` ⇒ the card is now (or already was) open; `false` ⇒ nothing to raise (no spectator, finished, or SKIP —
 * skip is irreversible, the caller refuses).
 */
export function raiseSpectatorChoice(s: LiveSeasonState, player: EntityId): boolean {
  if (s.finished || !s.spectator || s.spectator.mode !== "watch") return false;
  if (s.pending) return s.pending.kind === "spectator-choice";
  s.pending = { kind: "spectator-choice", by: player, modes: [...SPECTATOR_MODES], again: true };
  return true;
}

/**
 * ORW-1195: the Final HOH's eviction (third place) gets the same send-off every staged eviction does - the remaining finalists' goodbye messages (folded into the
 * evictee's manner, exactly as `goodbye` does) and the evictee's exit interview (stance + the crowd they walked out to), recorded for `exitInterviews`. No rng.
 * A PLAYER evictee's interview and a player finalist's goodbye are their own pending decisions (the engine never authors them): the ceremony's steps raise them.
 */
function finalSendOff(s: LiveSeasonState, ctx: SeasonCtx, evictee: EntityId, week: number, crowd: import("./audience").CrowdReaction | undefined): NonNullable<CeremonyProgress["sendOff"]> {
  const row = (s.mannerByEvictee ??= {})[evictee] ??= {};
  const goodbyes: Array<{ sender: EntityId; tone?: GoodbyeTone }> = [];
  for (const sender of s.active) {
    if (sender === evictee || sender === ctx.player) continue;
    const tone = goodbyeTone(sender, evictee, ctx);
    row[sender] = { ...(row[sender] ?? {}), ...goodbyeMannerFor(tone) };
    goodbyes.push({ sender, tone });
  }
  if (s.active.includes(ctx.player) && evictee !== ctx.player) goodbyes.push({ sender: ctx.player }); // a surviving player's goodbye is theirs, last (as in a staged eviction)
  if (evictee === ctx.player) return { evictee, goodbyes, ...(crowd ? { crowd } : {}) }; // the player's own interview is a pending decision, recorded when they answer
  const stance = npcExitStance(evictee, s);
  (s.exitInterviews ??= []).push({ week, evictee, stance, ...(crowd ? { crowd } : {}) });
  return { evictee, goodbyes, stance, ...(crowd ? { crowd } : {}) };
}

/** ORW-1195: after the player answers a goodbye or exit-interview card inside the Final HOH's eviction ceremony, hand the ceremony back to its watch steps (the last step closes it). */
function resumeFinalEvictionSendOff(s: LiveSeasonState): void {
  const c = s.ceremony;
  if (c?.kind !== "final-eviction" || !c.sendOff) return;
  if (c.at + 1 >= c.steps.length) s.ceremony = undefined;
  else s.pending = { kind: "ceremony-step", by: s.hoh ?? c.sendOff.evictee, binding: false };
}

/** Atomic eviction (record manner + remove + roll) - used by the non-staged paths (Final-3 0045). */
function applyEviction(s: LiveSeasonState, evictee: EntityId, ctx: SeasonCtx, responsible: EntityId[]): CeremonyProgress["sendOff"] {
  const finalEviction = s.active.length === 3; // ORW-1195: only the Final HOH's eviction (the sole caller with three left) gets the send-off
  const week = s.week;
  const crowd = finalEviction ? ctx.exitCrowd?.(evictee) : undefined;
  recordEvictionManner(s, evictee, responsible, ctx);
  removeEvictee(s, evictee);
  const sendOff = finalEviction ? finalSendOff(s, ctx, evictee, week, crowd) : undefined;
  if (s.active.length === 2) ctx.promiseFinalTwoSettled?.([...s.active]); // ORW-586 slice 4: the Final 2 is set
  rollWeek(s);
  return sendOff;
}

// --- Self-eviction (0061): the player's voluntary walk-out ----------------------

/** True once the player has genuinely left the game — voted/comp'd out, or a confirmed walk-out. */
export function playerHasLeft(s: LiveSeasonState, player: EntityId): boolean {
  return s.evictionOrder.includes(player);
}

/**
 * Step 1 (§4.2): raise the OOC `self-evict` confirmation. Changes NO game state — it does NOT evict,
 * the house never hears it, and it sits ALONGSIDE any ceremony `pending` so it is legal at any beat
 * (§4.6). A no-op once the player has already left. Idempotent.
 */
export function requestSelfEviction(s: LiveSeasonState, ctx: SeasonCtx): void {
  if (s.finished || playerHasLeft(s, ctx.player)) return;
  s.selfEvictPending = true;
}

/** Cancel the confirmation (§4.2): clear it; the player plays on, ACTIVE and unchanged. */
export function cancelSelfEviction(s: LiveSeasonState): void {
  s.selfEvictPending = false;
}

/**
 * Step 2 (§4.1) — execute a CONFIRMED self-eviction. The player walks out: this is a REAL, recorded
 * transition. The present house WITNESSES the departure (the returned BeatEvent's participants); the
 * player is removed through the SAME exit bookkeeping every player exit uses (`removeEvictee` → the
 * 0046 `evictionOrder` door), the resentment manner is recorded so souls fold it (§4.4), and the
 * forfeit flag (`selfEvicted`) marks the EXIT-ENTIRELY terminal seat (owner decision #1 — never a
 * juror's seat). The season ends for the player here: a quit is terminal. Resolved at this SAFE
 * point (the loop's `pending`/`eviction` sub-state is untouched — never mid-ceremony, §4.6).
 *
 * Returns the witnessed `self-eviction` BeatEvent — the adapter records it (non-hidden, player in the
 * witness set) and folds its hidden impact, exactly like any other witnessed beat (§4.1 / 0023).
 */
export function applySelfEviction(s: LiveSeasonState, ctx: SeasonCtx): BeatEvent {
  const player = ctx.player;
  // The active house in the moment the player walks witnesses the departure. (The fold is the
  // PRESENT HOUSE's read of the leaver — relief/shock/shifted threat — done adapter-side, §4.4; it
  // is NOT the evictee-grievance direction of a vote-out, so we don't record an eviction manner here.)
  const present = s.active.filter((h) => h !== player);
  removeEvictee(s, player);            // the 0046 exit door: evictionOrder + remove from the live house
  s.selfEvictPending = false;
  s.selfEvicted = true;                // owner decision #1: forfeit — the seat reads "evicted" by phase
  s.finished = true;                   // a quit ends the player's game — terminal recap (0048) unseals
  s.beat = "complete";
  return { beat: "self-eviction", content: `${player} self-evicts and walks out of the house`, participants: [player, ...present] };
}

// --- Live eviction sub-loop (0047) --------------------------------------------

/** How many houseguests leave a goodbye message (bounded; seeded selection of the remaining house). */
const GOODBYE_MESSAGE_COUNT = 3;

/** A seeded Fisher–Yates shuffle (does not mutate the input) — the engine-decided reveal order. */
function seededShuffle<T>(items: readonly T[], rng: RandomnessSource): T[] {
  const a = [...items];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(rng.next() * (i + 1));
    [a[i], a[j]] = [a[j]!, a[i]!];
  }
  return a;
}

/**
 * The tone of a houseguest's goodbye message to the evictee — DERIVED from real relationship state
 * (anti-sycophancy: never narration). A houseguest who liked the evictee sends a warm one; a cold read
 * sends a cold one; otherwise a respectful nod. (0047 §4.)
 */
export type GoodbyeTone = "warm" | "respectful" | "cold";

/** The legal goodbye tones the PLAYER may choose for their own message (E34). */
export const GOODBYE_TONES: readonly GoodbyeTone[] = ["warm", "respectful", "cold"];

export function goodbyeTone(sender: EntityId, evictee: EntityId, ctx: SeasonCtx): GoodbyeTone {
  const e = ctx.rel.edge(sender, evictee);
  if (e.affinity >= 0.6) return "warm";
  if (e.affinity <= 0.35) return "cold";
  return "respectful";
}

/**
 * How a goodbye tone folds into the evictee's read of the sender (feeds jury lean, 0014/0037 §4.2).
 * SOC-NEW-1: the tone is recorded as the `goodbye` field, applied with bounded PRECEDENCE in
 * `mannerLeanOf` — it can soften a grievance toward zero or lift/sting a clean departure, but a warm
 * tone can no longer be ADDED on top to launder a betrayal (the old `{respected}` merge bug).
 */
export function goodbyeMannerFor(tone: GoodbyeTone): EvictionManner {
  return { goodbye: tone };
}

/**
 * An NPC evictee's exit-interview stance (0130), DERIVED from the manner of their eviction
 * (anti-sycophancy — the reaction is grounded in what happened, never free-authored): a houseguest who
 * feels BETRAYED leaves bitter, one who was BLINDSIDED leaves defiant, an evictee moved out cleanly
 * (respected) leaves gracious. Read-only over the already-recorded manner rows toward the responsible
 * houseguests — it draws NO rng and mutates NO state, so it can never perturb the seeded trajectory.
 */
export function npcExitStance(evictee: EntityId, s: LiveSeasonState): ExitStance {
  const rows = Object.values(s.mannerByEvictee?.[evictee] ?? {});
  if (rows.some((m) => m.betrayed || m.disrespected)) return "bitter";
  if (rows.some((m) => m.blindsided)) return "defiant";
  return "gracious";
}

/** The deterministic exit-interview beat line (0130) — the narrator voices it richly from the moment. */
function exitInterviewContent(evictee: EntityId, stance: ExitStance, crowd?: import("./audience").CrowdReaction): string {
  const walked = crowd === undefined ? "" : crowd === "silence" ? ", having walked out to near silence" : crowd === "mixed" ? ", having walked out to a mixed crowd" : `, having walked out to ${crowd}`;
  return `${evictee} sits with the producers for their exit interview, leaving ${stance}${walked}`;
}

/**
 * The seeded houseguests who leave a goodbye message (from the house remaining after the eviction).
 * E34: the PLAYER is never engine-selected here — the engine must not author the player's goodbye
 * or assert a tone computed from their hidden edge. A surviving player is appended as the LAST
 * sender by `commitStagedEviction`, where the goodbye stage pauses for their own decision.
 */
function selectGoodbyeSenders(s: LiveSeasonState, evictee: EntityId, player: EntityId, rng: RandomnessSource): EntityId[] {
  const remaining = s.active.filter((h) => h !== evictee && h !== player);
  return seededShuffle(remaining, rng).slice(0, Math.min(GOODBYE_MESSAGE_COUNT, remaining.length));
}

/** The revealed-only tally of an in-progress reveal: votes read so far for each nominee. */
function revealedTally(e: EvictionProgress): Record<EntityId, number> {
  const tally: Record<EntityId, number> = { [e.nominees[0]]: 0, [e.nominees[1]]: 0 };
  for (let i = 0; i < e.revealIx; i++) tally[e.voteOf[e.revealOrder[i]!]!]! += 1;
  return tally;
}

/** Begin the staged eviction: precompute the (already-decided) votes + the seeded reveal order. */
function beginEviction(s: LiveSeasonState, ctx: SeasonCtx, rng: RandomnessSource, playerVote: EntityId | undefined): void {
  const { fn, voteOf } = countEvictionVotes(s, ctx, playerVote);
  if (s.ceremony?.kind === "eviction") syncBallotSteps(s.ceremony, voteOf.size, playerVote !== undefined);
  s.eviction = {
    stage: "votes",
    nominees: fn,
    revealOrder: seededShuffle([...voteOf.keys()], rng),
    voteOf: Object.fromEntries(voteOf),
    revealIx: 0,
    goodbyeFrom: [],
    goodbyeIx: 0,
  };
}

/**
 * Advance the live eviction ONE step (0047). votes (reveal one at a time, seeded) → the result lands
 * on the LAST vote (tally + HOH tie-break) → goodbye (an evictee goodbye + goodbye messages whose tone
 * folds into manner) → the house rolls into the next week. Pauses (returns null with `s.pending` set)
 * only for the player-HOH tie-break; everything else resolves deterministically.
 */
function advanceEviction(s: LiveSeasonState, ctx: SeasonCtx, rng: RandomnessSource): BeatEvent | null {
  const e = s.eviction!;
  switch (e.stage) {
    case "votes": {
      if (e.revealIx < e.revealOrder.length) {
        // Reveal a BATCH of ballots this advance (live-verify 2026-06-27): one ballot per advance made a
        // 14-voter eviction a ~14-advance slog of inert beats and let the model race ahead of the engine.
        // The batch size is derived from the TOTAL ballot count (stable + restart-safe — no extra state),
        // so the votes stage lands in ~4-8 rounds. PRESENTATION ONLY: the seeded reveal ORDER, the
        // precomputed tally, and the evictee on the LAST ballot are all unchanged; NO randomness here.
        const batch = s.ceremony?.kind === "eviction" ? 1 : stagedEvictionBatchSize(e.revealOrder.length); // ORW-291 (B): a staged ceremony reads ONE ballot per step
        const from = e.revealIx;
        const to = Math.min(from + batch, e.revealOrder.length);
        e.revealIx = to;
        if (s.ceremony?.kind === "eviction") {
          s.ceremony.at = s.ceremony.steps.indexOf("ballot") + to - 1; // the open step is the ballot just read
          // ORW-791: every ballot step is a WATCH step the player presses Continue on, like the speeches - including after the player's own vote card (which reads the first ballot). A press (or a typed
          // "next") is one engine step; a typed message that is not a press drives none (ORW-703). Played staged ceremonies only (this branch never runs for a headless sim).
          s.pending = { kind: "ceremony-step", by: s.hoh ?? ctx.player, binding: false };
        }
        // E12: eviction votes are SECRET BALLOTS — the reveal reads the ballot(s), never the voter
        // ("a vote to evict X…" / "N votes to evict X"). `voteOf` stays engine-internal (manner/deal
        // reconciliation); attributions unseal only in the 0048 post-season retrospective. Anonymized
        // and never a cumulative tally or the evictee — `revealedTally` stays revealed-only.
        const participants = e.revealOrder.slice(from, to).map((voter) => e.voteOf[voter]!);
        return { beat: "eviction-reveal", content: batchedRevealContent(e, from, to), participants };
      }
      // The last vote is read: the tally decides (HOH breaks a tie — the player HOH pauses, B44).
      const tally = revealedTally(e);
      let evictee: EntityId;
      if (tally[e.nominees[0]]! > tally[e.nominees[1]]!) evictee = e.nominees[0];
      else if (tally[e.nominees[1]]! > tally[e.nominees[0]]!) evictee = e.nominees[1];
      else {
        if (s.hoh === ctx.player) { s.pending = { kind: "tie-break", by: ctx.player, nominees: e.nominees }; return null; }
        evictee = voteChoice(s.hoh!, e.nominees, ctx, currentBlocs(s, ctx), undefined, (w) => reasonSinkFor(s, ctx, s.hoh!)({ ...w, kind: "tie-break" }));
        // B4 review fix: the HOH's tie-break is a vote too - it breaks (evicts the assured) or keeps (spares) their assurances like any ballot.
        ctx.assuranceVotedOut?.(s.hoh!, evictee);
        ctx.assuranceKeptAtVote?.(s.hoh!, e.nominees[0] === evictee ? e.nominees[1] : e.nominees[0]);
      }
      return commitStagedEviction(s, ctx, evictee, rng);
    }
    case "goodbye": {
      if (e.goodbyeIx < e.goodbyeFrom.length) {
        const sender = e.goodbyeFrom[e.goodbyeIx]!;
        if (sender === ctx.player) {
          // E34: the engine NEVER authors the player's goodbye — no beat fires until the player
          // chooses their own tone (the prose is the model's to voice from that choice).
          s.pending = { kind: "goodbye-message", by: ctx.player, evictee: e.evictee!, tones: [...GOODBYE_TONES] };
          return null;
        }
        e.goodbyeIx += 1;
        const tone = goodbyeTone(sender, e.evictee!, ctx);
        // The tone folds into the evictee's manner toward the sender (merged — a goodbye is the last word).
        const row = (s.mannerByEvictee![e.evictee!] ??= {});
        row[sender] = { ...(row[sender] ?? {}), ...goodbyeMannerFor(tone) };
        return { beat: "eviction-goodbye", content: `${sender} leaves ${e.evictee} a ${tone} goodbye message`, participants: [sender, e.evictee!] };
      }
      e.stage = "exit-interview";
      return advanceEviction(s, ctx, rng);
    }
    case "exit-interview": {
      // 0130 — after the house's goodbyes, the evictee is interviewed by the producers: they see + react
      // to their goodbye messages and tell their side. Fires for EVERY staged eviction (the same scope as
      // the goodbye stage). INERT to the seeded spine: it draws no rng and mutates no seeded state — the
      // NPC stance is a read-only derivation of the already-fixed manner; the record feeds only the 0048
      // retrospective. So the eviction order / finalists / winner are byte-identical to the pre-0130 model.
      if (!e.exitInterviewDone) {
        const crowd = ctx.exitCrowd?.(e.evictee!); // ORW-624: the walk out comes first; a player-evictee hears their own crowd before their interview
        if (e.evictee === ctx.player) {
          // The player IS the evictee: their exit interview is their own — a real pending decision (never
          // engine-authored), exactly like the E34 goodbye message. No beat fires until they answer.
          s.pending = { kind: "exit-interview", by: ctx.player, evictee: e.evictee, stances: [...EXIT_STANCES] };
          return null;
        }
        const stance = npcExitStance(e.evictee!, s);
        (s.exitInterviews ??= []).push({ week: s.week, evictee: e.evictee!, stance, ...(crowd ? { crowd } : {}) });
        e.exitInterviewDone = true;
        return { beat: "exit-interview", content: exitInterviewContent(e.evictee!, stance, crowd), participants: [e.evictee!] };
      }
      e.stage = "result";
      return advanceEviction(s, ctx, rng);
    }
    case "result": {
      const evictee = e.evictee!;
      // 0133 — a PRE-JURY-evicted PLAYER chooses how to follow the rest of the season (once). The card is the
      // player's own choice; nothing here draws rng or mutates seeded state.
      if (evictee === ctx.player && !s.selfEvicted && !s.spectatorOffered && isPreJuryEvictee(s, ctx.player)) {
        s.pending = { kind: "spectator-choice", by: ctx.player, modes: [...SPECTATOR_MODES] };
        return null;
      }
      s.eviction = undefined;
      if (s.ceremony?.kind === "eviction") s.ceremony = undefined; // ORW-281 4d: the ceremony closes with the result, before the week rolls
      rollWeek(s); // the week's ceremony state clears and the house rolls on (or into the finale)
      return { beat: "eviction-result", content: `${evictee} leaves the house`, participants: [evictee] };
    }
  }
}

/** The vote itself: a player voter pends their ballot; otherwise the NPC votes are decided and the (anonymized) reveal starts. Shared by the one-beat path and the 4d speeches step. */
function startEvictionVote(s: LiveSeasonState, ctx: SeasonCtx, rng: RandomnessSource): BeatEvent | null {
  const fn = s.finalNominees!;
  const voters = evictionVoters({ ...weekState(s, ctx), nominees: fn });
  if (ctx.swingAtVote) {
    const blocs = currentBlocs(s, ctx);
    const previews: Array<{ voter: EntityId; pick: EntityId; gap: number }> = [];
    for (const v of voters) {
      if (v === ctx.player) continue;
      let gap = 0;
      const pick = voteChoice(v, fn, ctx, blocs, s.hoh ?? undefined, (w) => {
        const o = w.options;
        const top = o.find((x) => x.role === "chosen"), run = o.find((x) => x.role === "runner-up");
        gap = Math.max(0, (top?.total ?? 0) - (run?.total ?? 0));
      });
      previews.push({ voter: v, pick, gap });
    }
    ctx.swingAtVote({ nominees: fn, voters, previews });
  }
  if (voters.includes(ctx.player)) {
    s.pending = { kind: "eviction-vote", by: ctx.player, nominees: fn };
    return null;
  }
  // The player is HOH or a nominee: NPC votes are decided; stage the one-at-a-time reveal (0047).
  beginEviction(s, ctx, rng, undefined);
  return advanceEviction(s, ctx, rng);
}

/** Once the evictee is known: record responsible manner, remove them, seed the goodbyes, open that stage. */
function commitStagedEviction(s: LiveSeasonState, ctx: SeasonCtx, evictee: EntityId, rng: RandomnessSource): BeatEvent {
  const e = s.eviction!;
  e.evictee = evictee;
  // E12: the ballots are recorded ENGINE-ONLY for the 0048 retrospective unsealing — the week's
  // secret votes become tellable only once the season is over.
  (s.voteRecord ??= []).push({ week: s.week, evictee, voteOf: { ...e.voteOf } });
  ctx.triadsAtResult?.({ evictee, voteOf: e.voteOf, hoh: s.hoh ?? undefined }); // 0174: a close vote's deciding ballot, history only
  const votesToEvict = Object.entries(e.voteOf).filter(([, t]) => t === evictee).map(([v]) => v);
  ctx.evictionCountPublic?.({ evictee, evictVotes: votesToEvict.length, voters: Object.keys(e.voteOf) }); // 0154: the count is public now; counts and the eligible list only, never who voted for whom
  // ORW-342: the vote leaves some houseguests with a question (who voted against me / who flipped), answered from their OWN deduction, never the ballot. Played games only.
  if (s.playedGame === true) {
    // The FINAL eviction block (after the veto and any replacement), not the original nominees; one question per holder per week (a double eviction must not collide on the same ref).
    const have = (s.voteQuestions ??= []);
    for (const q of questionsAfterVote({ week: s.week, evictee, nominees: e.nominees, voteOf: e.voteOf, player: ctx.player }, ctx.rel)) if (!have.some((h) => h.ref === q.ref)) have.push(q);
  }
  // 0025 reactive: track the lopsided-eviction streak (the secret-veto trigger's "steamroll" signal).
  // A near-unanimous eviction (all-but-≤1 of a meaningful vote) extends the streak; a close vote resets it.
  const totalVoters = Object.keys(e.voteOf).length;
  const lopsided = totalVoters >= 3 && votesToEvict.length >= totalVoters - 1;
  s.lopsidedStreak = lopsided ? (s.lopsidedStreak ?? 0) + 1 : 0;
  // 0110 — the jury grudge folds on WHO THE EVICTEE BELIEVES moved against them, not the true secret
  // ballot. When deduction is on, the evictee deduces the defectors by process of elimination from the
  // PUBLIC count + eligible pool + their own reads (a belief that CAN be wrong); when off, we fold the
  // true `votesToEvict` exactly as before ⇒ byte-identical (no deduction runs, no sub-rng is drawn). The
  // HOH (public) is always responsible directly. `voteRecord` above keeps the TRUE tally for the 0048 unseal.
  const believedVoters = ctx.voteDeduction
    ? deduceEvictionVoters(
        evictee, Object.keys(e.voteOf), votesToEvict.length,
        ctx.rel, new SeededRandom(deductionSeed(evictee, s.week)),
      ).believed
    : votesToEvict;
  // #1790 — store the POSSIBLY-WRONG deduced set on engine-only season state for jury-house blame
  // routing (AC1). NEVER projected to any surface — this is an engine-only store.
  (s.deducedCulprits ??= {})[evictee] = believedVoters;
  // A62 - remember WHICH of those blames are wrong (flag-gated; no rng, no new draw): a mend appeal can later correct exactly these.
  if (ctx.jurorProfiles && ctx.voteDeduction) {
    const wrong = believedVoters.filter((v) => v !== evictee && !votesToEvict.includes(v) && v !== s.hoh);
    if (wrong.length) (s.mistakenBlame ??= {})[evictee] = wrong;
  }
  // #2017 S0a — mirror the evictee's possibly-wrong deduction into the belief store as `voted-against-me` claims (origin `deduced`). Flag-gated: OFF ⇒
  // the store is never created. Written from values already computed above (no rng, no new draw) and read by nothing, so it moves no outcome.
  if (ctx.npcBeliefs && ctx.voteDeduction) {  // only a REAL 0110 deduction is a belief: with deduction off `believedVoters` is the true ballot
    const store = (s.beliefs ??= {});
    for (const v of believedVoters) {
      recordClaim(store, { holder: evictee, kind: "voted-against-me", subject: v, value: true, origin: "deduced", confidence: DEDUCED_CLAIM_CONFIDENCE, week: s.week });
    }
  }
  recordEvictionManner(s, evictee, [s.hoh!, ...believedVoters], ctx);
  removeEvictee(s, evictee);          // out now — the last vote landed; the result is public
  e.goodbyeFrom = selectGoodbyeSenders(s, evictee, ctx.player, rng);
  // E34: a SURVIVING player always gets jury management's signature lever — their own goodbye
  // message, last, as a real pending decision (never engine-authored, never engine-toned).
  if (s.active.includes(ctx.player)) e.goodbyeFrom.push(ctx.player);
  e.stage = "goodbye";
  if (s.ceremony?.kind === "eviction") { if (evictee === ctx.player) s.ceremony = undefined; else s.ceremony.at = s.ceremony.steps.length - 1; } // ORW-281 4d: the engine committed the evictee - the 'result' step begins (an evicted player is out of the house, so no hold)
  return { beat: "eviction", content: `${evictee} is evicted`, participants: [evictee] };
}

// --- Live finale sub-loop (0037) ----------------------------------------------

/**
 * The juror's directed read of a finalist, as the jury math (0014) wants it. The reliability term
 * is CENTERED on the edge baseline (E54): a juror with no protective track record reads 0 (neutral),
 * demonstrated loyalty reads positive, proven disloyalty negative — `juryLean` weights it below
 * relationship+manner.
 *
 * 0100 — the ACCUMULATED jury-house grudge (`s.juryGrudge[juror][finalist]`, bounded + saturated) is
 * folded in here, ALONGSIDE the recorded manner: it lowers the juror's BOND read (trust + affinity)
 * of the finalist, so a juror the jury house soured on goes in colder than the snapshot at their own
 * eviction implied. This is the ONLY change to the vote path — a richer (still hidden) lean INPUT; the
 * tally/tie-break/reveal are reused verbatim. Absent grudge (the default, or with `ORWELL_JURY_HOUSE`
 * off) ⇒ a zero subtraction ⇒ byte-identical to the pre-feature read. The grudge is sized UNDER the
 * manner lean (`JURY_HOUSE.adjustmentCap < |MANNER_LEAN.betrayed|`), so it DEEPENS jury management,
 * never swamps it. ENGINE-ONLY: no number crosses the wall.
 */
function edgeAsJuryRel(s: LiveSeasonState, juror: EntityId, finalist: EntityId, ctx: SeasonCtx): JuryRel {
  const e = ctx.rel.edge(juror, finalist);
  const grudge = s.juryGrudge?.[juror]?.[finalist] ?? 0;
  const cool = (x: number): number => Math.max(0, Math.min(1, x - grudge));
  return {
    // The grudge cools the bond read toward the finalist (clamped to [0,1]); threat/reliability are
    // unchanged. A colder bond lowers `juryLean`'s relationship term, exactly as a hardened room should.
    trust: cool(e.trust),
    affinity: cool(e.affinity),
    threat: e.threat,
    reliability: e.reliability - RELATIONSHIP_CONSTANTS.baseline.reliability,
  };
}

/** The recorded manner the evictee/juror read toward a finalist (empty if none). */
function mannerFor(s: LiveSeasonState, juror: EntityId, finalist: EntityId): EvictionManner {
  return s.mannerByEvictee?.[juror]?.[finalist] ?? {};
}

/**
 * A62 - the manner a juror weighs when VOTING. Flag-off (or no mistaken blame) => exactly `mannerFor`. With `ORWELL_JUROR_PROFILES` on, a juror who WRONGLY blames this finalist (0110 deduction error) carries
 * the grievance as `mistaken`; if the finalist made the `mend` appeal to that juror, the mistaken grievance is dissolved (the juror's held mistake is corrected). A TRUE grievance is never dissolved.
 */
export function mannerForVote(s: LiveSeasonState, ctx: SeasonCtx, f: FinaleProgress, juror: EntityId, fin: EntityId): EvictionManner {
  const base = mannerFor(s, juror, fin);
  if (!ctx.jurorProfiles || !s.mistakenBlame?.[juror]?.includes(fin)) return base;
  if (f.appeals[fin]?.[juror] !== "mend") return { ...base, mistaken: true };
  // ORW-129: a mend FADES the mistaken grievance, it does not erase it - the grievance flags stay, at MEND_TRACE.residual of their strength (a small lingering doubt). A TRUE grievance is never touched here.
  const { mistaken: _m, ...rest } = base;
  const hadGrievance = !!(rest.betrayed || rest.blindsided || rest.disrespected);
  return hadGrievance ? { ...rest, intensity: (rest.intensity ?? 1) * MEND_TRACE.residual } : rest;
}

/** Record the appeal a finalist made to a juror (appeals[finalist][juror]). */
function recordAppeal(f: FinaleProgress, finalist: EntityId, juror: EntityId, appeal: FinaleAppeal): void {
  (f.appeals[finalist] ??= {})[juror] = appeal;
}

/**
 * The appeal a finalist made to a juror — their recorded choice, or `undefined` if NONE was made.
 * With the 18-Q&A finale every juror questions BOTH finalists (audit A6 ruling), so in a complete
 * finale every (finalist, juror) pair is answered; an absent appeal means the finalist DID NOT answer
 * that juror (e.g. a player who skipped/abandoned the finale). SOC-NEW-4 (#567): we no longer launder
 * a missing answer into `bestAppeal` (the argmax-OPTIMAL choice) — that scored not-answering as
 * answering perfectly, a player-favoring anti-sycophancy violation. The caller floors a missing appeal.
 */
function appealMade(
  f: FinaleProgress, finalist: EntityId, juror: EntityId,
): FinaleAppeal | undefined {
  return f.appeals[finalist]?.[juror];
}

/**
 * The finale-performance term for a finalist toward a juror. A RECORDED appeal scores by its actual
 * `appealEffect`; an ABSENT appeal (the finalist never answered this juror) scores at the FLOOR — the
 * weakest effect available against this juror, never the argmax-best. So failing to answer can never
 * beat actually answering (SOC-NEW-4 / #567, anti-sycophancy).
 */
function appealPerf(
  f: FinaleProgress, finalist: EntityId, juror: EntityId, ctx: SeasonCtx, s: LiveSeasonState,
): number {
  const rel = edgeAsJuryRel(s, juror, finalist, ctx);
  const manner = mannerFor(s, juror, finalist);
  const made = appealMade(f, finalist, juror);
  if (made !== undefined) return appealEffect(made, rel, manner);
  // No appeal made — score the floor (the worst appeal this juror could have heard), so not-answering
  // is strictly no better than the weakest real answer.
  return Math.min(...FINALE_APPEALS.map((a) => appealEffect(a, rel, manner)));
}

/** Begin the live finale: lock the Final 2, the last-9 jury, and the engine choreography. */
function beginFinale(s: LiveSeasonState): FinaleProgress {
  const finalists: [EntityId, EntityId] = [s.active[0]!, s.active[1]!];
  const jury = jurorsOf(s).slice(-9);
  const script = buildFinaleScript(finalists, jury);
  return {
    stage: "statements", finalists, jury, script,
    statementIx: 0, questionIx: 0, appeals: {}, revealIx: 0,
  };
}

/**
 * Precompute every juror's vote ONCE (so the tally and the one-at-a-time reveal agree), driving
 * each through `castJuryVote` with the engine lean (relationship + recorded manner) and the
 * BOUNDED finale performance (`appealEffect` of the appeal actually made). The player's own juror
 * vote, if any, is already recorded and is preserved. Deterministic for a given seed.
 */
/** The other finalist in the pair. */
function otherFinalist(finalists: [EntityId, EntityId], fin: EntityId): EntityId {
  return finalists[0] === fin ? finalists[1] : finalists[0];
}

/** A2 / ORW-318: the juror's OWN voting profile (flag-gated; no rng), or undefined. */
function jurorProfileFor(ctx: SeasonCtx, juror: EntityId): ReturnType<typeof jurorProfile> | undefined {
  if (!ctx.jurorProfiles) return undefined;
  const fromCharacter = ctx.jurorArchetypeFor?.(juror); // ORW-318: the juror's style from who they are
  return fromCharacter ? profileOfArchetype(fromCharacter) : jurorProfile(juror, ctx.jurorProfileSalt ?? 0);
}

/** ORW-1694: a finalist's resume as the jury reads it: competition wins plus half a win per kept deal (capped). */
export function resumeOf(s: LiveSeasonState, ctx: SeasonCtx, id: EntityId): number {
  return resumeOfWins(s.resume?.[id] ?? 0, ctx.movesOf?.(id) ?? 0);
}

/** A juror's lean toward a finalist as its named parts (bond+manner+reliability, game respect, memory, grudge), the vote's own terms. Reads state only; no rng. */
function jurorLeanParts(s: LiveSeasonState, ctx: SeasonCtx, f: FinaleProgress, juror: EntityId): (fin: EntityId) => number[] {
  const prof = jurorProfileFor(ctx, juror);
  // 0182 PR 3: the grudge adds only what the manner term and the memory term do not already count (`bitterJurorExtra`). No provider => exactly 0.
  const bitterTerm = (fin: EntityId, mannerW: number): number => {
    const raw = bitterByPersonality(ctx.juryGrudgeFor?.(juror, fin) ?? 0, prof?.archetype); // ORW-943: the grudge weighs by who the juror is (no profile => unchanged)
    if (raw === 0) return 0;
    const covered = mannerW * Math.max(0, -mannerLeanOf(mannerForVote(s, ctx, f, juror, fin))) + Math.max(0, -(ctx.juryMemoryFor?.(juror, fin) ?? 0));
    return bitterJurorExtra(raw, covered);
  };
  return prof
    ? (fin: EntityId): number[] => [
        profiledLean(edgeAsJuryRel(s, juror, fin, ctx), mannerForVote(s, ctx, f, juror, fin), prof),
        profiledWeights(prof).gameRespect * gameRespectTerm(resumeOf(s, ctx, fin), resumeOf(s, ctx, otherFinalist(f.finalists, fin))),
        (ctx.juryMemoryFor?.(juror, fin) ?? 0),
        bitterTerm(fin, profiledWeights(prof).manner),
      ]
    : (fin: EntityId): number[] => [
        juryLean(edgeAsJuryRel(s, juror, fin, ctx), mannerForVote(s, ctx, f, juror, fin)),
        // GAME RESPECT (ruling 2026-06-11): jurors weigh who actually PLAYED — the public resume
        // (comp wins) splits the two finalists; a goat with no game starts every juror down a
        // bounded notch. Grievance (manner) can still outvote it: bitter juries stay possible.
        JURY_WEIGHTS.gameRespect * gameRespectTerm(resumeOf(s, ctx, fin), resumeOf(s, ctx, otherFinalist(f.finalists, fin))),
        (ctx.juryMemoryFor?.(juror, fin) ?? 0), // B26: the juror's memory of the finalist (flag-gated provider)
        bitterTerm(fin, JURY_WEIGHTS.manner), // 0182 PR 3: the bitter juror, net of manner + memory
      ];
}

/**
 * ORW-1609 (0129) - THE JURY ROUNDTABLE. Before the vote the NPC jurors talk it out, like the show: each juror's margin (their lean for the first finalist minus the second, before any talk)
 * moves by `JURY_ROUNDTABLE.pull` of the mean margin of the jurors they actually talk to (the jury-house graph: symmetric affinity over `JURY_HOUSE.affinityEdge`), capped at `JURY_ROUNDTABLE.cap`.
 * One round, every juror read from the same pre-talk margins, so the order of the jury does not matter. The player is neither moved nor a voice in the room (their read is their own, ADR 0003);
 * a juror with no one they talk to is unmoved. No rng: the finale's draws are the same in number and order. Returns juror -> the signed shift of their margin toward the first finalist.
 */
export function roundtableNudges(jurors: readonly EntityId[], margin: (juror: EntityId) => number, talks: (a: EntityId, b: EntityId) => boolean): Map<EntityId, number> {
  const base = new Map(jurors.map((j) => [j, margin(j)] as const));
  const out = new Map<EntityId, number>();
  for (const j of jurors) {
    const peers = jurors.filter((k) => k !== j && talks(j, k));
    if (peers.length === 0) continue;
    const mean = peers.reduce((n, k) => n + base.get(k)!, 0) / peers.length;
    const shift = Math.max(-JURY_ROUNDTABLE.cap, Math.min(JURY_ROUNDTABLE.cap, JURY_ROUNDTABLE.pull * mean));
    if (shift !== 0) out.set(j, shift);
  }
  return out;
}

function precomputeVotes(s: LiveSeasonState, ctx: SeasonCtx, f: FinaleProgress, rng: RandomnessSource): Record<EntityId, EntityId> {
  const votes: Record<EntityId, EntityId> = { ...(f.votes ?? {}) };
  const leanOf = (juror: EntityId): ((fin: EntityId) => number[]) => jurorLeanParts(s, ctx, f, juror);
  // ORW-1609: the roundtable's shift per NPC juror, from everyone's pre-talk margin (the player-juror's recorded vote stays theirs; they are not a voice in the room).
  const npcJurors = f.jury.filter((j) => !votes[j] && j !== ctx.player);
  const nudge = ctx.juryRoundtable
    ? roundtableNudges(npcJurors, (j) => { const p = leanOf(j); return sumVals(p(f.finalists[0])) - sumVals(p(f.finalists[1])); },
        (a, b) => Math.max(ctx.rel.peek(a, b).affinity, ctx.rel.peek(b, a).affinity) > JURY_HOUSE.affinityEdge)
    : undefined;
  for (const juror of f.jury) {
    if (votes[juror]) continue; // the player's own vote (recorded interactively) is kept
    const prof = jurorProfileFor(ctx, juror);
    // ORW-639 (S-11): the lean as its named parts (the vote sums them left to right, exactly as before) so the hidden WHY can name each one.
    // ORW-1609: with the roundtable on, a fifth part: half the juror's margin shift toward the first finalist, half away from the second (absent when off, so the parts are as before).
    const shift = nudge?.get(juror);
    const leanNames = nudge ? ["bond-manner-reliability", "game-respect", "memory", "grudge", "roundtable"] : ["bond-manner-reliability", "game-respect", "memory", "grudge"];
    const wts = prof ? profiledWeights(prof) : JURY_WEIGHTS;
    const leanParts = nudge
      ? (fin: EntityId): number[] => [...leanOf(juror)(fin), (shift ?? 0) * (fin === f.finalists[0] ? 0.5 : -0.5)]
      : leanOf(juror);
    const leanFor = (fin: EntityId): number => sumVals(leanParts(fin));
    // Each juror questioned BOTH finalists (18-Q&A), so each has a recorded appeal here — scored
    // symmetrically by the same `appealEffect`; the player's own answers are exactly as weighted as the NPC's.
    const perfFor = (fin: EntityId): number => appealPerf(f, fin, juror, ctx, s);
    const draws: number[] = []; // ORW-639: the two finale-swing draws castJuryVote makes (one per finalist, in order), seen not changed
    const tap: RandomnessSource = { next: () => { const v = rng.next(); draws.push(v); return v; }, int: (m) => rng.int(m), pick: (i) => rng.pick(i), fork: (l) => rng.fork(l) };
    votes[juror] = prof ? castJuryVote(f.finalists, leanFor, perfFor, tap, wts) : castJuryVote(f.finalists, leanFor, perfFor, tap);
    if (juror !== ctx.player && draws.length === 2) {
      const optFor = (fin: EntityId, i: number, role: "chosen" | "runner-up"): WhyOption => {
        const vals = [...leanParts(fin), wts.finale * perfFor(fin), wts.finale * (draws[i]! - 0.5)];
        return whyOption(fin, role, [...leanNames, "finale-performance", "finale-swing"], vals, sumVals(vals)); // the total is the terms' own sum (to the bit); the vote itself used the same parts, grouped as lean + finale * (performance + swing)
      };
      const ix = f.finalists.indexOf(votes[juror]!);
      recordWhy(s, juror, { kind: "jury-vote", rule: prof ? "juror-profile" : "standard", options: [optFor(f.finalists[ix]!, ix, "chosen"), optFor(f.finalists[1 - ix]!, 1 - ix, "runner-up")] });
    }
  }
  return votes;
}

/**
 * The order the jury votes are read in. #1790 AC4: with traitorsFury ON the reveal is regrouped for drama (by the finalist voted for);
 * the script's own order is untouched and the tally/winner are order-independent. The ONE order for the beats, the chyron and the finale view.
 */
export function finaleRevealOrder(f: FinaleProgress, traitorsFury?: boolean): EntityId[] {
  return traitorsFury && f.votes
    ? [
        ...f.jury.filter((j) => f.votes![j] === f.finalists[0]!),
        ...f.jury.filter((j) => f.votes![j] === f.finalists[1]!),
      ]
    : f.script.revealOrder;
}

/**
 * Advance the live finale ONE step (0037). Statements → each juror questions both finalists → the
 * vote → a one-at-a-time reveal → the winner. Pauses (returns null with `s.pending` set) for the
 * player's own statement / answers / juror vote; everything else resolves deterministically.
 */
function advanceFinale(s: LiveSeasonState, ctx: SeasonCtx, rng: RandomnessSource): BeatEvent | null {
  const f = (s.finale ??= beginFinale(s));
  switch (f.stage) {
    case "statements": {
      if (f.statementIx >= f.script.statements.length) { f.stage = "questions"; return advanceFinale(s, ctx, rng); }
      const finalist = f.script.statements[f.statementIx]!;
      if (finalist === ctx.player) {
        s.pending = { kind: "finale-statement", by: ctx.player };
        return null;
      }
      f.statementIx += 1;
      return { beat: "finale", content: `${finalist} gives an opening statement`, participants: [finalist] };
    }
    case "questions": {
      if (f.questionIx >= f.script.questions.length) { f.stage = "vote"; return advanceFinale(s, ctx, rng); }
      const q = f.script.questions[f.questionIx]!;
      if (q.finalist === ctx.player) {
        s.pending = { kind: "finale-answer", by: ctx.player, juror: q.juror, appeals: [...FINALE_APPEALS] };
        return null;
      }
      if (q.juror === ctx.player) {
        // E37: the player-JUROR asks their own question (scoreless free text) — their seat at the
        // finale is a real beat, not a spectator slot the engine auto-fills.
        s.pending = { kind: "juror-question", by: ctx.player, finalist: q.finalist };
        return null;
      }
      // NPC finalist answers optimally for this juror (deterministic argmax), recorded for the tally.
      const appeal = bestAppeal(edgeAsJuryRel(s, q.juror, q.finalist, ctx), mannerFor(s, q.juror, q.finalist));
      recordAppeal(f, q.finalist, q.juror, appeal);
      f.questionIx += 1;
      return { beat: "finale", content: `${q.finalist} answers ${q.juror} (${appeal})`, participants: [q.finalist, q.juror] };
    }
    case "vote": {
      // If the player is a juror and hasn't voted yet, stop for their own vote first.
      if (f.jury.includes(ctx.player) && !(f.votes?.[ctx.player])) {
        s.pending = { kind: "juror-vote", by: ctx.player, finalists: f.finalists };
        return null;
      }
      f.votes = precomputeVotes(s, ctx, f, rng);
      f.stage = "reveal";
      return { beat: "finale", content: `the jury casts their votes`, participants: [...f.finalists] };
    }
    case "reveal": {
      const revealOrder = finaleRevealOrder(f, ctx.traitorsFury);
      if (f.revealIx < revealOrder.length) {
        const juror = revealOrder[f.revealIx]!;
        const voted = f.votes![juror]!;
        f.revealIx += 1;
        // ORW-1766: the crowning is recorded at the CLINCHING vote (a strict majority of the jury for one finalist), like a host calling it. The remaining ballots are a formality: they are shown at once as the closing tally (the view carries every reveal once the season is over), not played as more beats. The winner is the same one the full count gives (a strict majority cannot be overtaken), so no outcome and no seeded roll moves.
        const clinched = revealOrder.slice(0, f.revealIx).filter((j) => f.votes![j] === voted).length * 2 > f.jury.length;
        if (!clinched) return { beat: "finale-reveal", content: `${juror} votes for ${voted}`, participants: [juror, voted] };
        f.closingJurors = revealOrder.slice(f.revealIx - 1); // the clinching ballot and the formality ballots after it, in reveal order: announced with the crowning, never played as beats
        f.revealIx = revealOrder.length;
      }
      // The count is decided (clinched, or every vote read): tally (last-evicted-juror tie-break, reused) and crown the winner.
      const winner = tallyJury(f.jury, f.finalists, (j) => f.votes![j]!, s.evictionOrder);
      s.finalTwo = f.finalists; s.jury = f.jury; s.winner = winner; s.finished = true; s.beat = "complete";
      // 0133 — a pre-jury-evicted PLAYER takes part in the finale night with an interview (posture + words). It is
      // raised AFTER the jury has decided, so it can never move a vote or the winner, and it never blocks the
      // crowning (the season is already crowned when it is offered).
      if (!s.selfEvicted && !s.finaleInterview && isPreJuryEvictee(s, ctx.player)) {
        s.pending = { kind: "finale-interview", by: ctx.player, stances: [...EXIT_STANCES] };
      }
      const loser = f.finalists.find((x) => x !== winner)!;
      return { beat: "finale-result", content: `${winner} wins the season over ${loser}`, participants: [...f.finalists] };
    }
  }
}

/**
 * Advance one beat. Returns the meaningful event produced, or `null` if the loop is
 * blocked on a player decision (`state.pending` is set) or already complete.
 */
export function advance(s: LiveSeasonState, ctx: SeasonCtx, rng: RandomnessSource): BeatEvent | null {
  if (s.pending?.kind === "ceremony-step" && s.ceremony?.kind === "eviction" && s.eviction) { // ORW-791: a Continue on a BALLOT step reads the next ballot (or, past the last, decides the vote)
    s.pending = undefined;
    return advanceEviction(s, ctx, rng);
  }
  if (s.pending?.kind === "ceremony-step" && s.ceremony?.kind === "eviction") { // ORW-281 4d: the speeches step's Continue opens the vote (the secret-veto check already ran before the speeches)
    s.pending = undefined; s.ceremony.at = 1;
    return startEvictionVote(s, ctx, rng);
  }
  if (s.pending?.kind === "ceremony-step") return stepCeremony(s, ctx); // ORW-281 4a: a watch step is answered by advanceGame
  if (s.pending || s.finished || s.beat === "complete") return null;

  switch (s.beat) {
    case "hoh-competition":
      // ORW-116 (Ryne 2026-11-06): NO phase advance moves the clock. The clock starts at the premiere ENTRY (afternoon) and ticks through the entrances and the toast for real (see the adapter), so the premiere
      // exit is just the next beat, and the first night is the player's to spend (below).
      // ORW-116 (a): the first NIGHT is crossed (the player turned in, or the night ran out) before the first HOH: one diegetic day-break to the first morning, the competition set for that afternoon.
      // ORW-258 (Ryne: every event gets its own day): the HOH competition of week 2 onward is the afternoon of the day AFTER the eviction - one diegetic day-break, never the same night.
      if (ctx.nightGate && s.week > 1 && s.playedGame === true && s.nightDepth !== undefined && !s.preHohNightPassed && s.twist?.phase !== "running") {
        if (ctx.nightHold && nightHeld(s)) return null; // the night is the player's
        s.preHohNightPassed = true;
        crossToNextDay(s);
        return {
          beat: "day-break",
          content: "The eviction is behind the house, the night passes, and a new morning dawns. The Head of Household competition is set for this afternoon.",
          participants: [],
        };
      }
      if (ctx.nightGate && s.week === 1 && s.nightDepth !== undefined && !s.firstNightPassed && (s.dayNumber ?? 1) < 2 && s.twist?.phase !== "running") {
        if (ctx.nightHold && nightHeld(s)) return null; // ORW-116 (b): the first night is the player's to spend
        s.firstNightPassed = true;
        crossToNextDay(s);
        return {
          beat: "day-break",
          content: "The first night in the house is over, and the first morning dawns. The Head of Household competition is set for this afternoon.",
          participants: [],
        };
      }
      // STAGED (0006 staged-rounds evolution): the comp plays out in visible elimination rounds. The
      // sub-loop pauses for the player's PER-ROUND approach (`comp-round`) when they are still in —
      // committed before each round resolves, locked after (anti-sycophancy). No up-front binding popup.
      return resolveHohBeat(s, ctx, rng);
    case "final-eviction": {
      // Final 3 (0045): the final HOH evicts one of the other two; the survivor + HOH are the Final 2.
      const rivals = s.active.filter((h) => h !== s.hoh) as EntityId[];
      if (s.hoh === ctx.player) {
        if (stagesCeremonies(s, ctx) && CEREMONY_STEPS["final-eviction"]) { // ORW-291 (C): the player's choice is the ceremony's binding first step
          s.ceremony = { kind: "final-eviction", hold: "eviction", steps: [...CEREMONY_STEPS["final-eviction"].withChoice], at: 0 };
          return openCeremonyStep(s, ctx);
        }
        s.pending = { kind: "final-eviction", by: ctx.player, options: [rivals[0]!, rivals[1]!] };
        return null;
      }
      // NPC final HOH evicts the higher-threat rival (relationship-driven, decision 0002).
      // ORW-87: ...plus what the HOH remembers of each (grudge up, favor down) when the memory layer is live for a played game.
      const evictVals = (r: EntityId): number[] => [ctx.rel.edge(s.hoh!, r).threat, ctx.endgameMemoryFor?.(r, s.hoh!) ?? 0, ctx.agendaPullFor?.(r, s.hoh!).value ?? 0]; // ORW-305: named terms (threat, memory); the score is their sum
      const evictScore = (r: EntityId): number => sumVals(evictVals(r));
      // ORW-318 (ORW-253 slice 6): an NPC Final HOH reasons from character - who they can beat in front of the jury, the threat, the bond.
      let mindWhy: Omit<DecisionWhy, "by" | "week"> | undefined;
      const minded = ctx.finalHohMind?.(s.hoh!, rivals, jurorsOf(s), (w) => { mindWhy = w; });
      let evictee = minded ?? [...rivals].sort((a, b) => evictScore(b) - evictScore(a))[0]!;
      // ORW-586 slice 4: a final-two promise the HOH keeps (the keep-or-break call is theirs, `decideKeep`) spares the one they promised, whoever the read would have sent out.
      const owed = ctx.promiseFinalTwoFor?.(s.hoh!, rivals);
      const promiseKept = owed !== undefined && evictee === owed && rivals.length === 2;
      if (promiseKept) evictee = rivals.find((r) => r !== owed)!;
      if (promiseKept) reasonSinkFor(s, ctx, s.hoh!)({ kind: "final-hoh-eviction", rule: "keeps-final-two-promise", options: [whyOption(evictee, "chosen", ["threat", "memory", "agenda"], evictVals(evictee), evictScore(evictee)), whyOption(owed!, "runner-up", ["threat", "memory", "agenda"], evictVals(owed!), evictScore(owed!))] });
      else if (minded !== undefined && mindWhy) reasonSinkFor(s, ctx, s.hoh!)(mindWhy);
      else {
        const nm = ["threat", "memory", "agenda"] as const;
        const ru = rivals.find((r) => r !== evictee);
        reasonSinkFor(s, ctx, s.hoh!)({ kind: "final-hoh-eviction", rule: "evict-the-higher-threat-rival", options: ru !== undefined ? [whyOption(evictee, "chosen", nm, evictVals(evictee), evictScore(evictee)), whyOption(ru, "runner-up", nm, evictVals(ru), evictScore(ru))] : [whyOption(evictee, "chosen", nm, evictVals(evictee), evictScore(evictee))] });
      }
      if (stagesCeremonies(s, ctx) && CEREMONY_STEPS["final-eviction"]) { // ORW-291 (C): a played game stages the Final HOH's eviction (decision -> result); the evictee is decided HERE, once, by the same read
        s.ceremony = { kind: "final-eviction", hold: "eviction", steps: [...CEREMONY_STEPS["final-eviction"].npc], at: 0, finalEvictee: evictee };
        s.pending = { kind: "ceremony-step", by: s.hoh ?? ctx.player, binding: false };
        return null;
      }
      const ev: BeatEvent = { beat: "final-eviction", content: `${s.hoh} evicts ${evictee}, setting the Final 2`, participants: [s.hoh!, evictee] };
      applyEviction(s, evictee, ctx, [s.hoh!]);
      return ev;
    }
    case "nominations": {
      // #1320 NIGHT-GATE: the HOH crown and the nominations must not resolve in the same in-fiction
      // moment. When the clock pacing is live, the FIRST advance into this beat crosses the night to the
      // next morning as its own diegetic `day-break` beat (one-shot per reign), and nominations resolve on
      // the following advance — Day 1 HOH → Day 2 noms (day order WEEKLY_CADENCE.dayOf; slots DAY_SCHEDULE), never a fast-forward. GATED, so a
      // clock-off / calibration game skips this entirely ⇒ byte-identical. (ADR 0006: a diegetic day
      // boundary, not a curfew — it never interrupts an engaged scene, it just seats the ceremony a day on.)
      // TWIST GUARD (all four cadence gates): a RUNNING double eviction is a single COMPRESSED night by
      // design (`rollWeek` re-arms these flags before flipping the twist to "running"), so the re-armed
      // gates must NOT fire during it — that would stretch the same-night second cycle across days. Skip
      // every day-break while `s.twist?.phase === "running"`; the ordinary (non-twist) week is untouched.
      if (ctx.nightGate && !s.preNomsNightPassed && s.twist?.phase !== "running") {
        if (ctx.nightHold && nightHeld(s)) return null; // ORW-116 (b): never auto-run the night
        s.preNomsNightPassed = true;
        crossToNextDay(s);
        return {
          beat: "day-break",
          content: "The house turns in for the night, and a new day dawns over the Head of Household's first morning in power.",
          participants: [],
        };
      }
      if (s.hoh === ctx.player) {
        if (stagesCeremonies(s, ctx) && CEREMONY_STEPS.nominations) { // ORW-281 4a: a played game stages the ceremony (speech -> choose -> named)
          s.ceremony = { kind: "nominations", hold: "nominations", steps: [...CEREMONY_STEPS.nominations.withChoice], at: 0 };
          return openCeremonyStep(s, ctx);
        }
        s.pending = { kind: "nominations", by: ctx.player, options: s.active.filter((h) => h !== ctx.player), pick: 2 };
        return null;
      }
      // The strategic nomination read (0044): threat-primary, bent by the rattled-HOH paranoia
      // term (0041), the bloc shield (0043), the week's political temperature, and the HOH's own
      // disposition-gated tactic (pawn / backdoor / direct). Legality still binds downstream.
      const plan = nominationPlan(s.hoh!, s.active, ctx.rel, {
        blocs: currentBlocs(s, ctx),
        mood: ctx.emotionalOf?.(s.hoh!) ?? 0.5, paranoiaMult: ctx.paranoiaMult,
        disposition: ctx.dispositionOf?.(s.hoh!) ?? "neutral",
        style: ctx.nominationStyleOf?.(s.hoh!),
        ...(ctx.campaignPushFor ? { campaignPush: (t: EntityId) => ctx.campaignPushFor!(t, s.hoh!) } : {}),
        ...(ctx.memoryTiltFor ? { memoryPush: (t: EntityId) => ctx.memoryTiltFor!(t, s.hoh!) } : {}),
        ...(ctx.moodTiltFor ? { moodPush: (t: EntityId) => ctx.moodTiltFor!(t, s.hoh!) } : {}),
        ...(ctx.drivePushFor ? { drivePush: (t: EntityId) => ctx.drivePushFor!(t, s.hoh!) } : {}),
        ...(ctx.beliefTiltFor ? { beliefPush: (t: EntityId) => ctx.beliefTiltFor!(t, s.hoh!) } : {}),
        ...(ctx.perceivedBondFor ? { bondOf: (from: EntityId, to: EntityId) => ctx.perceivedBondFor!(s.hoh!, from, to) } : {}),
        ...(ctx.perceivedThreatFor ? { threatOf: (from: EntityId, to: EntityId) => ctx.perceivedThreatFor!(s.hoh!, from, to) } : {}), // ORW-574: the week's political temperature as the HOH reads the house
        ...(ctx.dealNomPushFor || ctx.tieNomPushFor ? { dealPush: (t: EntityId) => (ctx.dealNomPushFor?.(t, s.hoh!) ?? 0) + (ctx.tieNomPushFor?.(t, s.hoh!) ?? 0) } : {}),
        ...(ctx.pitchTiltFor ? { pitchPush: (t: EntityId) => ctx.pitchTiltFor!(t, s.hoh!) } : {}),
        ...(ctx.agendaPullFor ? { agendaPush: (t: EntityId) => ctx.agendaPullFor!(t, s.hoh!).value } : {}), // ORW-314: the HOH's goals move the block at full strength
        ...(ctx.feelingKeepFor ? { feelingPush: (t: EntityId) => -ctx.feelingKeepFor!(t, s.hoh!) } : {}), // ORW-568 / 0181: someone the HOH truly likes is harder to put up
        ...(ctx.endgameFor ? { endgamePush: (t: EntityId) => ctx.endgameFor!(t, s.hoh!) } : {}), // 0193: at four left, who the HOH can't beat goes up
        ...(ctx.couplePushFor ? { couplePush: (t: EntityId) => ctx.couplePushFor!(t, s.hoh!) } : {}), // 0207 A2: a pair the HOH reads as a couple is a target
        ...(ctx.standingPushFor ? { standingPush: (t: EntityId) => ctx.standingPushFor!(t, s.hoh!) } : {}), // ORW-694 B1-9: the house's leader is a bigger target
        ...(ctx.assuranceProtects ? { protectedByAssurance: (t: EntityId) => ctx.assuranceProtects!(t, s.hoh!) } : {}),
        why: reasonSinkFor(s, ctx, s.hoh!), // ORW-305: record WHY (a record only); ORW-314: and the stated reason
      });
      const nominees = plan.nominees;
      if (stagesCeremonies(s, ctx) && CEREMONY_STEPS.nominations) { // ORW-281 4a: outcome decided ONCE here (same read, no rng); played out as speech -> named
        s.ceremony = { kind: "nominations", hold: "nominations", steps: [...CEREMONY_STEPS.nominations.npc], at: 0, outcome: { nominees: [nominees[0], nominees[1]], target: plan.target } };
        return openCeremonyStep(s, ctx);
      }
      if (ctx.assuranceNominated) for (const n of nominees) ctx.assuranceNominated(s.hoh!, n);
      ctx.assuranceKeptAtNominations?.(s.hoh!, nominees); // B4 slice 8: whoever the HOH had assured and did NOT nominate was spared => kept
      s.nominationTarget = plan.target; // #1948: the replacement branches on WHO the target is
      s.nominees = nominees; s.beat = "veto-competition";
      return { beat: "nominations", content: `${s.hoh} nominates ${nominees[0]} and ${nominees[1]}`, participants: [s.hoh!, ...nominees] };
    }
    case "veto-competition": {
      // Phase 3a NIGHT-GATE: the veto comp is its own day (Day 3, after nominations on Day 2). The first
      // advance into it crosses the night as a one-shot diegetic day-break, before the chip draw. GATED on
      // the clock ⇒ a clock-off calibration game skips it ⇒ byte-identical.
      if (ctx.nightGate && (!s.preVetoNightPassed || drawMissedMorning(s)) && vetoDrawStage(s) && s.twist?.phase !== "running") {
        if (ctx.nightHold && nightHeld(s)) return null; // ORW-116 (b): never auto-run the night
        s.preVetoNightPassed = true;
        crossToNextDay(s);
        return {
          beat: "day-break",
          content: "The house turns in, and morning breaks on the day of the Power of Veto competition.",
          participants: [],
        };
      }
      // E35 stage A: the chip draw is a witnessed ceremony of its own — it precedes any winner.
      if (vetoDrawStage(s)) {
        if (stagesCeremonies(s, ctx) && CEREMONY_STEPS["veto-draw"]) { // ORW-281 4b: a played game stages the draw (chips -> [choice] -> field); the outcome is rolled ONCE here, same rolls, same order
          const { def, draw } = rollVetoDraw(s, ctx, rng);
          const hc = draw.houseguestsChoice;
          const playerHolds = !!hc && hc.picked === undefined;
          s.ceremony = {
            kind: "veto-draw", hold: "veto-draw", at: 0,
            steps: [...(playerHolds ? CEREMONY_STEPS["veto-draw"].withChoice : CEREMONY_STEPS["veto-draw"].npc)],
            draw: { compId: def.id, compName: def.name, field: [...draw.participants], ...(hc ? { hc: { holder: hc.holder, candidates: [...hc.candidates], ...(hc.picked !== undefined ? { picked: hc.picked } : {}) } } : {}) },
          };
          return openCeremonyStep(s, ctx);
        }
        return resolveVetoDraw(s, ctx, rng);
      }
      // STAGED (0006 staged-rounds evolution): the veto comp plays out in elimination rounds exactly
      // like the HOH comp — the sub-loop pauses for the player's PER-ROUND approach when they are in
      // the drawn field. The draw (above) always precedes the rounds.
      return resolveVetoComp(s, ctx, rng);
    }
    case "veto-ceremony": {
      // #1782 (open): the DECIDE→COMMIT→VOICE micro-call would hook here. Its do-nothing flag scaffold
      // was removed; that work brings its own flag when it is built.
      // Phase 3a NIGHT-GATE: the veto ceremony is its own day (Day 4). One-shot day-break before it resolves.
      if (ctx.nightGate && !s.preVetoCeremonyNightPassed && s.twist?.phase !== "running") {
        if (ctx.nightHold && nightHeld(s)) return null; // ORW-116 (b): never auto-run the night
        s.preVetoCeremonyNightPassed = true;
        crossToNextDay(s);
        return {
          beat: "day-break",
          content: "The house sleeps, and a new day arrives — the morning of the Veto Ceremony.",
          participants: [],
        };
      }
      const nominees = s.nominees!;
      if (stagesCeremonies(s, ctx) && CEREMONY_STEPS["veto-ceremony"]) { // ORW-281 4c: a played game stages the veto ceremony (convene -> [decide] -> [replacement] -> result)
        s.ceremony = planVetoCeremony(s, ctx);
        return openCeremonyStep(s, ctx);
      }
      if (s.vetoHolder === ctx.player) {
        // The holder may save either nominee (incl. self if nominated) — the whole pair is saveable…
        // …UNLESS no legal replacement exists (the Final-4 rule, E36): then "use" is not a real
        // option and the legal set says so up front, instead of accepting a save and silently
        // inverting it into "does not use the veto".
        const saveable = selectableReplacements(weekState(s, ctx)).length > 0 ? [...nominees] : [];
        s.pending = { kind: "veto-decision", by: ctx.player, nominees, saveable };
        return null;
      }
      // NPC veto holder: save self if nominated, else the most save-worthy nominee — trust shaded
      // by demonstrated loyalty (E54), so a proven protector outranks an equally-liked stranger.
      const saved = npcVetoSave(s, ctx);
      if (!saved) {
        s.vetoUsed = false; s.finalNominees = [nominees[0], nominees[1]]; s.beat = "eviction";
        return { beat: "veto-ceremony", content: `${s.vetoHolder} does not use the veto`, participants: [s.vetoHolder!] };
      }
      s.vetoUsed = true; s.saved = saved;
      return resolveReplacement(s, ctx); // either pends on the player-HOH or NPC-picks, then → eviction
    }
    case "eviction": {
      // Phase 3a NIGHT-GATE: eviction is its own day (Day 5). One-shot day-break before the reveal begins —
      // guarded on `!s.eviction` so a mid-reveal re-entry never re-fires it. GATED on the clock (byte-identical off).
      if (ctx.nightGate && !s.preEvictionNightPassed && !s.eviction && s.twist?.phase !== "running") {
        if (ctx.nightHold && nightHeld(s)) return null; // ORW-116 (b): never auto-run the night
        s.preEvictionNightPassed = true;
        crossToNextDay(s);
        return {
          beat: "day-break",
          content: "Night falls one last time this week, and eviction day dawns over the house.",
          participants: [],
        };
      }
      if (s.vetoHolder) ctx.promiseVetoSettled?.(s.vetoHolder, s.vetoUsed ? s.saved : undefined); // ORW-586 slice 4: the veto is decided; settle the termed veto promises (idempotent: a closed entry is never judged again)
      if (s.eviction) return advanceEviction(s, ctx, rng); // a reveal is already staging — step it
      // 0025 secret veto: a final nominee secretly holds the unplayed safety — they may pull off the
      // block before the vote (player: their choice; NPC: a rational self-save). One eviction still lands.
      const sp = maybePlaySecretVeto(s, ctx, rng);
      if (sp.handled) return sp.event; // a reveal event (played) OR null with the player's choice pending
      if (stagesCeremonies(s, ctx) && CEREMONY_STEPS.eviction && !s.ceremony) { // ORW-291 (A): a played eviction (twist weeks and each double-eviction cycle included - the twist fires in rollWeek, after the result) opens with the speeches (no rng; nothing is named that is not already public)
        s.ceremony = { kind: "eviction", hold: "eviction", steps: [...CEREMONY_STEPS.eviction.withChoice], at: 0 };
        syncBallotSteps(s.ceremony, evictionVoters({ ...weekState(s, ctx), nominees: s.finalNominees! }).length, evictionVoters({ ...weekState(s, ctx), nominees: s.finalNominees! }).includes(ctx.player)); // ORW-291 (B): the step count is known up front (the number of voters)
        s.pending = { kind: "ceremony-step", by: s.hoh ?? ctx.player, binding: false };
        return null;
      }
      return startEvictionVote(s, ctx, rng);
    }
    case "twist-reveal": {
      // The sealed twist FIRES (0025): a dramatic, witnessed production reveal — only now is it
      // known to anyone. The compressed second cycle opens at a fresh HOH competition.
      s.beat = "hoh-competition";
      return {
        beat: "twist-reveal",
        content: "But the night is not over — this is a DOUBLE EVICTION. A new Head of Household " +
          "will be crowned and a second houseguest will walk out that door tonight.",
        participants: [...s.active],
      };
    }
    case "battle-back":
      // 0025 reactive: the sealed battle-back FIRES — recently-evicted jurors compete and one
      // re-enters the game. Only now is it known. The returning week's HOH comp opens next.
      return resolveBattleBack(s, ctx, rng);
    case "finale":
      return advanceFinale(s, ctx, rng);
    default:
      return null;
  }
}

// --- 0025 reactive twist mechanics (secret veto off the block, battle-back juror return) ---------

/** The houseguests the HOH may name as the secret-veto replacement: active, non-HOH, non-nominee. */
function secretVetoReplacementOptions(s: LiveSeasonState, holder: EntityId): EntityId[] {
  const fn = s.finalNominees!;
  return s.active.filter((h) => h !== s.hoh && h !== holder && !fn.includes(h));
}

/**
 * If a final nominee secretly holds an unplayed safety, resolve it at the eviction gate. The player's
 * is THEIRS to play (a pending choice); an NPC's is engine-resolved (a rational underdog on the block
 * saves themselves). Playing it removes the holder and the HOH names a replacement — still exactly one
 * eviction that week (format-preserving). `handled:false` ⇒ no power in play, proceed normally.
 */
function maybePlaySecretVeto(
  s: LiveSeasonState, ctx: SeasonCtx, rng: RandomnessSource,
): { handled: boolean; event: BeatEvent | null } {
  const sp = s.secretVeto;
  if (!sp || sp.used) return { handled: false, event: null };
  const fn = s.finalNominees!;
  if (!fn.includes(sp.holder)) return { handled: false, event: null }; // holder not on the block this week
  if (sp.declinedWeek === s.week) return { handled: false, event: null }; // player already chose to hold it
  const options = secretVetoReplacementOptions(s, sp.holder);
  if (options.length === 0) return { handled: false, event: null }; // no legal replacement ⇒ cannot force one
  if (sp.holder === ctx.player) {
    if (!s.pending) s.pending = { kind: "secret-veto", by: ctx.player, nominee: sp.holder };
    return { handled: true, event: null }; // the player's choice — pause here
  }
  return { handled: true, event: playSecretVeto(s, ctx, sp.holder, options) };
}

/** Play the secret veto: the holder comes off the block, the HOH names a replacement, the reveal fires. */
function playSecretVeto(s: LiveSeasonState, ctx: SeasonCtx, holder: EntityId, options: EntityId[]): BeatEvent {
  const sp = s.secretVeto!;
  sp.used = true;
  const fn = s.finalNominees!;
  const staying = fn[0] === holder ? fn[1] : fn[0];
  const hoh = s.hoh!;
  const replacement = s.playedGame === true ? playedSecretVetoReplacement(s, ctx, holder, staying, options) : legacySecretVetoReplacement(s, ctx, hoh, options);
  s.finalNominees = [staying, replacement];
  (s.firedTwists ??= []).push({ kind: "secret-veto", beat: s.week });
  return {
    beat: "twist-reveal",
    content: `SECRET VETO: ${holder} reveals a secret one-time safety and removes themselves from the block; ` +
      `${hoh} must name ${replacement} as the replacement nominee`,
    participants: [holder, hoh, replacement, staying],
  };
}

/**
 * ORW-581 (Fable T1-14): in a played game the HOH names the secret-veto replacement with the SAME read as any veto replacement (threat, blocs, agenda shields,
 * deals and campaigns, memory, beliefs, mood, and the pawn-or-target branch on their stored target), not a thinner threat + paranoia + memory sum. The holder
 * is the nominee who came down; `staying` is the one left on the block. A player candidate is read by the same terms as anyone (the read has no player case).
 */
function playedSecretVetoReplacement(s: LiveSeasonState, ctx: SeasonCtx, holder: EntityId, staying: EntityId, options: EntityId[]): EntityId {
  const hoh = s.hoh!;
  // The breakdown is filed as the secret-veto kind; the HOH's stated reason is a replacement's, as for any replacement they name.
  return npcReplacementPick(s, ctx, holder, options, staying, (w) => { recordWhy(s, hoh, { ...w, kind: "secret-veto-replacement" }); noteStatedReason(s, ctx, hoh, w); }, true);
}

/** The pre-ORW-581 secret-veto read (threat, paranoia, memory), kept for headless sims so their seeded seasons stay byte-identical. */
function legacySecretVetoReplacement(s: LiveSeasonState, ctx: SeasonCtx, hoh: EntityId, options: EntityId[]): EntityId {
  const mood = ctx.emotionalOf?.(hoh) ?? 0.5;
  // ORW-87: + the HOH's memory of the option. ORW-305: the named terms (threat, paranoia, memory); the score is their sum.
  const replaceVals = (t: EntityId): number[] => [...nominationBaseVals(hoh, t, ctx.rel, mood, ctx.paranoiaMult), ctx.endgameMemoryFor?.(t, hoh) ?? 0];
  const replaceScore = (t: EntityId): number => sumVals(replaceVals(t));
  const replacement = [...options].sort((a, b) => replaceScore(b) - replaceScore(a))[0]!;
  const ru = runnerUp(options, replacement, replaceScore);
  const nm = ["threat", "paranoia", "memory"] as const;
  recordWhy(s, hoh, { kind: "secret-veto-replacement", options: ru !== undefined ? [whyOption(replacement, "chosen", nm, replaceVals(replacement), replaceScore(replacement)), whyOption(ru, "runner-up", nm, replaceVals(ru), replaceScore(ru))] : [whyOption(replacement, "chosen", nm, replaceVals(replacement), replaceScore(replacement))] });
  return replacement;
}

/**
 * Resolve the battle-back: the most-recently-evicted jurors compete and the winner RE-ENTERS the game.
 * The returnee is pulled out of the eviction record (their first eviction is voided — no grudge stands)
 * and back into the active house; when they are re-evicted later they rejoin the jury, so the finale
 * still closes at a jury of nine and a Final 2. The player, if a juror in the window, competes.
 */
/**
 * ORW-1088 (Ryne 2026-11-27: "It shouldn't mix jurors and non jurors in the same battle back. If it's pre jury, the earliest evictees would essentially fight for a spot
 * back onto jury. If it's during jury, it wouldn't matter, the jury should always be the last 9th evicted."): the battle-back field. Once any juror is seated it is the
 * most recent jurors only (up to four); before the jury it is the most recent pre-jury evictees only. Never a mix, so a returnee can never let a tenth person onto the
 * jury: a pre-jury return shortens the record and the next eviction's seat test (`removeEvictee`) moves the jury start by one; a juror's return frees their own seat,
 * which they take again when evicted again. Pure.
 */
export function battleBackField(s: { evictionOrder: EntityId[]; active: EntityId[]; jurorIds?: EntityId[] }): EntityId[] {
  const jurors = jurorsOf(s);
  const pool = jurors.length > 0 ? jurors : s.evictionOrder;
  return pool.slice(-Math.min(4, pool.length));
}

function resolveBattleBack(s: LiveSeasonState, ctx: SeasonCtx, rng: RandomnessSource): BeatEvent {
  const field = battleBackField(s); // the recent jurors (or, before the jury, the recent pre-jury evictees) — includes the player if they were one
  const def = drawFor(s, "hoh", rng, ctx);
  const winner = resolveComp(field, def, ctx, rng, "compete").winner;
  // The returnee leaves the eviction record. The jury is a stable fact (`jurorIds`, ORW-1087), so removing a returnee takes only the returnee's own seat; later evictees
  // keep theirs. A juror returnee still lowers the non-player juror count; remember how many (`juryReturns`): the jury-house arrivals counter is persisted + monotonic
  // (the integrity checkpoint reads a lowered counter as degradation), so its target must keep counting jurors that already arrived rather than the counter being lowered.
  s.jurorIds ??= s.evictionOrder.slice(preJuryEvictionCount(s));
  const nonPlayerJurors = (): number => jurorsOf(s).filter((h) => h !== ctx.player).length;
  const jurorsBefore = nonPlayerJurors();
  s.evictionOrder = s.evictionOrder.filter((h) => h !== winner);
  s.jurorIds = s.jurorIds.filter((h) => h !== winner); // the voided eviction takes the returnee's own seat only; nobody else moves
  const dropped = jurorsBefore - nonPlayerJurors();
  if (dropped > 0) s.juryReturns = (s.juryReturns ?? 0) + dropped;
  s.active.push(winner);
  if (s.exitInterviews) s.exitInterviews = s.exitInterviews.filter((x) => x.evictee !== winner); // ORW-1116: the exit the returnee gave is undone with the eviction; a second exit leaves one interview, the latest
  if (s.evictedTaken) s.evictedTaken = s.evictedTaken.filter((h) => h !== winner); // ORW-1103: the returnee's first eviction is voided, so what the house took from it is too; a second eviction takes them with it again (deals, favors, assurances)
  // A returning PLAYER is a player again: a pre-jury evictee who chose to watch/skip (0133) must not stay a spectator, or the loop would keep
  // fast-forwarding their own weeks as if they were still watching from outside (found by the reactive-twists player-path guard).
  if (winner === ctx.player) s.spectator = undefined;
  if (s.mannerByEvictee) delete s.mannerByEvictee[winner]; // the voided eviction leaves no jury grudge
  (s.firedTwists ??= []).push({ kind: "battle-back", beat: s.week });
  s.beat = "hoh-competition";
  return {
    beat: "twist-reveal",
    content: `BATTLE-BACK: the evicted jurors compete for a second chance — ${winner} wins and re-enters the game.`,
    participants: [...field],
  };
}

/** The NPC veto holder's save read (shared by the one-beat resolution and the staged ceremony's up-front plan; no rng). */
function npcVetoSave(s: LiveSeasonState, ctx: SeasonCtx): EntityId | undefined {
  const nominees = s.nominees!;
  const holder = s.vetoHolder!;
  if (nominees.includes(holder)) {
    // Rule-based (no score): a holder on the block saves themselves. Recorded as the rule that fired.
    const other = nominees.find((n) => n !== holder);
    recordWhy(s, holder, { kind: "veto", rule: "holder-on-block-saves-self", options: [
      { option: holder, role: "chosen", total: 1, terms: [["holder-on-block", 1]] },
      ...(other !== undefined ? [{ option: other, role: "runner-up" as const, total: 0, terms: [] }] : []),
    ] });
    return holder;
  }
  // #1937: a protect campaign on a nominee pushes the holder toward saving them, an evict one away.
  const hasBias = !!(ctx.campaignPushFor || ctx.vetoMemoryFor || ctx.moodVetoFor || ctx.drivePushFor || ctx.agendaPullFor || ctx.promiseVetoFor);
  const biasParts = new Map<EntityId, number[]>();
  const bias = hasBias
    ? (n: EntityId): number => {
      // ORW-305: the four named bias terms, in the order they were always added; the bias is their sum.
      const parts = [ctx.campaignPushFor ? -ctx.campaignPushFor(n, holder) : 0, ctx.vetoMemoryFor?.(n, holder) ?? 0, ctx.moodVetoFor?.(n, holder) ?? 0, -(ctx.drivePushFor?.(n, holder) ?? 0), -(ctx.agendaPullFor?.(n, holder, "veto").value ?? 0), ...(ctx.promiseVetoFor ? [ctx.promiseVetoFor(n, holder)] : [])]; // ORW-586: a kept veto promise is the 6th part, present only when the hook is; ORW-314: the holder's goals - a get-them-out / revenge pull cuts the save, a protect / pull-them-in / mark-before-its-stage pull raises it, FULL strength
      biasParts.set(n, parts);
      return softStackSigned(sumVals(parts)); // ORW-638 (S-8): the summed bias is bounded (identity inside +-0.8, never beyond +-1.2) so stacked parts cannot run far past the 0.6 bar; monotone
    }
    : undefined;
  const rows: Array<{ c: EntityId; trust: number; reliability: number; bias: number }> = [];
  let bar = 0;
  const saved = ctx.rel.chooseVetoSave(holder, nominees, bias, (c, t, threshold) => { rows.push({ c, ...t }); bar = threshold; });
  const names = ["trust", "reliability", "bias"] as const;
  const opt = (r: (typeof rows)[number], role: "chosen" | "runner-up") => {
    const p = biasParts.get(r.c);
    return whyOption(r.c, role, names, [r.trust, r.reliability, r.bias], total(r), p ? { campaign: p[0]! + 0, memory: p[1]! + 0, mood: p[2]! + 0, drive: p[3]! + 0, agenda: p[4]! + 0, ...(p.length > 5 ? { promise: p[5]! + 0 } : {}) } : undefined);
  };
  const total = (r: (typeof rows)[number]): number => sumVals([r.trust, r.reliability, r.bias]);
  if (saved) {
    const chosen = rows.find((r) => r.c === saved)!;
    const ru = runnerUp(rows, chosen, total);
    reasonSinkFor(s, ctx, holder)({ kind: "veto", options: ru ? [opt(chosen, "chosen"), opt(ru, "runner-up")] : [opt(chosen, "chosen")] });
  } else if (rows.length > 0) {
    // Nobody cleared the bar: the veto stays in the holder's pocket. The "hold" option IS the bar; the best candidate fell under it.
    const ru = rows.reduce((best, r) => (total(r) > total(best) ? r : best), rows[0]!);
    recordWhy(s, holder, { kind: "veto", rule: "no-candidate-clears-the-bar", options: [
      { option: "hold", role: "chosen", total: bar, terms: [["bar", bar]] }, opt(ru, "runner-up"),
    ] });
    noteVetoHoldReason(s, ctx, holder); // ORW-578 part 2b: not using the veto is a public act too, with a reason said aloud
  }
  return saved;
}

/** The NPC HOH's replacement read (shared by the one-beat resolution, the staged ceremony and, in a played game, the secret-veto replacement; no rng).
 *  `remaining` is the nominee left on the block (the veto's other nominee unless given); `why` is where the reason is recorded. */
function npcReplacementPick(s: LiveSeasonState, ctx: SeasonCtx, saved: EntityId, options: EntityId[], remaining: EntityId = otherNominee(s, saved), why: WhySink = reasonSinkFor(s, ctx, s.hoh!), secretVeto = false): EntityId {
  return replacementPick(s.hoh!, remaining, options, s.active, ctx.rel, {
    blocs: currentBlocs(s, ctx),
    mood: ctx.emotionalOf?.(s.hoh!) ?? 0.5, paranoiaMult: ctx.paranoiaMult,
    style: ctx.nominationStyleOf?.(s.hoh!),
    target: s.nominationTarget,
    ...(ctx.campaignPushFor ? { campaignPush: (t: EntityId) => ctx.campaignPushFor!(t, s.hoh!) } : {}),
    // ORW-1631: the secret-veto replacement reads the ledger through the ORWELL_ENDGAME_MEMORY provider (the same tilt, bounded [-1, 1]; switch off => no memory term there); every other replacement keeps the generic memory read.
    ...((secretVeto ? ctx.endgameMemoryFor : ctx.memoryTiltFor) ? { memoryPush: (t: EntityId) => (secretVeto ? ctx.endgameMemoryFor! : ctx.memoryTiltFor!)(t, s.hoh!) } : {}),
    ...(ctx.moodTiltFor ? { moodPush: (t: EntityId) => ctx.moodTiltFor!(t, s.hoh!) } : {}),
    ...(ctx.drivePushFor ? { drivePush: (t: EntityId) => ctx.drivePushFor!(t, s.hoh!) } : {}),
    ...(ctx.beliefTiltFor ? { beliefPush: (t: EntityId) => ctx.beliefTiltFor!(t, s.hoh!) } : {}),
    ...(ctx.perceivedBondFor ? { bondOf: (from: EntityId, to: EntityId) => ctx.perceivedBondFor!(s.hoh!, from, to) } : {}),
    ...(ctx.agendaPullFor ? { agendaPush: (t: EntityId) => ctx.agendaPullFor!(t, s.hoh!).value } : {}), // ORW-314
    ...(ctx.feelingKeepFor ? { feelingPush: (t: EntityId) => -ctx.feelingKeepFor!(t, s.hoh!) } : {}), // ORW-568 / 0181
    ...(ctx.endgameFor ? { endgamePush: (t: EntityId) => ctx.endgameFor!(t, s.hoh!) } : {}), // 0193
    ...(ctx.couplePushFor ? { couplePush: (t: EntityId) => ctx.couplePushFor!(t, s.hoh!) } : {}), // 0207 A2
    ...(ctx.standingPushFor ? { standingPush: (t: EntityId) => ctx.standingPushFor!(t, s.hoh!) } : {}), // ORW-694 B1-9: the house's leader is a bigger target
    ...(ctx.replacementFullTerms ? nominationOnlyTerms(s, ctx) : {}), // ORW-639: the four terms nominations read that the replacement used to drop
    why, // ORW-305: record WHY (a record only); ORW-314: and the stated reason
  });
}

/** ORW-639: the four nomination terms the replacement pick used to drop - the deal push, the pre-show tie, lobbying and the kept-assurance shield - built by the one expression the nominations use (no rng). */
function nominationOnlyTerms(s: LiveSeasonState, ctx: SeasonCtx): Pick<NominationRead, "dealPush" | "pitchPush" | "protectedByAssurance"> {
  return {
    ...(ctx.dealNomPushFor || ctx.tieNomPushFor ? { dealPush: (t: EntityId) => (ctx.dealNomPushFor?.(t, s.hoh!) ?? 0) + (ctx.tieNomPushFor?.(t, s.hoh!) ?? 0) } : {}),
    ...(ctx.pitchTiltFor ? { pitchPush: (t: EntityId) => ctx.pitchTiltFor!(t, s.hoh!) } : {}),
    ...(ctx.assuranceProtects ? { protectedByAssurance: (t: EntityId) => ctx.assuranceProtects!(t, s.hoh!) } : {}),
  };
}

/** ORW-281 4c: stage the veto ceremony. An NPC holder's use/save and an NPC HOH's replacement are decided HERE, once, by the same reads in the same order as the one-beat path (none draw rng); the player's own decisions are steps. */
function planVetoCeremony(s: LiveSeasonState, ctx: SeasonCtx): CeremonyProgress {
  const st = CEREMONY_STEPS["veto-ceremony"]!;
  const base = { kind: "veto-ceremony" as const, hold: "veto-ceremony" as const, at: 0 };
  if (s.vetoHolder === ctx.player) return { ...base, steps: [...st.withChoice] };
  const steps = [...st.npc];
  const saved = npcVetoSave(s, ctx);
  let vetoOutcome: NonNullable<CeremonyProgress["vetoOutcome"]> = { used: false };
  if (saved) {
    const options = replacementOptions(s, ctx, saved);
    if (options.length > 0) {
      vetoOutcome = { used: true, saved };
      if (s.hoh === ctx.player) steps.splice(steps.indexOf("result"), 0, "replacement");
      else vetoOutcome.replacement = npcReplacementPick(s, ctx, saved, options);
    }
  }
  return { ...base, steps, vetoOutcome };
}

/** After a veto save: the HOH names the replacement (player pends; NPC auto-picks). */
function resolveReplacement(s: LiveSeasonState, ctx: SeasonCtx): BeatEvent | null {
  const options = replacementOptions(s, ctx);
  if (options.length === 0) {
    // Final-4 edge: no legal replacement exists, so the veto cannot force one — it
    // resolves UNUSED and the original nominees stand (the holder is the sole voter).
    s.vetoUsed = false; s.saved = undefined; s.finalNominees = [s.nominees![0], s.nominees![1]]; s.beat = "eviction";
    return { beat: "veto-ceremony", content: `${s.vetoHolder} does not use the veto`, participants: [s.vetoHolder!] };
  }
  if (s.hoh === ctx.player) {
    s.pending = { kind: "replacement", by: ctx.player, saved: s.saved!, options };
    return null;
  }
  // The replacement reads the same blended strategy (0044): threat + the rattled-paranoia term + the
  // bloc shield + the HOH's style. If the target is still up (the pawn came down), the HOH names a new
  // PAWN; if the target came down — or this is a backdoor — they name the real target (0044 §9).
  const replacement = npcReplacementPick(s, ctx, s.saved!, options);
  s.replacement = replacement; s.finalNominees = [otherNominee(s), replacement]; s.beat = "eviction";
  ctx.assuranceNominated?.(s.hoh!, replacement); // B4 review fix: naming an assured houseguest the REPLACEMENT breaks the HOH's assurance to them too
  return {
    beat: "veto-ceremony",
    content: `${s.vetoHolder} uses the veto on ${s.vetoHolder === s.saved ? "themselves" : s.saved}; ${s.hoh} names ${replacement} as the replacement`,
    participants: [s.vetoHolder!, s.saved!, s.hoh!, replacement],
  };
}

/**
 * The NPC policy for ANY pending player decision (B55/audit D12): what an NPC sitting in the
 * player's seat would do, by the SAME relationship-driven reads the loop's own NPC paths use.
 * Lets the calibration driver (`playSeason`) and tests auto-answer pendings so the one live
 * loop plays unattended — there is no second rulebook to drift.
 */
export function autoDecision(s: LiveSeasonState, ctx: SeasonCtx, rng: RandomnessSource): DecisionInput {
  const p = s.pending;
  if (!p) throw new Error("no pending decision to auto-resolve");
  const byThreat = (holder: EntityId, cands: readonly EntityId[]): EntityId =>
    [...cands].sort((a, b) => ctx.rel.edge(holder, b).threat - ctx.rel.edge(holder, a).threat)[0]!;
  switch (p.kind) {
    case "comp-intent":
      return { kind: "comp-intent", intent: "compete" };
    case "comp-round":
      // The staged per-round approach (0006 staged-rounds): an NPC in the player's seat competes
      // every round (the same default the loop's NPC competitors use — no second rulebook).
      return { kind: "comp-round", intent: "compete" };
    case "nominations": {
      // The same strategic read the loop's own NPC HOHs use (no second rulebook).
      const [a, b] = nominationStrategy(p.by, s.active, ctx.rel, {
        blocs: currentBlocs(s, ctx),
        mood: ctx.emotionalOf?.(p.by) ?? 0.5, paranoiaMult: ctx.paranoiaMult,
        disposition: ctx.dispositionOf?.(p.by) ?? "neutral",
        style: ctx.nominationStyleOf?.(p.by),
      });
      return { kind: "nominations", choice: [a, b] };
    }
    case "veto-decision": {
      // Mirror the NPC veto holder: save self if nominated, else the most save-worthy nominee
      // (trust shaded by demonstrated loyalty, E54) — from the LEGAL saveable set only (empty at
      // Final 4, E36: using the veto is barred).
      const saved = p.saveable.includes(p.by)
        ? p.by
        : ctx.rel.chooseVetoSave(p.by, p.saveable);
      return saved ? { kind: "veto-decision", use: true, save: saved } : { kind: "veto-decision", use: false };
    }
    case "houseguests-choice":
      return { kind: "houseguests-choice", pick: ctx.rel.chooseStrongestBond(p.by, p.options, rng) };
    case "replacement":
      // The same pawn-or-target replacement read the loop's NPC HOHs use (0044 §9) — no second rulebook.
      return {
        kind: "replacement",
        replacement: replacementPick(p.by, otherNominee(s), p.options, s.active, ctx.rel, {
          blocs: currentBlocs(s, ctx), mood: ctx.emotionalOf?.(p.by) ?? 0.5, paranoiaMult: ctx.paranoiaMult, style: ctx.nominationStyleOf?.(p.by),
          target: s.nominationTarget,
        }),
      };
    case "eviction-vote":
      return { kind: "eviction-vote", vote: voteChoice(p.by, p.nominees, ctx, currentBlocs(s, ctx), s.hoh ?? undefined) };
    case "tie-break":
      return { kind: "tie-break", evict: voteChoice(p.by, p.nominees, ctx, currentBlocs(s, ctx)) };
    case "final-eviction":
      return { kind: "final-eviction", evict: byThreat(p.by, p.options) };
    case "goodbye-message":
      // The same relationship-derived tone an NPC sender would use (no second rulebook).
      return { kind: "goodbye-message", tone: goodbyeTone(p.by, p.evictee, ctx) };
    case "exit-interview":
      // 0130 — the same manner-derived stance an NPC evictee would take (auto-play default; the live
      // player answers for themselves through submitDecision).
      return { kind: "exit-interview", stance: npcExitStance(p.evictee, s) };
    case "spectator-choice":
      return { kind: "spectator-choice", mode: "watch" };
    case "finale-interview":
      return { kind: "finale-interview", stance: npcExitStance(p.by, s) };
    case "finale-statement":
      return { kind: "finale-statement", statement: "" };
    case "finale-answer":
      return { kind: "finale-answer", appeal: bestAppeal(edgeAsJuryRel(s, p.juror, p.by, ctx), mannerFor(s, p.juror, p.by)) };
    case "juror-question":
      return { kind: "juror-question", question: "" };
    case "juror-vote": {
      const lean = (fin: EntityId): number => juryLean(edgeAsJuryRel(s, p.by, fin, ctx), mannerFor(s, p.by, fin));
      return { kind: "juror-vote", vote: lean(p.finalists[0]) >= lean(p.finalists[1]) ? p.finalists[0] : p.finalists[1] };
    }
    case "self-evict":
      // 0061: an NPC sitting in the player's seat NEVER voluntarily quits — and the self-evict
      // confirmation never rides `s.pending` (it lives on `selfEvictPending`), so the auto-driver
      // (calibration / admin fast-forward) is never asked to resolve one. Refuse defensively.
      throw new Error("self-eviction is a deliberate player choice — never auto-resolved");
    case "ceremony-step":
      throw new Error("a ceremony watch step is answered by advanceGame, never auto-decided");
    case "secret-veto":
      // 0025: a rational underdog on the block plays their one-time safety to save themselves.
      return { kind: "secret-veto", use: true };
  }
}

/** Apply the player's decision for the current `pending`, then continue to the next beat. */
export function applyDecision(
  s: LiveSeasonState, input: DecisionInput, ctx: SeasonCtx,
  // Only the Houseguest's-Choice resume needs randomness (to run the veto comp once the field completes);
  // the live adapter passes the beat-deterministic rng, so the same seed reproduces the same outcome.
  rng: RandomnessSource = new SeededRandom(1)
): BeatEvent {
  // `comp-intent` and `comp-round` are interchangeable aliases for the staged per-round approach (the
  // live pending is `comp-round`; the legacy/alias input may arrive as either). Every other kind must match.
  const compApproach = (k: string): boolean => k === "comp-intent" || k === "comp-round";
  const matches = s.pending && (s.pending.kind === input.kind || (compApproach(s.pending.kind) && compApproach(input.kind)));
  if (!matches) {
    throw new Error(`no pending ${input.kind} decision`);
  }
  switch (input.kind) {
    case "nominations": {
      const legal = new Set(s.active.filter((h) => h !== s.hoh));
      const [a, b] = input.choice;
      if (a === b) throw new Error("cannot nominate the same houseguest twice");
      if (!legal.has(a) || !legal.has(b)) throw new Error("illegal nominee");
      if (s.ceremony?.kind === "nominations") { // ORW-281 4a: the choice is the outcome; the 'named' step publishes it
        s.pending = undefined;
        s.ceremony.outcome = { nominees: [a, b], fromPlayer: true };
        s.ceremony.at = s.ceremony.steps.indexOf("named");
        return openCeremonyStep(s, ctx)!;
      }
      if (ctx.assuranceNominated) for (const n of [a, b]) ctx.assuranceNominated(s.hoh!, n); // ORW-615: the player HOH settles their assurances like anyone
      ctx.assuranceKeptAtNominations?.(s.hoh!, [a, b]);
      s.nominees = [a, b]; s.nominationTarget = undefined; s.pending = undefined; s.beat = "veto-competition";
      return { beat: "nominations", content: `${s.hoh} nominates ${a} and ${b}`, participants: [s.hoh!, a, b] };
    }
    case "veto-decision": {
      const nominees = s.nominees!;
      // Validate BEFORE consuming the pending decision (B59/audit I): an illegal save must refuse
      // and leave the decision standing — the old order cleared `pending` first and stranded the loop.
      const save = input.use ? input.save : undefined;
      if (input.use && (!save || !nominees.includes(save))) throw new Error("can only veto a current nominee");
      // E36: with no legal replacement (Final 4) "use" is refused with the decision STANDING —
      // never accepted and then silently inverted into "does not use the veto".
      if (input.use && selectableReplacements(weekState(s, ctx)).length === 0) {
        throw new Error("the veto cannot be used — no legal replacement nominee exists, so the nominations stand");
      }
      s.pending = undefined;
      if (s.ceremony?.kind === "veto-ceremony") { // ORW-281 4c: the decision is recorded, NOT published; the 'result' step (or the player's replacement) publishes it
        const c = s.ceremony;
        if (!input.use || replacementOptions(s, ctx, save).length === 0) c.vetoOutcome = { used: false };
        else if (s.hoh === ctx.player) { c.vetoOutcome = { used: true, saved: save! }; c.steps.splice(c.steps.indexOf("result"), 0, "replacement"); }
        else c.vetoOutcome = { used: true, saved: save!, replacement: npcReplacementPick(s, ctx, save!, replacementOptions(s, ctx, save)) };
        c.at = c.steps.indexOf(c.vetoOutcome.used && !c.vetoOutcome.replacement ? "replacement" : "result");
        return openCeremonyStep(s, ctx) as BeatEvent; // NULL (the player-HOH 'replacement' step opens, nothing published yet) is a legal commit(null); the declared type stays non-null so the many direct callers are untouched
      }
      if (!input.use) {
        s.vetoUsed = false; s.finalNominees = [nominees[0], nominees[1]]; s.beat = "eviction";
        return { beat: "veto-ceremony", content: `${ctx.player} does not use the veto`, participants: [ctx.player] };
      }
      s.vetoUsed = true; s.saved = save!;
      // The HOH names the replacement. If the player is ALSO HOH, that's the next decision.
      const ev = resolveReplacement(s, ctx);
      return ev ?? { beat: "veto-ceremony", content: `${ctx.player} uses the veto on ${ctx.player === save ? "themselves" : save}`, participants: [ctx.player, save!] };
    }
    case "comp-intent":
    case "comp-round": {
      // 0006 staged-rounds evolution: the player commits their approach for the CURRENT elimination
      // round (compete / throw / play-safe), seeing who is still in. STRUCTURED selection only — never
      // parsed from prose. It is committed BEFORE the round resolves; resolving locks it (the round can
      // not be re-labeled after). Adaptation is forward-only: the NEXT round re-asks over the still-in field.
      // (`comp-intent` is the legacy alias the FE/tests may still send — same per-round semantics.)
      s.compIntent = input.intent;
      s.pending = undefined;
      // Resume the staged sub-loop: it resolves exactly THIS round (eliminate the lowest), then either
      // pauses again for the next round or crowns the last standing.
      if (s.beat === "hoh-competition") return resolveHohBeat(s, ctx, rng)!;
      // E35: at the veto the field is already drawn (the draw ceremony precedes the rounds) — resolve.
      return resolveVetoComp(s, ctx, rng)!;
    }
    case "houseguests-choice": {
      // The player drew Houseguest's Choice and picks the sixth veto player (B45/audit B4).
      const options = (s.pending as { options: EntityId[] }).options;
      if (s.ceremony?.kind === "veto-draw") { // ORW-281 4b: the pick completes the (not yet published) field; the 'field' step publishes it
        const d = s.ceremony.draw!;
        if (!options.includes(input.pick) || d.field.includes(input.pick)) throw new Error("the Houseguest's Choice must pick an eligible candidate who is not already drawn");
        s.pending = undefined;
        d.hc!.picked = input.pick;
        s.ceremony.at = s.ceremony.steps.indexOf("field");
        return openCeremonyStep(s, ctx)!;
      }
      // C1: legality is RE-DERIVED at resume — the pick must be an offered candidate AND must not
      // already stand in the drawn field (a stale offer can never produce a duplicate competitor).
      if (!options.includes(input.pick) || s.vetoField!.includes(input.pick)) {
        throw new Error("the Houseguest's Choice must pick an eligible candidate who is not already drawn");
      }
      s.pending = undefined;
      s.vetoField = [...s.vetoField!, input.pick]; // the player's pick completes the field
      // E35: the completed field is the witnessed beat; the STAGED comp resolves on the NEXT advance,
      // pausing for the player's per-round approach (`comp-round`) inside the sub-loop (0006 staged-rounds).
      return {
        beat: "veto-draw",
        content: `${ctx.player} names ${input.pick} to fill the final veto spot`,
        participants: [...s.vetoField],
      };
    }
    case "replacement": {
      if (s.ceremony?.kind === "veto-ceremony") { // ORW-281 4c: the HOH's pick is the outcome; the 'result' step publishes it
        const c = s.ceremony;
        if (!new Set(replacementOptions(s, ctx, c.vetoOutcome!.saved)).has(input.replacement)) throw new Error("illegal replacement nominee");
        s.pending = undefined;
        c.vetoOutcome!.replacement = input.replacement; c.vetoOutcome!.fromPlayer = true;
        c.at = c.steps.indexOf("result");
        return openCeremonyStep(s, ctx)!; // the 'result' step publishes
      }
      const legal = new Set(selectableReplacements(weekState(s, ctx)).filter((h) => h !== s.saved));
      if (!legal.has(input.replacement)) throw new Error("illegal replacement nominee");
      s.replacement = input.replacement; s.finalNominees = [otherNominee(s), input.replacement];
      ctx.assuranceNominated?.(s.hoh!, input.replacement); // ORW-615: as an NPC HOH's replacement does
      s.pending = undefined; s.beat = "eviction";
      return { beat: "veto-ceremony", content: `${s.hoh} names ${input.replacement} as the replacement`, participants: [s.hoh!, input.replacement] };
    }
    case "eviction-vote": {
      const fn = s.finalNominees!;
      if (!fn.includes(input.vote)) throw new Error("can only vote to evict a final nominee");
      s.pending = undefined;
      // The player is a voter ⇒ the HOH is an NPC ⇒ no player tie-break; stage the reveal with their vote (0047).
      beginEviction(s, ctx, rng, input.vote);
      return advanceEviction(s, ctx, rng)!; // the first vote reveal — never pends (the player is not the HOH)
    }
    case "tie-break": {
      // The player Head of Household breaks a tied eviction vote, after the reveal (B44/audit B2 · 0047).
      const e = s.eviction!;
      if (!e.nominees.includes(input.evict)) throw new Error("the tie-break must choose a current nominee");
      s.pending = undefined;
      // ORW-1532: the player's tie-break is a vote too (as an NPC HOH's is): it breaks or keeps what they said about it, in the open.
      ctx.assuranceVotedOut?.(s.hoh!, input.evict);
      ctx.assuranceKeptAtVote?.(s.hoh!, e.nominees[0] === input.evict ? e.nominees[1] : e.nominees[0]);
      return commitStagedEviction(s, ctx, input.evict, rng);
    }
    case "final-eviction": {
      // Final 3 (0045): the player IS the final HOH and personally evicts one of the other two.
      const rivals = s.active.filter((h) => h !== s.hoh);
      if (!rivals.includes(input.evict)) throw new Error("can only evict one of the other two finalists");
      s.pending = undefined;
      if (s.ceremony?.kind === "final-eviction") { // ORW-291 (C): the choice is the outcome; the 'result' step publishes it
        s.ceremony.finalEvictee = input.evict;
        s.ceremony.at = s.ceremony.steps.indexOf("result");
        return openCeremonyStep(s, ctx)!;
      }
      const ev: BeatEvent = { beat: "final-eviction", content: `${s.hoh} evicts ${input.evict}, setting the Final 2`, participants: [s.hoh!, input.evict] };
      applyEviction(s, input.evict, ctx, [s.hoh!]);
      return ev;
    }
    case "goodbye-message": {
      // E34: the player's OWN goodbye — the tone is their choice (the engine never computes it
      // from their hidden edge), folded into the evictee's manner EXACTLY as NPC tones are.
      const p = s.pending;
      if (!p || p.kind !== "goodbye-message") throw new Error("no pending goodbye message");
      if (!GOODBYE_TONES.includes(input.tone)) throw new Error("a legal goodbye tone is required (warm / respectful / cold)");
      const e = s.eviction;
      s.pending = undefined;
      if (e) e.goodbyeIx += 1;
      const row = ((s.mannerByEvictee ??= {})[p.evictee] ??= {});
      row[p.by] = { ...(row[p.by] ?? {}), ...goodbyeMannerFor(input.tone) };
      resumeFinalEvictionSendOff(s); // ORW-1195: on finale night the ceremony carries on to its next step
      return {
        beat: "eviction-goodbye",
        content: `${p.by} leaves ${p.evictee} a ${input.tone} goodbye message`,
        participants: [p.by, p.evictee],
      };
    }
    case "exit-interview": {
      // 0130: the player, as the EVICTEE, gives their own exit interview — the posture (and their words)
      // are THEIRS (the engine never authors them), recorded for the 0048 retrospective exactly as an NPC
      // stance is. Expressive only: it mutates no seeded state.
      const p = s.pending;
      if (!p || p.kind !== "exit-interview") throw new Error("no pending exit interview");
      if (!EXIT_STANCES.includes(input.stance)) throw new Error("a legal exit stance is required (gracious / defiant / bitter)");
      const e = s.eviction;
      s.pending = undefined;
      if (e) e.exitInterviewDone = true;
      const crowd = s.audience?.crowd.find((c) => c.week === s.week && c.evictee === p.evictee)?.reaction; // ORW-624: the crowd the player walked out to
      (s.exitInterviews ??= []).push({ week: s.week, evictee: p.evictee, stance: input.stance, ...(input.message ? { message: input.message } : {}), ...(crowd ? { crowd } : {}) });
      resumeFinalEvictionSendOff(s); // ORW-1195
      return {
        beat: "exit-interview",
        content: exitInterviewContent(p.evictee, input.stance),
        participants: [p.evictee],
      };
    }
    // --- early eviction (0133) -------------------------------------------------
    case "spectator-choice": {
      const p = s.pending;
      if (!p || p.kind !== "spectator-choice") throw new Error("no pending spectator choice");
      if (!SPECTATOR_MODES.includes(input.mode)) throw new Error("a legal spectator mode is required (watch / skip)");
      s.pending = undefined;
      s.spectatorOffered = true;
      // A re-raised card (watch -> skip) keeps the ORIGINAL sinceWeek, so the weeks already digested are not dropped from the player's recap.
      s.spectator = { mode: input.mode, sinceWeek: s.spectator?.sinceWeek ?? s.week };
      return {
        beat: "spectator-choice",
        content: input.mode === "skip"
          ? `${p.by} chooses to skip ahead to the finale`
          : `${p.by} chooses to keep watching the rest of the season`,
        participants: [p.by],
      };
    }
    case "finale-interview": {
      const p = s.pending;
      if (!p || p.kind !== "finale-interview") throw new Error("no pending finale interview");
      if (!EXIT_STANCES.includes(input.stance)) throw new Error("a legal interview stance is required (gracious / defiant / bitter)");
      s.pending = undefined;
      s.finaleInterview = { stance: input.stance, ...(input.message ? { message: input.message } : {}) };
      return { beat: "finale-interview", content: `${p.by} is interviewed on the finale night`, participants: [p.by] };
    }
    // --- secret veto (0025 reactive redesign) ---------------------------------
    case "secret-veto": {
      const p = s.pending;
      if (!p || p.kind !== "secret-veto") throw new Error("no pending secret-veto decision");
      const sp = s.secretVeto;
      if (!sp || sp.used || sp.holder !== p.by) throw new Error("no secret veto to play");
      s.pending = undefined;
      if (!input.use) {
        // The player holds it for later — not consumed, but not re-offered this week; the eviction proceeds.
        sp.declinedWeek = s.week;
        s.beat = "eviction";
        return { beat: "eviction", content: `${p.by} keeps their options to themselves`, participants: [p.by] };
      }
      const options = secretVetoReplacementOptions(s, sp.holder);
      if (options.length === 0) throw new Error("the secret veto cannot be played — no legal replacement exists");
      return playSecretVeto(s, ctx, sp.holder, options);
    }
    // --- finale (0037) ---------------------------------------------------------
    case "finale-statement": {
      const f = s.finale!;
      const p = s.pending;
      if (!p || p.kind !== "finale-statement") throw new Error("no pending finale statement");
      // Free-text flavor — carries NO score (anti-sycophancy: only structured appeals sway).
      const by = p.by;
      s.pending = undefined;
      f.statementIx += 1;
      return { beat: "finale", content: `${by} gives an opening statement`, participants: [by] };
    }
    case "finale-answer": {
      const f = s.finale!;
      const p = s.pending;
      if (!p || p.kind !== "finale-answer") throw new Error("no pending finale answer");
      if (!FINALE_APPEALS.includes(input.appeal)) throw new Error("no legal appeal");
      recordAppeal(f, p.by, p.juror, input.appeal);
      s.pending = undefined;
      f.questionIx += 1;
      return { beat: "finale", content: `${p.by} answers ${p.juror} (${input.appeal})`, participants: [p.by, p.juror] };
    }
    case "juror-question": {
      // E37: the player-juror's question is SCORELESS flavor — recording it changes no tally;
      // the NPC finalist's answer is still engine-chosen exactly as for any juror.
      const f = s.finale!;
      const p = s.pending;
      if (!p || p.kind !== "juror-question") throw new Error("no pending juror question");
      s.pending = undefined;
      const appeal = bestAppeal(edgeAsJuryRel(s, p.by, p.finalist, ctx), mannerFor(s, p.by, p.finalist));
      recordAppeal(f, p.finalist, p.by, appeal);
      f.questionIx += 1;
      return { beat: "finale", content: `${p.by} questions ${p.finalist}; ${p.finalist} answers (${appeal})`, participants: [p.finalist, p.by] };
    }
    case "juror-vote": {
      const f = s.finale!;
      const p = s.pending;
      if (!p || p.kind !== "juror-vote") throw new Error("no pending juror vote");
      // An illegal vote (not one of the two finalists) is refused; the pending decision stands.
      if (!p.finalists.includes(input.vote)) throw new Error("can only vote for one of the two finalists");
      (f.votes ??= {})[ctx.player] = input.vote;
      s.pending = undefined;
      return { beat: "finale", content: `you cast your jury vote`, participants: [ctx.player] };
    }
    case "self-evict": {
      // 0061: a confirmed self-eviction does NOT flow through the ceremony-pending machinery (it
      // lives on `selfEvictPending`, alongside any ceremony pending). The adapter executes it via
      // `applySelfEviction` so it never overrides an in-flight ceremony — this seam refuses it, so
      // there is no second exit path through the standard decision rulebook.
      throw new Error("self-eviction is executed through the dedicated confirmed-quit seam, not applyDecision");
    }
  }
}
