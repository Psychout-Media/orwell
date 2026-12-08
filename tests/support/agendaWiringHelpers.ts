import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import type { Agenda } from "../../src/engine/agenda";

/** ORW-1503 (test speed): the helpers of agendaWiring.test.ts and the four agendaWiringSeasons*.test.ts files, split so the played seasons run on separate unit legs. Roles only. */
export type Live = { agendas?: Record<string, Agenda>; winner?: string; evictionOrder: string[]; voteRecord?: unknown; jury?: string[]; finalTwo?: string[]; [k: string]: unknown };
export const liveOf = (s: GameSessionAdapter): Live => s.snapshot().live as unknown as Live;
export const proto = GameSessionAdapter.prototype as unknown as Record<string, unknown>;
/** The season as it was before this change: the three agenda entry points do nothing. */
export function withoutAgendas<T>(fn: () => T): T {
  const keep = { seed: proto.seedAgendas, re: proto.agendaRecheck, mull: proto.mullAgendasOvernight };
  proto.seedAgendas = () => {}; proto.agendaRecheck = () => {}; proto.mullAgendasOvernight = () => {};
  try { return fn(); } finally { proto.seedAgendas = keep.seed; proto.agendaRecheck = keep.re; proto.mullAgendasOvernight = keep.mull; }
}
/** ORW-314: agendas present but their pull on decisions zeroed (the season as it was before decisions read goals). */
export function withPullZeroed<T>(fn: () => T): T {
  // ORW-317: a settled goal also moves mood now (goal mood), so "agendas present but with no effect" zeroes that too.
  const keep = { pull: proto.agendaPullOf, mood: proto.appraiseSettled, hohRead: proto.hohTargetReadOf, evidence: proto.weighEvidenceOvernight, pawn: proto.calledPawn };
  proto.agendaPullOf = () => ({ value: 0 }); proto.appraiseSettled = () => {};
  // ORW-1106: an active find-out goal moves its holder's beliefs overnight (0160), and beliefs feed votes (the belief term): an agenda path to a decision, zeroed too.
  proto.weighEvidenceOvernight = () => {};
  // ORW-1431: the audience reads a stated reason ("pawn, you'll be fine", which only a decider with an agenda gives) as a blindside moment; that moves the public favorite, the fan perk and so threat edges, a few weeks on (a cast whose seed first differed at the week-4 nominations through it). An agenda effect by design, like the said-aloud memory above, so "no effect" zeroes it too.
  proto.calledPawn = () => false;
  // ORW-573 (ORW-633): the voter's knowledge-based read of the HOH's target is part of "decisions read what the houseguest knows", not of the pre-wiring season: pin it to the hidden threat read (same seam as stagedEvictionBallots).
  proto.hohTargetReadOf = function (this: { rel: { edge(a: string, b: string): { threat: number } } }, _v: string, h: string, fn: readonly [string, string]) { return this.rel.edge(h, fn[0]).threat >= this.rel.edge(h, fn[1]).threat ? fn[0] : fn[1]; };
  try { return fn(); } finally { proto.agendaPullOf = keep.pull; proto.appraiseSettled = keep.mood; proto.hohTargetReadOf = keep.hohRead; proto.weighEvidenceOvernight = keep.evidence; proto.calledPawn = keep.pawn; }
}
export const outcome = (l: Live) => JSON.stringify({ winner: l.winner, evictionOrder: l.evictionOrder, jury: l.jury, finalTwo: l.finalTwo, voteRecord: l.voteRecord });
export const strip = (l: Live): string => JSON.stringify({ ...l, agendas: undefined });


