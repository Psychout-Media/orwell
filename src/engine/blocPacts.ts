import type { EntityId } from "../domain/ids";
import { clampGuarded } from "../domain/num";
import { ASSURANCE, assuranceKeepChance } from "./assurances";
import { BLOC } from "./blocs";

/**
 * 0212 / ORW-1340 - THE BLOC VOTE PACT. Allies whose eviction vote is live agree a target out loud; the agreement is a small ledger row (members, the target, the week), never an ally label on a houseguest
 * (ADR 0002: detection stays derived). At the vote each member's keep or break is their OWN keyed roll on a personality-and-stakes pull (the ORW-723 machinery a vote promise uses). A kept pact binds the
 * member's ballot to the target; a broken one leaves the member's own read. Everything here is Vault-class: the row, the roster, the target before the vote, every pull and roll are engine-only.
 * Pure data + deterministic predicates: no I/O, no shared rng (the caller passes keyed draws), no Vault surface. Wiring lives in the adapter behind `ORWELL_BLOC_PACT` (default ON, `=0` off).
 */
export type PactSource = "npc" | "player";
export type PactStatus = "open" | "resolved" | "lapsed";
export type PactVerdict = "kept" | "broken";

export interface BlocPact {
  id: string;
  week: number;
  /** The in-game day it was agreed (absent on a headless read). */
  day?: number;
  /** Who proposed it (an NPC, or the player through the scene recorder). */
  proposer: EntityId;
  /** Everyone who agreed, the proposer included (sorted). Only houseguests with a ballot this week. */
  members: EntityId[];
  /** Who was asked and said no (sorted). A decliner is simply not in the pact. */
  declined: EntityId[];
  /** The nominee the pact votes out. Always one of the two final nominees. */
  target: EntityId;
  /** The other nominee at the time it was agreed. */
  other: EntityId;
  source: PactSource;
  status: PactStatus;
  /** NPC member -> the engine's keep-or-break verdict (decided once, when the pact is agreed, on the member's own keyed roll). The player is never given one. */
  verdicts: Record<string, PactVerdict>;
  /** After the vote: member -> what they actually did (engine truth; the ballots stay sealed everywhere else). */
  outcome?: Record<string, PactVerdict>;
}

export const PACT = {
  /** The acceptance read of a non-proposer: bond to the proposer, own loyalty, and how much more they fear the target than the other nominee. */
  acceptBond: 0.4,
  acceptLoyalty: 0.3,
  acceptLean: 0.3,
  acceptFloor: 0.05,
  acceptCeil: 0.95,
  /** The stakes term of the keep pull: a pact that can carry the vote pulls its members harder, a hopeless one less (+/- this at the extremes). */
  stakesWeight: 0.1,
  /** Self-preservation: the most a member's fear for their own seat takes off the keep pull. */
  selfWeight: 0.2,
} as const;

const clamp = clampGuarded;

export interface PactLedgerJSON { seq: number; items: BlocPact[]; formedWeeks: number[] }

export class PactLedger {
  private items: BlocPact[] = [];
  private seq = 0;
  private formedWeeks: number[] = [];

  add(p: Omit<BlocPact, "id" | "status">): BlocPact {
    const item: BlocPact = { ...p, members: [...p.members].sort(), declined: [...p.declined].sort(), verdicts: { ...p.verdicts }, id: `pact:${++this.seq}`, status: "open" };
    this.items.push(item);
    return item;
  }
  /** The open pacts of a week. */
  openIn(week: number): BlocPact[] { return this.items.filter((x) => x.status === "open" && x.week === week); }
  /** The open pacts of a week that `member` is in. */
  openFor(member: EntityId, week: number): BlocPact[] { return this.openIn(week).filter((x) => x.members.includes(member)); }
  /** The house-level NPC pact pass already ran for this week (idempotent formation). */
  formedIn(week: number): boolean { return this.formedWeeks.includes(week); }
  markFormed(week: number): void { if (!this.formedWeeks.includes(week)) this.formedWeeks.push(week); }
  /** Resolve an OPEN pact once with what each member did; a second resolution is refused. */
  resolve(id: string, outcome: Record<string, PactVerdict>): boolean {
    const p = this.items.find((x) => x.id === id);
    if (!p || p.status !== "open") return false;
    p.status = "resolved";
    p.outcome = { ...outcome };
    return true;
  }
  /** Every open pact of an earlier week lapses (never deleted: the ledger is its own history). */
  lapseBefore(week: number): void { for (const p of this.items) if (p.status === "open" && p.week < week) p.status = "lapsed"; }
  get all(): readonly BlocPact[] { return this.items; }
  toJSON(): PactLedgerJSON { return { seq: this.seq, items: this.items.map(copyPact), formedWeeks: [...this.formedWeeks] }; }
  static fromJSON(j: PactLedgerJSON): PactLedger {
    const l = new PactLedger();
    l.seq = j.seq;
    l.items = j.items.map(copyPact);
    l.formedWeeks = [...(j.formedWeeks ?? [])];
    return l;
  }
}
function copyPact(p: BlocPact): BlocPact {
  return { ...p, members: [...p.members], declined: [...p.declined], verdicts: { ...p.verdicts }, ...(p.outcome ? { outcome: { ...p.outcome } } : {}) };
}

/** The proposer: the group's leader (0172) when they have a ballot, else the member with the strongest summed bond to the others (the id breaks a tie). */
export function pactProposer(eligible: readonly EntityId[], bond: (a: EntityId, b: EntityId) => number, leader?: EntityId): EntityId | undefined {
  if (eligible.length === 0) return undefined;
  if (leader !== undefined && eligible.includes(leader)) return leader;
  let best: EntityId | undefined, bestW = -Infinity;
  for (const m of [...eligible].sort()) {
    const w = eligible.reduce((s, o) => (o === m ? s : s + bond(m, o)), 0);
    if (w > bestW) { bestW = w; best = m; }
  }
  return best;
}

/**
 * The pact's target between the two nominees: a group member on the block is shielded (the target is the other one; both on the block = no pact). Otherwise a Borda count over the members' own reads of
 * the vote (`pickOf`: who each would vote out on their own; with two nominees Borda is one point per member's first pick), the proposer's own pick breaking a tie, then the nominee order. Undefined = no pact.
 */
export function pactTarget(fn: readonly [EntityId, EntityId], group: readonly EntityId[], counted: readonly EntityId[], proposer: EntityId, pickOf: (member: EntityId) => EntityId | undefined): EntityId | undefined {
  const inGroup = fn.filter((n) => group.includes(n));
  if (inGroup.length === 2) return undefined;
  if (inGroup.length === 1) return fn[0] === inGroup[0] ? fn[1] : fn[0];
  let p0 = 0, p1 = 0;
  for (const m of counted) { const p = pickOf(m); if (p === fn[0]) p0++; else if (p === fn[1]) p1++; }
  if (p0 !== p1) return p0 > p1 ? fn[0] : fn[1];
  return pickOf(proposer) === fn[1] ? fn[1] : fn[0];
}

/** How much more a member fears the target than the other nominee, as a 0..1 lean (0.5 = the same). */
export function targetLean(threatTarget: number, threatOther: number): number {
  return clamp(0.5 + (clamp(threatTarget, 0, 1) - clamp(threatOther, 0, 1)), 0, 1);
}

/** The chance a member accepts the proposal: their bond to the proposer, their own loyalty, and their own lean toward the target. Monotone in each. */
export function pactAcceptChance(i: { bondToProposer: number; loyalty: number; lean: number }): number {
  const raw = PACT.acceptBond * clamp(i.bondToProposer, 0, 1) + PACT.acceptLoyalty * clamp(i.loyalty, 0, 1) + PACT.acceptLean * clamp(i.lean, 0, 1);
  return clamp(raw, PACT.acceptFloor, PACT.acceptCeil);
}
/** Accept iff the member's own keyed roll falls under their accept chance. */
export function acceptsPact(i: { bondToProposer: number; loyalty: number; lean: number }, roll: number): boolean { return clamp(roll, 0, 1) < pactAcceptChance(i); }

/**
 * The stakes term: how many ballots the pact holds against the number needed to evict. A pact that can carry the vote alone pulls harder (+stakesWeight); a lone pair in a big house, less (down to -stakesWeight).
 */
export function pactStakes(pactBallots: number, needed: number): number {
  if (needed <= 0) return 0;
  return PACT.stakesWeight * (2 * clamp(pactBallots / needed, 0, 1) - 1);
}

/**
 * Self-preservation (<= 0): a member the HOH is already watching gets cold feet about a pact that goes against whom the HOH wants gone, and the less loyal they are the more it weighs.
 * `hohOnMember` = the HOH's threat read of the member; `hohLean` = the HOH's own lean toward the pact's target (`targetLean`: 0.5 = no preference). No retaliation term: only their own seat.
 */
export function pactSelfPreservation(i: { hohOnMember: number; hohLean: number; loyalty: number }): number {
  const against = clamp(1 - 2 * clamp(i.hohLean, 0, 1), 0, 1);
  return -PACT.selfWeight * clamp(i.hohOnMember, 0, 1) * against * (1 - 0.7 * clamp(i.loyalty, 0, 1));
}

/**
 * The keep pull of ONE member (0..1), on the ORW-723 weights: loyalty, honesty, the member's bond to the pact's other members, and how much they fear the target (the pull a vote promise reads as
 * "calm toward the assured" reads here as "the target is the one I would cut anyway"), plus the stakes term. Monotone up in each. `self` (<= 0) is the self-preservation term.
 */
export function pactPull(i: { loyalty: number; honesty: number; bondToMembers: number; lean: number; stakes: number; self?: number }): number {
  const A = ASSURANCE;
  return clamp(A.pullLoyalty * clamp(i.loyalty, 0, 1) + A.pullHonesty * clamp(i.honesty, 0, 1) + A.pullBond * clamp(i.bondToMembers, 0, 1) + A.pullCalm * clamp(i.lean, 0, 1) + i.stakes + (i.self ?? 0), 0, 1);
}
/** The chance a member keeps the pact: the same logistic a vote promise uses (`assuranceKeepChance`). */
export function pactKeepChance(pull: number): number { return assuranceKeepChance(pull); }

/** The 0043 defection margin: a member whose bond to the OTHER nominee overtakes their weakest bond inside the pact by the margin leaves it quietly (a broken pact, not a rewritten one). */
export function defectsFromPact(bondToOther: number, weakestInside: number): boolean { return bondToOther > weakestInside + BLOC.defectionMargin; }

/** The verdict of one member: a defector breaks; otherwise their own keyed roll under the keep chance keeps. Pure. */
export function pactVerdict(i: { pull: number; roll: number; defects: boolean }): PactVerdict {
  if (i.defects) return "broken";
  return clamp(i.roll, 0, 1) < pactKeepChance(i.pull) ? "kept" : "broken";
}

/** The keyed-roll key of a member's verdict (the spec's `${seed}:bloc-pact:${pactId}:${member}`; the pact id is known before the row is written, so the key is stable across reads). */
export const pactRollKey = (seed: number | string, pactId: string, member: EntityId): string => `${seed}:bloc-pact:${pactId}:${member}`;
export const pactAcceptKey = (seed: number | string, week: number, proposer: EntityId, member: EntityId): string => `${seed}:bloc-pact-accept:${week}:${proposer}:${member}`;

/**
 * Legality is a veto: the nominee a pact member's ballot is BOUND to, or undefined. Never the player (the engine never casts the player's vote), never the HOH (no ballot except a tie), never a nominee
 * (no ballot), only a kept verdict on an open pact of this week whose target is still on the block.
 */
export function pactBindsVote(pacts: readonly BlocPact[], voter: EntityId, fn: readonly [EntityId, EntityId], legal: { player: EntityId; hoh?: EntityId | null; week: number }): EntityId | undefined {
  if (voter === legal.player || voter === legal.hoh || fn.includes(voter)) return undefined;
  const bound = new Set<EntityId>();
  for (const p of pacts) {
    if (p.status !== "open" || p.week !== legal.week || !p.members.includes(voter) || !fn.includes(p.target)) continue;
    if (p.verdicts[voter] === "kept") bound.add(p.target);
  }
  return bound.size === 1 ? [...bound][0] : undefined;
}

/**
 * After the count: what each member did (engine truth) and whether the house can TELL the pact was broken. Ballots are sealed, so the members see only the count: a real break is visible when the target
 * got fewer votes than the pact held, or the target survived the count (the vote went against the pact). A break the count hides (the rest of the house voted the target too) folds nothing; no break never folds. `pool` = the members who could have broken it (every member with a ballot).
 */
export function pactAtCount(p: BlocPact, voteOf: ReadonlyMap<EntityId, EntityId>, votes: Readonly<Record<string, number>>): { outcome: Record<string, PactVerdict>; visibleBreak: boolean; pool: EntityId[] } {
  const outcome: Record<string, PactVerdict> = {};
  const pool: EntityId[] = [];
  for (const m of p.members) {
    const v = voteOf.get(m);
    if (v === undefined) continue;
    pool.push(m);
    outcome[m] = v === p.target ? "kept" : "broken";
  }
  const forTarget = votes[p.target] ?? 0;
  const broke = pool.some((m) => outcome[m] === "broken");
  const visibleBreak = broke && (forTarget < pool.length || forTarget < (votes[p.other] ?? 0));
  return { outcome, visibleBreak, pool: pool.sort() };
}

/** At the week roll: an open pact of an earlier week lapses (no-op when the ledger was never created, i.e. the flag is off). Mutates `s.blocPacts` in place. */
export function lapsePactsAtRoll(s: { week: number; blocPacts?: PactLedgerJSON }): void {
  if (!s.blocPacts) return;
  const l = PactLedger.fromJSON(s.blocPacts);
  l.lapseBefore(s.week);
  s.blocPacts = l.toJSON();
}
