/**
 * ORW-1293 (TC-3.5): when the player asks about something that matters to the game, the ENGINE decides the answer (honest, softened, cover or a lie) and what it contains, from what that houseguest knows. Two pure,
 * deterministic functions (the caller supplies every roll from its own keyed side stream; no rng handle, no I/O, no Vault):
 *  - `whereaboutsAnswer`: "where did X go?" from the asked houseguest's OWN record of who they saw where (ORW-475), through the sheet-driven tells / dodges / misleads decision (`askAround.ts`). No record: "no idea",
 *    never an invented room.
 *  - `secretAskAnswer`: an ask about a fact. The result carries a fact id ONLY when the holder knows the fact and chose to give it (or slipped); a holder who does not know it gets "no idea" and no id, so the answer can never
 *    carry a secret the holder was never told. It reuses the holder's-choice decision (`disclosure.ts`), so whether they share, spin, lie, slip or hold comes from their sheet, the bond, the risk and the crowd.
 * The narrator is handed only the mode and the content id; it authors every word.
 */
import { askDisposition, type AskSheet } from "./askAround";
import { disclosureDecision, type DisclosureInput } from "./disclosure";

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
