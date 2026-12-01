/**
 * World first (ORW-1247, slice S9 / TC-2.10): the summon rule, pure. When the player calls a houseguest who is in ANOTHER room, the engine decides whether they come. The decision reads only facts the adapter hands in
 * (awake, in the house, held by a ceremony, in a locked private talk, refusing by their own state, how far); the words the player is told come from the fixed `SUMMON_CUES` and say only what the player could see or hear:
 * the hidden reason (asleep, busy, refusing) never changes the words for someone out of sight, and no cue names a room (a room appears only as a `lead` the adapter adds when the player watched the houseguest go).
 * The same room, another zone, is the zones rule's (joinConversation, rules A to I), not this one. No state, no rng, no I/O.
 */
import type { SummonOutcome } from "../ports/GameSession";

export type SummonKind = SummonOutcome["outcome"];

/** What the engine knows about the called houseguest and the player at the moment of the call. */
export interface SummonFacts {
  /** The houseguest is already in the player's room: the zones rule decides, not this one. */
  sameRoom: boolean;
  /** The player is somewhere a houseguest can walk to (not the diary room). */
  playerReachable: boolean;
  /** Active and in the house (not evicted, not still waiting to enter at the premiere, not called to the diary room). */
  here: boolean;
  awake: boolean;
  /** A ceremony or other whole-house event holds everyone. */
  heldByEvent: boolean;
  /** The player is in a locked private talk with someone else: nobody walks into that room. */
  lockedTalk: boolean;
  /** Their own state declines (the existing talk-alone consent read). Only asked when everything else says they are free. */
  refuses: boolean;
  /** Next door or in view: they hear and can be there this turn. */
  near: boolean;
  /** The player can see their room from where they stand. */
  visible: boolean;
  /** This turn's `settleWorld` already ran: nobody can arrive this turn any more. */
  settled: boolean;
}

/** The public words, one table. None names a room or a reason; the ones for someone out of sight are all the same line. */
export const SUMMON_CUES = {
  /** Heard from where they are, they answer they are coming (across the house, or after this turn's settle). */
  onTheWay: "calls back that they are on their way",
  /** Nobody out of sight answers: whatever the reason. */
  noAnswer: "no answer comes",
  /** Someone the player can see, awake and not coming. */
  staysPut: "stays where they are",
  /** A sleeper the player can see. */
  asleepInView: "is asleep and does not stir",
  /** A promised arrival that failed at the settle: no reason, no room. */
  notAfterAll: "does not come after all",
} as const;

/** The cue of an arrival is S3's table row for the public kind "summoned"; kept here so the answer and the arrival read the same. */
export const SUMMON_ARRIVAL_CUE = "comes over when you call";

/** Null when the rule does not apply (the same room). Otherwise the outcome and the public cue. */
export function decideSummon(f: SummonFacts): { outcome: SummonKind; cue: string } | null {
  if (f.sameRoom) return null;
  const notComing = (): { outcome: SummonKind; cue: string } => ({ outcome: "not-coming", cue: f.visible ? (f.awake ? SUMMON_CUES.staysPut : SUMMON_CUES.asleepInView) : SUMMON_CUES.noAnswer });
  if (!f.here || !f.playerReachable || !f.awake || f.heldByEvent || f.lockedTalk || f.refuses) return notComing();
  if (f.near && !f.settled) return { outcome: "comes", cue: SUMMON_ARRIVAL_CUE };
  return { outcome: "on-the-way", cue: SUMMON_CUES.onTheWay };
}
