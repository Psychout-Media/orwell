import type { EntityId } from "../domain/ids";
import { claimsOf, evidenceKey, targetsMeTilt, type BeliefClaim, type BeliefStore } from "./beliefStore";
import { REASONS } from "./agendaConstants";
import { CONVICTION } from "./beliefConviction";
import { THREAT_NATURES } from "./gossipBeliefs";

/**
 * Feature 0150 / ORW-330 (theme 2, slice 2) - BELIEFS DRIVE DECISIONS. What a houseguest BELIEVES about someone (that they are targeting
 * them, voted against them, lied to them, or are going after them) pushes their nominations, votes and deal consent, and can form a goal,
 * whether the belief is true or not. Before this slice only one belief kind ("targets me") counted, capped at a small tilt (0.18), while
 * goals count at full strength (Ryne 2026-11-12) - so beliefs were the weaker voice.
 *
 * Q2 SEAM (Ryne's theme 2 question 2, open; recommended answer "yes, full strength, measured and reported, never a gate"):
 * `BELIEF_RULES.strength`. "full" puts a believed grievance on the same scale as a goal (`REASONS.goalWeight`, the goal pull's own
 * scale) and lets it form a revenge goal; "capped" is the behaviour before this slice, byte for byte (the 0.18 targets-me tilt, no
 * belief-formed goals). A different answer is a change here only.
 *
 * Pure rules: no I/O, no rng. ENGINE-ONLY: reads the belief store; nothing here is projected.
 */
export type BeliefStrength = "full" | "capped";
export const BELIEF_RULES: { strength: BeliefStrength } = { strength: "full" };

export const BELIEF_PULL = {
  /** Weeks for a belief's weight to halve (a stale read fades), as for the targets-me tilt. */
  halfLifeWeeks: 4,
  /** How much each kind of believed grievance counts (a lie told to you, or a rumor that someone is after you, a little less than a direct threat or a vote). */
  kindWeight: { "targets-me": 1, "voted-against-me": 1, "lied-to-me": 0.8, "going-after-me": 0.8, /* ORW-546 (0169): a heard rumor that someone is dangerous - a soft pull, below the revenge bar alone */ "rumored-threat": 0.35 } as const,
  /**
   * The goal-forming bar: a believed grievance this strong (weight x confidence, after decay) can become a revenge goal. 0150 used the remembered
   * grudge's bar (0.6); 0153 (slice 3) raised it to 0.75 to keep the agreed week-1 house mix once NPCs tell each other claims (houseMixGuard,
   * ORW-330: bonding 37.4 at 0.6, 41.1 at 0.75, 42.4 at 0.9; reference 44 +-5). One trusted tell (~0.77) still clears it; a doubted one does not.
   */
  revengeBar: 0.75,
};

/**
 * ORW-581 (Fable T1-14): who a houseguest BLAMES when they are told a campaign is after them. The name they settle on comes from their own read, not a flat
 * coin: the more they trust the real owner (against how much they already fear them), the likelier they look past them - to whoever they already read as the
 * biggest threat. At a baseline read the chance of a wrong name is the old flat 0.2.
 */
export const TARGETS_ME_READ = {
  /** The chance of a wrong name at a baseline read of the owner (the old flat value). */
  baseWrong: 0.2,
  /** How far the holder's lean toward the owner (trust minus threat, above the baseline's) moves that chance. */
  trustSpan: 0.5,
  minWrong: 0.05,
  maxWrong: 0.45,
  /** Seeded noise on the threat read when picking who they blame instead (near-equal threats are not a fixed order). */
  blameJitter: 0.15,
} as const;

/**
 * Pure: the houseguest the holder believes is targeting them. `others` are the living houseguests other than the holder and the real owner (the player
 * included: the same rule names them). `roll` supplies the caller's seeded draws (one for the misread, then one per candidate in sorted order).
 */
export function blameForTargeting(
  owner: EntityId, others: readonly EntityId[], read: { trust(id: EntityId): number; threat(id: EntityId): number },
  baseline: { trust: number; threat: number }, roll: () => number,
): EntityId {
  if (others.length === 0) return owner;
  const lean = read.trust(owner) - read.threat(owner) - (baseline.trust - baseline.threat);
  const pWrong = Math.max(TARGETS_ME_READ.minWrong, Math.min(TARGETS_ME_READ.maxWrong, TARGETS_ME_READ.baseWrong + TARGETS_ME_READ.trustSpan * lean));
  if (roll() >= pWrong) return owner;
  let best: EntityId = owner, bestScore = -Infinity;
  for (const id of [...others].sort()) {
    const score = read.threat(id) + TARGETS_ME_READ.blameJitter * roll();
    if (score > bestScore) { best = id; bestScore = score; }
  }
  return best;
}

type GrievanceKind = keyof typeof BELIEF_PULL.kindWeight;

/** The grievance a belief carries against its subject, if any (believed true, not refuted). */
export function grievanceOf(c: BeliefClaim, holder: EntityId): GrievanceKind | undefined {
  if (!c.value || c.refuted) return undefined;
  switch (c.kind) {
    case "targets-me": return c.object === undefined || c.object === holder ? "targets-me" : undefined;
    case "voted-against-me": return "voted-against-me";
    case "lied-to-me": return "lied-to-me";
    case "heard-rumor":
      if (c.nature === "going-after" && c.object === holder) return "going-after-me";
      // ORW-546 (0169): off-screen gossip with a teller (only written under ORWELL_GOSSIP_BELIEFS, so flag-off claims never match) that says its subject is dangerous.
      if (c.origin === "gossip" && c.source !== undefined && c.nature !== undefined && THREAT_NATURES.has(c.nature)) return "rumored-threat";
      return undefined;
    default: return undefined;
  }
}

/**
 * ORW-637: a belief's decision weight from its conviction - in proportion below CONVICTION.asFact (unchanged), then rising on a straight line from there to
 * full at CONVICTION.certain. Continuous: the old jump from asFact straight to full weight is gone.
 */
export function convictionWeight(confidence: number): number {
  const c = Math.max(0, Math.min(1, confidence));
  if (c < CONVICTION.asFact) return c;
  return Math.min(1, CONVICTION.asFact + (1 - CONVICTION.asFact) * (c - CONVICTION.asFact) / (CONVICTION.certain - CONVICTION.asFact));
}

/** One belief's weight now: kind x confidence x decay. */
function weightNow(c: BeliefClaim, kind: GrievanceKind, week: number): number {
  const age = Math.max(0, week - c.week);
  // 0160 (conviction) / ORW-637 (Fable S-6): the weight rises with conviction and is full only near certainty - no cliff at CONVICTION.asFact, so a single
  // broken casual assurance (held at ASSURANCE.brokenClaimConfidence) no longer counts as certain and founds a season-long revenge by itself.
  const conviction = convictionWeight(c.confidence);
  return BELIEF_PULL.kindWeight[kind] * conviction * Math.pow(0.5, age / BELIEF_PULL.halfLifeWeeks);
}

/**
 * How strongly `holder` believes they have a grievance against `subject`, 0..1 (several beliefs stack with diminishing returns). ORW-591 (Fable
 * T2-8): only DISTINCT evidence stacks - one source repeating the same thing is one piece of evidence (`evidenceKey`), counted at its strongest;
 * two different sources, or two separate things the holder saw or deduced, each count.
 */
export function believedGrievance(store: BeliefStore | undefined, holder: EntityId, subject: EntityId, week: number): { strength: number; top?: GrievanceKind } {
  const strongest = new Map<string, number>();
  let top: { kind: GrievanceKind; w: number } | undefined;
  for (const c of claimsOf(store, holder)) {
    if (c.subject !== subject) continue;
    const kind = grievanceOf(c, holder);
    if (!kind) continue;
    const w = weightNow(c, kind, week);
    // ORW-1683: "I hear they are plotting" from five tellers is one grievance, not five: the strongest telling counts.
    const key = kind === "rumored-threat" ? kind : evidenceKey(c);
    strongest.set(key, Math.max(strongest.get(key) ?? 0, w));
    if (!top || w > top.w) top = { kind, w };
  }
  let keep = 1;
  for (const w of strongest.values()) keep *= 1 - Math.min(1, w);
  return top ? { strength: 1 - keep, top: top.kind } : { strength: 0 };
}

/**
 * The push a holder's beliefs give AGAINST `subject` in a decision (nominate, vote to evict, refuse a deal). Full strength: on the goal
 * pull's scale (`REASONS.goalWeight`). Capped: exactly the old targets-me tilt.
 */
export function beliefPull(store: BeliefStore | undefined, holder: EntityId, subject: EntityId, week: number, rules = BELIEF_RULES): number {
  if (rules.strength === "capped") return targetsMeTilt(store, holder, subject, week);
  return REASONS.goalWeight * believedGrievance(store, holder, subject, week).strength;
}

/** The believed grievances strong enough to form a revenge goal (full strength only), strongest first. */
export function believedGrievances(store: BeliefStore | undefined, holder: EntityId, others: readonly EntityId[], week: number, rules = BELIEF_RULES): Array<{ toward: EntityId; strength: number; ref: GrievanceKind }> {
  if (rules.strength !== "full") return [];
  const out: Array<{ toward: EntityId; strength: number; ref: GrievanceKind }> = [];
  for (const toward of others) {
    if (toward === holder) continue;
    const g = believedGrievance(store, holder, toward, week);
    if (g.top && g.strength >= BELIEF_PULL.revengeBar) out.push({ toward, strength: g.strength, ref: g.top });
  }
  return out.sort((a, b) => b.strength - a.strength || a.toward.localeCompare(b.toward));
}

/**
 * ORW-1704: how strongly the holder STILL holds each believed grievance, whatever its strength (`believedGrievances` lists only those at or above the revenge bar, so a belief that has faded to 0.7 is not in it). A revenge goal that
 * formed on a belief is held while this is at or above `revengeLetGo`, not dropped the week the belief dips under the bar. Only the grievances that exist (a top kind) and have some strength left are listed.
 */
export function heldGrievances(store: BeliefStore | undefined, holder: EntityId, others: readonly EntityId[], week: number, rules = BELIEF_RULES): Array<{ toward: EntityId; strength: number }> {
  if (rules.strength !== "full") return [];
  const out: Array<{ toward: EntityId; strength: number }> = [];
  for (const toward of others) {
    if (toward === holder) continue;
    const g = believedGrievance(store, holder, toward, week);
    if (g.top && g.strength > 0) out.push({ toward, strength: g.strength });
  }
  return out.sort((a, b) => b.strength - a.strength || a.toward.localeCompare(b.toward));
}

/** 0163 / ORW-539: how much one witnessed bonding scene between two others raises the bond the decider sees (four scenes = the full floater span). */
export const PERCEIVED_BOND = { perScene: 0.25, /** v2: how much of the read is what they saw (the rest is the true bond: tone and glances a houseguest picks up). */ seenShare: 0.5 } as const;

/**
 * ORW-574 / ORW-596 (Fable audit T1-6; Ryne 11-03: NPCs decide "from their own view... what each NPC believes"): in a PLAYED game a decision reads
 * how someone ELSE feels only as the decider can see it - their own reciprocal read, the public record (archetype, comp wins), the scenes they were in or
 * watched, and the beliefs they hold - never the other houseguest's hidden edge. Engine-only, deterministic, no rng.
 */
export const OWN_VIEW = {
  /** How much of the decider's OWN wariness of someone (above the edge baseline) they assume comes back at them ("a rival I fear fears me"). */
  mirror: 0.5,
  /** The danger the house reads into each PUBLIC comp win (the live comp-won fold is +0.45 before decay and jitter; public reads are rougher). */
  threatPerWin: 0.2,
  /** How far a believed grievance (targets me / voted against me / lied to me / going after me; `believedGrievance`, 0..1) moves the read. */
  grievance: 0.3,
  /** How far a held "they told me they are keeping me" (`assured-me`, x its confidence) raises the read of their trust. */
  assured: 0.15,
  /** A public read of competition strength: how much each public comp win adds (on the (physical + mental) / 2 - 0.5 scale). */
  strengthPerWin: 0.1,
  /** Witnessed social scenes that read as warm (+1) or cold (-1) between two others, by event type (ORW-596: the remainder of the floater/duo read was the hidden bond). A scene type not named reads neutral. */
  sceneValence: { bonding: 1, showmance: 1, alliance: 1, strategy: 1, gossip: 1, conflict: -1, betrayal: -1 } as Readonly<Record<string, number>>,
} as const;

/** ORW-574: what the holder's own beliefs say about how `other` regards them: `against` (a believed grievance, 0..1) and `assured` (an assured-me they hold, by confidence, 0..1). */
export function believedRegard(store: BeliefStore | undefined, holder: EntityId, other: EntityId, week: number): { against: number; assured: number } {
  let assured = 0;
  for (const c of claimsOf(store, holder)) if (c.kind === "assured-me" && c.subject === other && c.value && !c.refuted) assured = Math.max(assured, Math.max(0, Math.min(1, c.confidence)));
  return { against: believedGrievance(store, holder, other, week).strength, assured };
}
