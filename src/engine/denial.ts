import { evidenceKey, type BeliefClaim, type ClaimKind } from "./beliefStore";
import { clamp01 } from "../domain/num";

/**
 * ORW-1699 (the gap in ORW-779): the player can CLEAR THEIR NAME. When the player denies or explains a claim about themselves to a houseguest who holds it, the reading hands the engine a denial aimed at that
 * holder. The engine weighs it, never the model: the holder's trust in the player against their trust in the source of the claim, and how sure they already are of it (the conviction).
 *   - persuaded: the conviction falls (by more the clearer the margin), and below `refuteBelow` the holder lets the claim go (it is refuted);
 *   - unmoved: the holder already trusted the source about as much as the player; nothing moves;
 *   - backfires ("protesting too much"): a holder who distrusts the player and is already fairly sure hears the denial as more of the same, and is a little surer;
 *   - sees through it: the claim was TRUE and the holder is sure of it, so the denial is a lie they catch (the existing lie-catching cost applies).
 * A holder who is persuaded may pass the denial on, as a retelling that weakens the same claim in others who trust that holder. Pure; no rng here (the caller keys its own rolls). Engine-only: never projected.
 */
export const DENIAL = {
  /** The margin (trust in the player minus trust in the source, less a share of the conviction) a holder needs to be persuaded. */
  persuade: 0.05,
  /** How much of the holder's conviction (above or below one half) stiffens them against the denial. */
  convictionWeight: 0.5,
  /** The conviction taken off per point of margin, at most `maxRelief`. */
  relief: 1.2,
  maxRelief: 0.5,
  /** A conviction below this after a persuasion is a claim let go (refuted). */
  refuteBelow: 0.25,
  /** The holder's trust in the player under this, with a conviction above `backfireFrom`, reads the denial as protesting too much. */
  distrust: 0.35,
  backfireFrom: 0.5,
  backfire: 0.08,
  /** A TRUE claim the holder is this sure of is seen through. */
  seesThrough: 0.7,
  /** The share of a persuaded holder's relief that reaches someone who trusts them fully; the chance they pass it on at all (times that trust) is `passOn`. */
  passRelief: 0.5,
  passOn: 0.6,
  /** Only an onlooker who trusts the persuaded holder at least this much is moved by the retelling. */
  passTrust: 0.45,
  /** ORW-1705: a denial said AGAIN to the same holder about the same claim in the same week is not weighed; it reads as protesting too much and costs this much of the holder's trust in the player. */
  repeatCost: 0.04,
} as const;

export type DenialOutcome = "persuaded" | "unmoved" | "backfires" | "sees-through";
export interface DenialWeigh { outcome: DenialOutcome; /** the conviction after the denial (0..1) */ confidence: number; /** the holder let the claim go */ refuted: boolean; /** the persuasion margin (0 when not persuaded), for the retelling */ margin: number }

export function weighDenial(i: { trustInPlayer: number; trustInSource: number; conviction: number; claimTrue: boolean }): DenialWeigh {
  const conviction = clamp01(i.conviction);
  if (i.claimTrue && conviction >= DENIAL.seesThrough) return { outcome: "sees-through", confidence: conviction, refuted: false, margin: 0 };
  const margin = i.trustInPlayer - i.trustInSource - DENIAL.convictionWeight * (conviction - 0.5);
  if (margin > DENIAL.persuade) {
    const confidence = clamp01(conviction - Math.min(DENIAL.maxRelief, DENIAL.relief * margin));
    return { outcome: "persuaded", confidence, refuted: confidence < DENIAL.refuteBelow, margin };
  }
  if (i.trustInPlayer < DENIAL.distrust && conviction > DENIAL.backfireFrom) return { outcome: "backfires", confidence: clamp01(conviction + DENIAL.backfire), refuted: false, margin: 0 };
  return { outcome: "unmoved", confidence: conviction, refuted: false, margin: 0 };
}

/** The claim kinds a houseguest can hold about the player that a denial can answer. */
export const DENIABLE_KINDS: readonly ClaimKind[] = ["targets-me", "voted-against-me", "lied-to-me", "heard-rumor"];
/** What the player says they are denying, in the closed claim words, to the belief kinds it answers (none given = any of them). */
export function deniedKinds(said: string | undefined): readonly ClaimKind[] {
  switch (said) {
    case "going-after": case "targets-you": return ["targets-me"];
    case "voted-against": case "voted-to-evict-you": return ["voted-against-me"];
    case "lying-about": return ["lied-to-me"];
    case "talking-about": return ["heard-rumor"];
    default: return DENIABLE_KINDS;
  }
}

/** The one live belief a holder has about the player that the denial answers: the surest, ties to the earliest. Undefined when there is nothing to deny. */
export function beliefToDeny(beliefs: readonly BeliefClaim[] | undefined, player: string, said: string | undefined): BeliefClaim | undefined {
  const kinds = deniedKinds(said);
  let best: BeliefClaim | undefined;
  for (const b of beliefs ?? []) {
    if (b.subject !== player || !b.value || b.refuted || !kinds.includes(b.kind)) continue;
    if (!best || b.confidence > best.confidence) best = b;
  }
  return best;
}

/**
 * ORW-1705 / ORW-1706 (VAULT-CLASS, engine-only, persisted, append-only): one denial per (holder, claim) per week. `lie` marks a denial of a claim that was TRUE and still moved the holder: the player's own lie, kept on
 * the record so it can be caught. Absent until one is made.
 */
export interface DenialAct {
  holder: string; claimId: string; week: number; lie?: true;
  /** ORW-1707: what a lie denied (the claim kind about the player, and who it named when it named one), and how much evidence the holder held for it then (`denialEvidence`). Engine-only, like the act. */
  kind?: string; object?: string; seen?: number;
  /** ORW-1707: the holder has since learned the truth and caught the lie (paid once). */
  caught?: true;
}
export function denialDone(acts: readonly DenialAct[] | undefined, holder: string, claimId: string, week: number): boolean {
  return (acts ?? []).some((a) => a.holder === holder && a.claimId === claimId && a.week === week);
}
/** Non-degradation: every denial in `earlier` is still in `later` (a denial once made is never lost), a lie stays a lie, and a caught lie stays caught (it is paid for once). */
export function denialsSuperset(later: readonly DenialAct[] | undefined, earlier: readonly DenialAct[] | undefined): boolean {
  if (!earlier || earlier.length === 0) return true;
  const have = new Map((later ?? []).map((a) => [`${a.holder}|${a.claimId}|${a.week}`, a] as const));
  return earlier.every((a) => {
    const now = have.get(`${a.holder}|${a.claimId}|${a.week}`);
    return now !== undefined && (!a.lie || now.lie === true) && (!a.caught || now.caught === true);
  });
}

/**
 * ORW-1707: how much evidence a holder has that the player did what a denied claim says: every distinct piece of it (`evidenceKey`: a repeat from one source counts once; a refuted
 * one still counts as evidence ever held) and the surest confidence among the pieces the holder still stands behind. A rumour is matched on who it names.
 */
export function denialEvidence(beliefs: readonly BeliefClaim[] | undefined, player: string, kind: string, object?: string): { pieces: number; standing: number } {
  const keys = new Set<string>();
  let standing = 0;
  for (const b of beliefs ?? []) {
    if (b.subject !== player || !b.value || b.kind !== kind) continue;
    if (kind === "heard-rumor" && (b.object ?? "") !== (object ?? "")) continue;
    keys.add(evidenceKey(b)); // ORW-591: one source saying it again is one piece of evidence, a second source is another
    if (!b.refuted) standing = Math.max(standing, b.confidence);
  }
  return { pieces: keys.size, standing };
}

/**
 * ORW-1707: the confidence with which a holder has now caught a denial lie, or undefined. A lie is caught when the holder holds MORE evidence for what was denied than when they were told it was not so, and still
 * stands behind some of it: a witness, a vault reveal, another houseguest's telling. The same source saying it again is not more evidence. A denial made before the count was kept (no `seen`) is never caught.
 */
export function denialLieCaught(act: DenialAct, beliefs: readonly BeliefClaim[] | undefined, player: string): number | undefined {
  if (act.lie !== true || act.caught === true || act.kind === undefined || act.seen === undefined) return undefined;
  const now = denialEvidence(beliefs, player, act.kind, act.object);
  return now.pieces > act.seen && now.standing > 0 ? now.standing : undefined;
}
