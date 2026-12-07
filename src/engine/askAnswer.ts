/**
 * ORW-1293 (TC-3.5): when the player asks about something that matters to the game, the ENGINE decides the answer (honest, softened, cover or a lie) and what it contains, from what that houseguest knows. Two pure,
 * deterministic functions (the caller supplies every roll from its own keyed side stream; no rng handle, no I/O, no Vault):
 *  - `whereaboutsAnswer`: "where did X go?" from the asked houseguest's OWN record of who they saw where (ORW-475), through the sheet-driven tells / dodges / misleads decision (`askAround.ts`). No record: "no idea",
 *    never an invented room.
 *  - `secretAskAnswer`: an ask about a fact. The result carries a fact id ONLY when the holder knows the fact and chose to give it (or slipped); a holder who does not know it gets "no idea" and no id, so the answer can never
 *    carry a secret the holder was never told. It reuses the holder's-choice decision (`disclosure.ts`), so whether they share, spin, lie, slip or hold comes from their sheet, the bond, the risk and the crowd.
 * Two more cover what the houseguest holds about THEMSELVES: `voteAskAnswer` (the ballot they mean to cast) and `feelingAskAnswer` (how they stand with someone), and `saidSentence` words a claim they were told.
 * The narrator is handed only the mode and the content; it authors every word. A lie is shaped exactly like the honest answer it imitates, and no number ever leaves these functions.
 */
import { askDisposition, type AskSheet } from "./askAround";
import { disclosureDecision, type DisclosureInput } from "./disclosure";
import type { SpokenClaimKind } from "./spokenClaims";
import { clamp01 } from "../domain/num";

export type AskMode = "honest" | "softened" | "cover" | "lie";

export interface Sighting<R extends string = string> { room: R; heading?: boolean }

export interface WhereaboutsInput<R extends string = string> {
  /** The asked houseguest's own last-known sighting of the subject; absent = they saw nothing. */
  sighting?: Sighting<R>;
  sheet: AskSheet;
  /** Seeded roll in [0,1) for the disposition (`askRoll`). */
  roll: number;
  /** Rooms a misleading answer may name (the caller removes the true room, the sighted room and the asker's own room). */
  misleadRooms: readonly R[];
  /** Seeded roll in [0,1) that picks among `misleadRooms`. */
  roomRoll: number;
}

export type WhereaboutsAnswer<R extends string = string> =
  | { kind: "no-idea"; mode: "honest" }
  | { kind: "room"; mode: "honest"; room: R; heading: boolean }
  | { kind: "room"; mode: "lie"; room: R; heading: boolean; flagged: true }
  | { kind: "dodge"; mode: "cover" };

export function whereaboutsAnswer<R extends string>(i: WhereaboutsInput<R>): WhereaboutsAnswer<R> {
  if (!i.sighting) return { kind: "no-idea", mode: "honest" };
  const outcome = askDisposition(i.sheet, i.roll);
  if (outcome === "dodges") return { kind: "dodge", mode: "cover" };
  const heading = i.sighting.heading === true;
  if (outcome === "misleads") {
    const pool = i.misleadRooms;
    const room = pool.length > 0 ? pool[(Math.max(0, Math.min(0.999999, i.roomRoll)) * pool.length) | 0]! : i.sighting.room;
    return { kind: "room", mode: "lie", room, heading, flagged: true };
  }
  return { kind: "room", mode: "honest", room: i.sighting.room, heading };
}

export interface SecretAskInput {
  factId: string;
  /** The fact ids this houseguest actually holds (witnessed or was told). */
  holds: ReadonlySet<string>;
  /** The holder's-choice inputs (`disclosure.ts`), with the caller's one seeded `roll`. */
  disclosure: DisclosureInput;
}

export type SecretAskAnswer =
  | { kind: "no-idea"; mode: "honest" }
  | { kind: "gives"; mode: "honest" | "softened" | "lie"; factId: string; slipped: boolean }
  | { kind: "withholds"; mode: "cover" };

export function secretAskAnswer(i: SecretAskInput): SecretAskAnswer {
  if (!i.holds.has(i.factId)) return { kind: "no-idea", mode: "honest" };
  const d = disclosureDecision(i.disclosure);
  if (d.decision === "hold") return { kind: "withholds", mode: "cover" };
  if (d.decision === "slip") return { kind: "gives", mode: "honest", factId: i.factId, slipped: true };
  const mode = d.spin === "lie" ? "lie" : d.spin === "spun" ? "softened" : "honest";
  return { kind: "gives", mode, factId: i.factId, slipped: false };
}

/** What a houseguest's sheet and bond bring to a question about their own intent or feelings. */
export interface OwnAskSheet {
  /** 0..1, from the archetype and strategy style. */
  candor: number;
  /** 0..1, how readily their archetype misleads. */
  cunning: number;
  /** Their trust in the player, 0..1 (hidden edge). */
  trustInPlayer: number;
  /** Awake others in earshot besides the two of them. */
  audience: number;
  /** One seeded roll in [0,1). */
  roll: number;
}

export const OWN_ASK = {
  /** The chance of coming out with it: a floor, plus candor, plus trust above (or below) where strangers start. */
  tellFloor: 0.2, tellCandor: 0.4, tellTrust: 0.8, tellTrustFrom: 0.25, tellMax: 0.9,
  /** Each extra person in earshot lowers it by this, floored. */
  audiencePenalty: 0.12, audienceFloor: 0.4,
  /** Of what is not told straight: the share that is a lie. */
  lieFloor: 0.1, lieCunning: 0.8, lieCandor: 0.4, lieMax: 0.8,
  /** Candor plus trust below this: a straight answer still comes hedged. */
  hedgeBelow: 0.9,
} as const;

function ownOdds(s: OwnAskSheet, cost: number): { tell: number; lie: number } {
  const crowd = Math.max(OWN_ASK.audienceFloor, 1 - OWN_ASK.audiencePenalty * Math.max(0, s.audience));
  const open = OWN_ASK.tellFloor + OWN_ASK.tellCandor * clamp01(s.candor) + OWN_ASK.tellTrust * (clamp01(s.trustInPlayer) - OWN_ASK.tellTrustFrom);
  const tell = Math.max(0, Math.min(OWN_ASK.tellMax, open)) * crowd * (1 - clamp01(cost));
  const lie = (1 - tell) * Math.max(0, Math.min(OWN_ASK.lieMax, OWN_ASK.lieFloor + OWN_ASK.lieCunning * clamp01(s.cunning) - OWN_ASK.lieCandor * clamp01(s.candor)));
  return { tell, lie };
}
const hedges = (s: OwnAskSheet): boolean => clamp01(s.candor) + clamp01(s.trustInPlayer) < OWN_ASK.hedgeBelow;

export type VoteAskAnswer<I extends string = string> =
  | { kind: "names"; mode: "honest" | "softened" | "lie"; evict: I; leaning: boolean }
  | { kind: "dodge"; mode: "cover" };

/** "Who are you voting for?": `intent` is the ballot they mean to cast now, `other` the second nominee (all a lie can name). */
export function voteAskAnswer<I extends string>(i: OwnAskSheet & { intent: I; other: I }): VoteAskAnswer<I> {
  const { tell, lie } = ownOdds(i, 0);
  const leaning = hedges(i);
  if (i.roll < tell) return { kind: "names", mode: leaning ? "softened" : "honest", evict: i.intent, leaning };
  if (i.roll < tell + lie) return { kind: "names", mode: "lie", evict: i.other, leaning };
  return { kind: "dodge", mode: "cover" };
}

export type FeelingWord = "close" | "like" | "unsure" | "wary" | "dislike";

/** The one word a houseguest's own hidden read of someone comes to. Words only: no number crosses. Strangers start at trust and affinity 0.25, threat 0.1. */
export function feelingWordOf(e: { trust: number; affinity: number; threat: number }): FeelingWord {
  if (e.affinity <= 0.12) return "dislike";
  if (e.threat >= 0.45 || e.trust <= 0.12) return "wary";
  if (e.affinity >= 0.55 && e.trust >= 0.45) return "close";
  if (e.affinity >= 0.4) return "like";
  return "unsure";
}

export type FeelingAskAnswer =
  | { kind: "says"; mode: "honest" | "softened" | "lie"; word: FeelingWord; hedged: boolean }
  | { kind: "dodge"; mode: "cover" };

/** The cover story for each feeling: bad blood is dressed up, a close bond is played down. */
const FEELING_LIE: Record<FeelingWord, FeelingWord> = { close: "unsure", like: "unsure", unsure: "like", wary: "like", dislike: "like" };

/** "How do you feel about them?" (or about the player). Saying something bad out loud costs more, most of all to the person's face. */
export function feelingAskAnswer(i: OwnAskSheet & { truth: FeelingWord; aboutPlayer: boolean }): FeelingAskAnswer {
  const bad = i.truth === "wary" || i.truth === "dislike";
  const cost = bad ? (i.aboutPlayer ? 0.5 : 0.2) * (1 - 0.6 * clamp01(i.candor)) : 0;
  const { tell, lie } = ownOdds(i, cost);
  const hedged = hedges(i);
  if (i.roll < tell) return { kind: "says", mode: hedged ? "softened" : "honest", word: i.truth, hedged };
  if (i.roll < tell + lie) return { kind: "says", mode: "lie", word: FEELING_LIE[i.truth], hedged };
  return { kind: "dodge", mode: "cover" };
}

/** A feeling word as words about `name`. */
export const FEELING_PHRASES: Record<FeelingWord, (name: string) => string> = {
  close: (n) => `they are close with ${n}`,
  like: (n) => `they like ${n}`,
  unsure: (n) => `they have no strong read on ${n} yet`,
  wary: (n) => `they are wary of ${n}`,
  dislike: (n) => `they do not get on with ${n}`,
};

/** A claim a houseguest was told, as plain words with the names already filled in (`listener` is the one who was told). */
export function saidSentence(c: { kind: SpokenClaimKind; subject: string; object?: string; listener: string; label?: string }): string {
  switch (c.kind) {
    case "targets-you": return `${c.subject} is targeting ${c.listener}`;
    case "voted-to-evict-you": return `${c.subject} voted to evict ${c.listener}`;
    case "final-two-with": return `${c.subject} has a final two with ${c.object}`;
    case "going-after": return `${c.subject} is going after ${c.object}`;
    case "talking-about": return `${c.subject} has been talking about ${c.object} behind their back`;
    case "lying-about": return `${c.subject} is lying to ${c.object ?? c.listener}`;
    case "voted-against": return `${c.subject} voted to evict ${c.object}`;
    case "voted-to-keep": return `${c.subject} voted to keep ${c.object}`;
    case "has-reputation": return `people see ${c.subject} as the ${c.label}`;
  }
}
