/**
 * ORW-1080 (Ryne 2026-11-26, ruling on ORW-763: build "first impressions that come back"; slice 8.1 of the Theme 8 plan). Everyone sizes the player up when they walk
 * in. That first impression is RECORDED at the meeting (what they took the player for, and where their read of the player stood then). Weeks later it can come back to
 * them: it either held or they had the player wrong. When it comes back it colours how they treat the player (a small settle of their own view, never one that softens a
 * grudge they hold), the narrator may have them bring it up in their own words, and the retrospective shows each first impression beside how it ended.
 *
 * The record never moves. The verdict (held / wrong) is read from how their view of the player has moved SINCE THE MEETING, so it changes only when real events move
 * that view: no roll, no drift, no noise band can flip it. Pure; no draw of its own; engine-only (Vault class); never a number to the player.
 */
import { agendaRoll } from "./agenda";

export const FIRST_RETURN = {
  /** Not before this in-game day: a first impression cannot "come back" in the first week and a half. */
  fromDay: 10,
  /** The day-one lean (trust + affinity) that counts as having taken a warm or cool view of the player. */
  strongLean: 0.35,
  /** The day-one threat lean that counts as having pegged the player as a threat (or, below its negative, as no threat at all). */
  strongThreat: 0.35,
  /** How far their view must have moved back against the first impression, since the meeting, before they had the player WRONG (edge units). */
  wrongBy: 0.08,
  /** The chance one comes back on a given night (one at most). */
  chance: 0.35,
  /** Days the houseguest can be heard to bring it up. */
  voicedDays: 2,
  /** The settle into how they see the player now, on the axis the impression was about. */
  settle: { warmth: { trust: 0.04, affinity: 0.04 }, threat: 0.05 },
  /** Warmth (trust + affinity) above the neutral edge from which a houseguest counts as close to the player: they may tell the player straight. */
  closeBy: 0.2,
} as const;

/** What they took the player for on day one: warm to them, cool on them, a threat, or no threat at all ("gone by week two"). */
export type FirstTook = "warm" | "cool" | "threat" | "overlooked";

/** The record made at the meeting: the impression, and where their read of the player stood then (warmth = trust + affinity; threat). */
export interface FirstImpression { took: FirstTook; warmth: number; threat: number }

export interface FirstReturn { took: FirstTook; held: boolean }

/** The first impression a day-one lean amounts to; null for a houseguest who took no real view. Warmth outranks threat (it is what they act on first). */
export function firstImpressionOf(lean: { trustLean: number; affinityLean: number; threatLean: number }): FirstTook | null {
  const warmth = lean.trustLean + lean.affinityLean;
  if (warmth >= FIRST_RETURN.strongLean) return "warm";
  if (warmth <= -FIRST_RETURN.strongLean) return "cool";
  if (lean.threatLean >= FIRST_RETURN.strongThreat) return "threat";
  if (lean.threatLean <= -FIRST_RETURN.strongThreat) return "overlooked";
  return null;
}

const axisOf = (took: FirstTook): "warmth" | "threat" => (took === "warm" || took === "cool" ? "warmth" : "threat");
/** +1 when the impression leans UP its axis (warm, threat), -1 when it leans down (cool, overlooked). */
const signOf = (took: FirstTook): 1 | -1 => (took === "warm" || took === "threat" ? 1 : -1);

/** How far their view has moved the first impression's way since the meeting (negative: back against it). */
export function firstImpressionMoved(rec: FirstImpression, now: { trust: number; affinity: number; threat: number }): number {
  return signOf(rec.took) * (axisOf(rec.took) === "warmth" ? now.trust + now.affinity - rec.warmth : now.threat - rec.threat);
}

/**
 * Whether the first impression held, read from the movement of their view since the meeting: it HELD while their view stands at least as far the first impression's way
 * as it did then; they had the player WRONG once real events have moved it back against the impression by `wrongBy`. In between it is unsettled: nothing comes back.
 */
export function firstReturnOf(rec: FirstImpression, now: { trust: number; affinity: number; threat: number }, wrongBy: number = FIRST_RETURN.wrongBy): FirstReturn | null {
  const moved = firstImpressionMoved(rec, now);
  if (moved >= 0) return { took: rec.took, held: true };
  if (moved <= -wrongBy) return { took: rec.took, held: false };
  return null;
}

/** The small settle into how they see the player NOW (confirmed, or admitting they were wrong), on the impression's own axis. */
export function firstReturnImpact(r: FirstReturn): { trust?: number; affinity?: number; threat?: number } {
  const dir = signOf(r.took) * (r.held ? 1 : -1); // +1: further up the axis
  const S = FIRST_RETURN.settle;
  return axisOf(r.took) === "warmth" ? { trust: dir * S.warmth.trust, affinity: dir * S.warmth.affinity } : { threat: dir * S.threat };
}

/** Whether the settle would move them TOWARD the player (warmer, or less of a threat): the one kind a grudge they hold blocks. */
export function firstReturnFavours(r: FirstReturn): boolean {
  const i = firstReturnImpact(r);
  return (i.trust ?? 0) > 0 || (i.threat ?? 0) < 0;
}

/** For the retrospective: how the first impression ended (beside the impression itself). */
export function firstImpressionEnding(rec: FirstImpression, now: { trust: number; affinity: number; threat: number }): "held" | "wrong" | "unsettled" {
  const r = firstReturnOf(rec, now);
  return r === null ? "unsettled" : r.held ? "held" : "wrong";
}

/**
 * ORW-1367 (Ryne 2026-12-06): houseguests form first impressions of EACH OTHER too, from their move-in read, and later behaviour confirms or overturns them. Behaviour
 * varies by houseguest: how many people they size up, how much movement it takes before they admit they were wrong, and how readily it comes back to them. All keyed
 * (no shared stream draws). Engine-only (Vault class): it moves what they think of each other and is never handed to the narrator during play.
 */
export const PEER_FIRST = {
  /** The most people one houseguest walks in with a firm view of (some take none). */
  maxKept: 4,
  /** Recorded only while the season is this young: a season already under way has no day-one reads left to record. */
  formByDay: 2,
} as const;

export interface PeerTemperament { keeps: number; wrongBy: number; recall: number }

export function peerTemperament(seed: number, holder: string): PeerTemperament {
  const roll = (salt: string): number => agendaRoll(seed, holder, `peer-temperament:${salt}`);
  return {
    keeps: Math.floor(roll("keeps") * (PEER_FIRST.maxKept + 1)),
    wrongBy: FIRST_RETURN.wrongBy * (0.5 + 1.5 * roll("stubborn")),
    recall: 0.15 + 0.7 * roll("recall"),
  };
}

type Signals = { trust: number; affinity: number; threat: number };

/** One houseguest's firm views at the meeting: the people who struck them hardest (their own keyed taste breaks the sameness), as many as their temperament keeps. `spread` is the move-in scatter, the unit of a lean. */
export function formPeerImpressions(seed: number, holder: string, reads: ({ target: string } & Signals)[], baseline: Signals, spread: number): Record<string, FirstImpression> {
  const struck: { target: string; strength: number; rec: FirstImpression }[] = [];
  for (const r of reads) {
    const lean = { trustLean: (r.trust - baseline.trust) / spread, affinityLean: (r.affinity - baseline.affinity) / spread, threatLean: (r.threat - baseline.threat) / spread };
    const took = firstImpressionOf(lean);
    if (!took) continue;
    const size = Math.abs(axisOf(took) === "warmth" ? lean.trustLean + lean.affinityLean : lean.threatLean);
    struck.push({ target: r.target, strength: size * (0.5 + agendaRoll(seed, holder, `peer-struck:${r.target}`)), rec: { took, warmth: r.trust + r.affinity, threat: r.threat } });
  }
  struck.sort((a, b) => b.strength - a.strength || a.target.localeCompare(b.target));
  return Object.fromEntries(struck.slice(0, peerTemperament(seed, holder).keeps).map((x) => [x.target, x.rec]));
}
