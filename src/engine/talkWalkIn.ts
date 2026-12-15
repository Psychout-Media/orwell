/**
 * ORW-1523 (Ryne, 2026-12-06: "I think a house guest could walk in, but... whoever was a part of the private conversation, I think could easily... Do you mind coming back in 5-10 minutes?"). A private talk is not locked:
 * anyone may walk in, a nosy houseguest more often; either person in the talk can ask the one who walked in for some privacy, and that one decides from who they are and how they feel about the asker.
 * Pure: no state, no rng, no I/O. The caller supplies the sheet reads and a keyed jitter from a side stream; nothing here is ever shown to the player.
 */
import { clamp01 } from "../domain/num";
import { REASONS } from "./agendaConstants";

export const TALK_WALK_IN = {
  /** Game hours between one nosy houseguest's chances to drift in on a talk they notice (the clock, never a count of messages). */
  slotHours: 0.25,
  /** Game hours after a talk begins in which the house's own movement seats nobody beside the two (less than one message of game time). */
  arriveHours: 0.05,
  /** Game hours a houseguest who gave the talk some room stays away before they may come back. */
  backAfterHours: 0.5,
  /** The chance per slot: a floor anyone has, what nosiness adds (squared, so the nosy stand out), and what feeling threatened by the two adds. */
  driftFloor: 0.02,
  driftNosy: 0.4,
  driftThreat: 0.15,
  /** The width of the keyed jitter that separates near ties. */
  jitter: 0.08,
  /** The partner speaks up when their wish for privacy clears this. */
  partnerAsksAt: 0.3,
} as const;

/** How much each archetype wants to know what is going on (0..1). */
const NOSY_BY_ARCHETYPE: Readonly<Record<string, number>> = {
  "comp-beast": 0.25, mastermind: 0.85, "social-butterfly": 0.9, floater: 0.55, villain: 0.75, underdog: 0.4,
  flirt: 0.55, loyalist: 0.3, wildcard: 0.65, analyst: 0.8, hothead: 0.45, peacemaker: 0.2,
};
const NOSY_BY_STYLE: Readonly<Record<string, number>> = { aggressive: 0, social: 0.1, strategic: 0.1, "under-the-radar": 0.05, emotional: -0.05, loyal: -0.1 };

export function nosinessOf(archetype: string | undefined, strategyStyle: string | undefined): number {
  return clamp01((NOSY_BY_ARCHETYPE[archetype ?? ""] ?? 0.5) + (NOSY_BY_STYLE[strategyStyle ?? ""] ?? 0));
}

/** How openly this person acts (the same candor the mood-cause telling uses): a candid one stays and says so, a closed one pretends to go. */
export function candorOf(archetype: string | undefined, strategyStyle: string | undefined): number {
  return clamp01((REASONS.candorByArchetype[archetype ?? ""] ?? 0.5) + (REASONS.candorByStyle[strategyStyle ?? ""] ?? 0));
}

/** The chance, per time slot, that a houseguest who can notice the talk drifts into it. `threat` is the larger threat they feel from either of the two. */
export function talkDriftChance(nosiness: number, threat: number): number {
  const n = clamp01(nosiness);
  return TALK_WALK_IN.driftFloor + TALK_WALK_IN.driftNosy * n * n + TALK_WALK_IN.driftThreat * Math.max(0, clamp01(threat) - 0.5);
}

export interface PrivacySheet {
  nosiness: number;
  candor: number;
  /** How the one who walked in feels about the one asking them, 0..1. */
  affinityToAsker: number;
  /** How much of a threat they find the one asking, 0..1. */
  threatFromAsker: number;
}

/** `leaves`: gives them the room. `lingers`: stays and hears. `listens`: seems to go, and listens from next door. */
export type PrivacyAnswer = "leaves" | "lingers" | "listens";

export function privacyAnswer(s: PrivacySheet, jitter = 0): PrivacyAnswer {
  const n = clamp01(s.nosiness), c = clamp01(s.candor), a = clamp01(s.affinityToAsker), t = clamp01(s.threatFromAsker);
  const hostility = Math.max(0, 0.5 - a) * 2;
  const leaves = 0.75 + 0.4 * (a - 0.5) - 0.35 * n + jitter;
  const lingers = 0.1 + 0.45 * n * c + 0.7 * hostility + 0.2 * c;
  const listens = 0.1 + 0.85 * n * (1 - c) + 0.2 * t + 0.2 * hostility;
  if (leaves >= lingers && leaves >= listens) return "leaves";
  return lingers >= listens ? "lingers" : "listens";
}

/** Does the houseguest in the talk speak up themselves? A closed person, or one wary of who walked in, does; one who is open or likes them does not. */
export function partnerAsksForPrivacy(partner: { candor: number; affinityToWalkIn: number; affinityToPlayer: number }, jitter = 0): boolean {
  const wish = 0.6 * (1 - clamp01(partner.candor)) + 0.8 * (0.5 - clamp01(partner.affinityToWalkIn)) + 0.3 * (clamp01(partner.affinityToPlayer) - 0.5) + jitter;
  return wish > TALK_WALK_IN.partnerAsksAt;
}

/**
 * ORW-1604 (Ryne, live play: in a mundane talk a walk-in simply joins; in a private strategy, deal or secret talk an ally can be drawn in, while a rival, an outsider or the one the talk is about gets "give us a minute").
 * What the houseguest in a private talk does when someone walks in, read from what the engine already holds: who is allied with whom, how the partner feels about them, whom the talk is about, and what the talk is.
 * Pure: no rng, no I/O, no model call. The reason never crosses to the player; only what the partner then did (drew them in, or asked for a minute) is told.
 */
/** ORW-1604: the recorded scene kinds that make a talk private by what it is (a deal or alliance pitch, a plan, a secret). The one set both the session (does a scene start a private talk) and `walkInTake` read. */
export const PRIVATE_TALK_TOPICS: ReadonlySet<string> = new Set<string>(["alliance", "strategy", "gossip"]);

export const WALK_IN_TAKE = {
  /** The recorded scene kinds that make a talk private by what it is about (`PRIVATE_TALK_TOPICS`). */
  privateTopics: PRIVATE_TALK_TOPICS,
  /** The partner finds the one who walked in a rival when their own threat read of them reaches this, */
  rivalThreat: 0.65,
  /** or their own affinity for them is this low. */
  rivalAffinity: 0.25,
} as const;

export interface WalkInRelation {
  /** The recorded kind of scene that made the talk private; absent when an ask made it private (read as a strategy talk). */
  topic?: string;
  /** The one who walked in is whom the talk is about (named by a recorded scene of it). */
  isTarget: boolean;
  /** Shares a named alliance or an open deal with the houseguest in the talk. */
  allyOfPartner: boolean;
  /** Shares a named alliance or an open deal with the player. */
  allyOfPlayer: boolean;
  /** The partner's own (hidden) read of them, and whether the partner is working against them (an active goal on them). */
  partnerThreat: number;
  partnerAffinity: number;
  partnerAgainst: boolean;
  /** In a named alliance that neither the partner nor the player is in, and that the partner knows of. */
  outsider: boolean;
}

/** `welcome`: drawn into the talk, nobody asks them to go. `deflect`: the partner asks them for a minute. `open`: nothing on record decides it; the partner's own wish does, as before (ORW-1523, `partnerAsksForPrivacy`). */
export type WalkInTake = "welcome" | "deflect" | "open";

export function walkInTake(r: WalkInRelation): WalkInTake {
  if (!WALK_IN_TAKE.privateTopics.has(r.topic ?? "strategy")) return "welcome"; // a mundane talk: a walk-in just joins
  if (r.isTarget) return "deflect"; // the one it is about does not get to hear it
  if (r.partnerAgainst) return "deflect"; // the partner is working to get them out (an active goal on them): even an ally of theirs is not pulled into a plan
  if (r.allyOfPartner) return "welcome"; // an ally is trusted with the talk even when the partner's feelings about them are mixed
  if (clamp01(r.partnerThreat) >= WALK_IN_TAKE.rivalThreat || clamp01(r.partnerAffinity) <= WALK_IN_TAKE.rivalAffinity) return "deflect"; // a rival
  if (r.allyOfPlayer) return "welcome";
  if (r.outsider) return "deflect";
  return "open";
}

/**
 * ORW-1535 (Ryne, 11-04: "NPCs are autonomous and can interrupt the player"; 12-06: a private talk is not locked). A houseguest whose own want has crossed the desire clock's threshold may BREAK IN on a private
 * word the player is having, by who they are: a bold, hot-headed one barges in when the want is pressing; a timid or deferential one waits for the talk to end; anyone is pushed further when they feel threatened
 * by either of the two talking. Pure: no state, no rng, no I/O; the caller passes a keyed jitter from its own side stream. Nothing here is ever shown to the player.
 */
export const TALK_BREAK_IN = {
  /** Their will to break in must clear this. */
  bar: 1.25,
  /** What boldness, how far past the threshold the want is, and feeling threatened by the two each weigh. */
  bold: 0.5,
  press: 0.35,
  stake: 0.3,
  /** What being close to the one in the talk adds (coming in for a friend). */
  close: 0.3,
  /** How far past the desire clock's threshold reads as "as pressing as it gets" (urgency units). */
  pressSpan: 1,
  /**
   * The width of the keyed jitter (one draw per houseguest per quarter hour, from the caller's side stream). ORW-1535 rate call (Coordinator, realism): it is wide on purpose, so it is the CHANCE a houseguest
   * who is willing comes in this quarter hour, not a tie-break. Measured over 20 played eviction mornings: about 1 break-in attempt in 8 of the player's private talks (it was 1 in 19), led by hotheads, villains and wildcards.
   */
  jitter: 1,
} as const;

/** How readily each archetype cuts into someone else's conversation (0..1). */
const BOLD_BY_ARCHETYPE: Readonly<Record<string, number>> = {
  "comp-beast": 0.6, mastermind: 0.55, "social-butterfly": 0.6, floater: 0.3, villain: 0.9, underdog: 0.4,
  flirt: 0.6, loyalist: 0.3, wildcard: 0.85, analyst: 0.35, hothead: 0.95, peacemaker: 0.15,
};
const BOLD_BY_STYLE: Readonly<Record<string, number>> = { aggressive: 0.15, emotional: 0.1, social: 0.05, strategic: 0, loyal: -0.05, "under-the-radar": -0.15 };

export function boldnessOf(archetype: string | undefined, strategyStyle: string | undefined): number {
  return clamp01((BOLD_BY_ARCHETYPE[archetype ?? ""] ?? 0.45) + (BOLD_BY_STYLE[strategyStyle ?? ""] ?? 0));
}

export interface BreakInSheet {
  /** The desire clock's urgency of their want (already over `threshold`). */
  urgency: number;
  /** The desire clock's threshold (the urgency at which any want approaches). */
  threshold: number;
  boldness: number;
  /** The larger threat they feel from either of the two talking, 0..1. */
  threat: number;
  /** How close they are to the one the player is talking with (their own read: mean of affinity and trust), 0..1; absent reads as not close. */
  bondToPartner?: number;
}

/** Does this houseguest break in on the private talk now? */
export function breaksIn(s: BreakInSheet, jitter = 0): boolean {
  const press = clamp01((s.urgency - s.threshold) / TALK_BREAK_IN.pressSpan);
  const stake = Math.max(0, clamp01(s.threat) - 0.5) * 2;
  const close = clamp01((clamp01(s.bondToPartner ?? 0) - 0.25) / 0.5); // reads sit low: a bond starts to count at 0.25 and is as close as it gets at 0.75 (the pull rule's own floor and full mark)
  const will = TALK_BREAK_IN.bold * clamp01(s.boldness) + TALK_BREAK_IN.press * press + TALK_BREAK_IN.stake * stake + TALK_BREAK_IN.close * close + jitter;
  return will >= TALK_BREAK_IN.bar;
}

/**
 * ORW-1603 (ORW-1535 slice 2). A houseguest who has broken in on the player's private word may try to take the partner away ("can I borrow her a minute?"): they must be bonded to the partner AND read the talk as a
 * threat to that bond (they fear the player, or do not like them). The partner then decides from their own reads of the two: the stronger bond wins, and a private word in progress weighs a little for staying.
 * Pure: no state, no rng, no I/O; the caller passes keyed jitter from its own side streams. Nothing here is ever shown to the player.
 */
export const TALK_PULL_AWAY = {
  /** Their will to pull must clear this. */
  bar: 0.5,
  bold: 0.25,
  bond: 0.4,
  fear: 0.4,
  /** The mean affinity/trust at which a bond begins to count, and at which it is as close as it gets. */
  bondFloor: 0.25,
  bondFull: 0.75,
  /** The weight of a private talk already under way, for the partner staying. */
  talkWeight: 0.08,
  /** ORW-1603 slice 3: what the player's own words asking the partner to stay weigh (a bounded add to the partner's read of the player; the engine, never the words, sets it). */
  askedToStay: 0.2,
  jitter: 0.08,
} as const;

export interface PullAwaySheet {
  /** How close the one who broke in is to the partner (their own read: mean of affinity and trust), 0..1. */
  bondToPartner: number;
  /** The threat they feel from the player, 0..1. */
  threatFromPlayer: number;
  /** How much they like the player, 0..1. */
  affinityToPlayer: number;
  boldness: number;
}

/** Does the one who broke in try to take the partner away? Needs a bond above the floor AND a worry about the talk; neither alone is enough. */
export function pullsPartnerAway(s: PullAwaySheet, jitter = 0): boolean {
  const bond = clamp01((clamp01(s.bondToPartner) - TALK_PULL_AWAY.bondFloor) / (TALK_PULL_AWAY.bondFull - TALK_PULL_AWAY.bondFloor)); // houseguests' reads of each other sit low: a bond starts at the floor and is as close as it gets at the full mark
  const fear = Math.max(Math.max(0, clamp01(s.threatFromPlayer) - 0.5), Math.max(0, 0.5 - clamp01(s.affinityToPlayer))) * 2;
  if (bond <= 0 || fear <= 0) return false;
  return TALK_PULL_AWAY.bold * clamp01(s.boldness) + TALK_PULL_AWAY.bond * bond + TALK_PULL_AWAY.fear * fear + jitter >= TALK_PULL_AWAY.bar;
}

export interface PartnerChoiceSheet {
  /** The partner's own read of the one who broke in (mean of affinity and trust), 0..1. */
  toPuller: number;
  /** The partner's own read of the player, 0..1. */
  toPlayer: number;
  /** The player asked them, in words, to stay. */
  askedToStay?: boolean;
}

/** Does the partner go with them? The stronger bond decides; the talk under way weighs a little for staying. */
export function partnerGoesWith(s: PartnerChoiceSheet, jitter = 0): boolean {
  return clamp01(s.toPuller) + jitter > clamp01(s.toPlayer) + TALK_PULL_AWAY.talkWeight + (s.askedToStay ? TALK_PULL_AWAY.askedToStay : 0);
}
