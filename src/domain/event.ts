import type { EntityId } from "./ids";
import { PLAYER } from "./ids";

export type { EntityId } from "./ids";

/** Open string union — concrete event kinds grow with later features. */
export type EventType =
  | "conversation"
  | "confessional"
  | "competition"
  | "surfacing"
  | "house-event"
  | (string & {});

/**
 * The single interaction record. Visibility is PER-EVENT METADATA — a witness
 * set plus a hidden flag — not a function of which store the event lives in.
 */
export interface GameEvent {
  id: string;
  ts: number;
  type: EventType;
  initiator: EntityId;
  /** Who was present. The player is visible-state iff they are in this set. */
  witnessSet: readonly EntityId[];
  /** Off-screen flag. Invariant: an event the player witnessed is NEVER hidden. */
  hidden: boolean;
  content: string;
  /** ORW-609: the `kind` a recorded player scene was filed under (bonding / conflict / alliance ...). ENGINE-ONLY (the bond record reads it); never projected. Absent on every other event. */
  interactionKind?: string;
  /** ORW-833: who TOOK PART in a recorded player scene (the player, the initiator and the named partners), as against the room's bystanders who also heard it. ENGINE-ONLY; never projected. Absent on every other event. */
  sceneParties?: readonly EntityId[];
  /** ORW-745: one knock-out round of a competition (the crown is its own beat), so a ceremony catch-up can leave the rounds out. Never projected. Absent on every other event. */
  compRound?: true;
  /** ORW-1611 (ORW-48): a chore feud's step: `recur` = a pair back on its sore point, `blowup` = the time it was heard through the house. ENGINE-ONLY (the what-fired report counts it); never projected. Absent on every other event. */
  feud?: "recur" | "blowup";
  /** ORW-821 slice 4: a house-life scene a spent houseguest chose as easy company at night (the wind-down). ENGINE-ONLY (the what-fired report counts it as `night-wind-down`); never projected. Absent on every other event. */
  windDown?: true;
  /** Content before any hidden-element / player-subject / scheme-target enrichment. Nothing player-facing reads it. */
  baseContent?: string;
  /**
   * A houseguest's hidden element surfaced in this scene (B50's rare-reveal loop). STRUCTURAL —
   * the production richness gate (B54) counts reveals from the store instead of parsing content.
   */
  reveal?: boolean;
  /**
   * ORW-315 (ORW-253 slice 3): an hour-by-hour house-life scene's structured record - the action kind, where, the manner, and whether what
   * was said was TRUE (false = the speaker said something it knew was untrue: the hook for themes 2 and 4). ENGINE-ONLY (Vault class):
   * it rides hidden events, never a projection.
   */
  houseLife?: { /** ORW-1078: the one confronted turned it aside, and how (engine-only enum keys) */ dodge?: { approach: string; openness: string; pushesBack: boolean }; /** ORW-620: a late-night talk among the awake few (engine-only, never projected) */ nightOwl?: boolean; action: string; place: string; manner: string; truthful: boolean; about?: string; /** ORW-337: the PUBLIC name of the house ritual this scene was, when it was one */ ritual?: string; /** the stretch (one hour of house life) it belongs to */ stretch: number; /** ORW-473: the absolute in-game hour it happened (days elapsed * 24 + clock hour); absent when the clock was off */ at?: number;
    /** ORW-539: the houseguests (not taking part) who were in that room when it happened and so could SEE it. Engine-only; never projected. Absent = nobody / an older save. */ seenBy?: string[]; /** ORW-566 (spec 0183): the key of the private pair habit this scene was (a debrief at the pair's own spot). Engine-only; never projected. */ habit?: string };
}

export type Visibility = "VISIBLE" | "HIDDEN";

/** Visibility is DERIVED from the witness set, never from the storage location. */
export function classify(event: GameEvent, entity: EntityId): Visibility {
  return event.witnessSet.includes(entity) ? "VISIBLE" : "HIDDEN";
}

export function isVisibleTo(event: GameEvent, entity: EntityId): boolean {
  return classify(event, entity) === "VISIBLE";
}

/**
 * Enforces the core visibility invariant: the `hidden` flag is a function of the
 * witness set relative to the player (the audience). A player-witnessed event is
 * NEVER hidden (the regression guard for the past mislabeling bug), and an event
 * the player did not witness is always hidden until surfaced. Stores call this on
 * write so a mislabeled event cannot be persisted.
 */
export function validateEvent(event: GameEvent): void {
  const playerWitnessed = event.witnessSet.includes(PLAYER);
  if (playerWitnessed && event.hidden) {
    throw new Error(`Invariant violation: a player-witnessed event must not be hidden (${event.id})`);
  }
  if (!playerWitnessed && !event.hidden) {
    throw new Error(`Invariant violation: an unwitnessed event must be hidden (${event.id})`);
  }
}

/**
 * ORW-833: the KIND of scene an event is. An off-screen scene is filed under its kind as its `type` (bonding, conflict, ...); a recorded player scene is filed as a
 * `conversation` with the same kind in `interactionKind`. Readers that judge scenes by kind use this so the player's scenes count under the same rule as NPC pairs'.
 */
export function sceneKindOf(e: { type: string; interactionKind?: string }): string {
  return e.type === "conversation" && e.interactionKind ? e.interactionKind : e.type;
}

/**
 * ORW-833: the people IN a scene and the people who only WATCHED it, read the same way for every scene. An off-screen scene keeps its people in `witnessSet` and its
 * onlookers in `houseLife.seenBy`; a recorded player scene keeps everyone who heard it in `witnessSet` (ORW-1226/TC-5.6) and its people in `sceneParties`, so the rest
 * of its witness set are its onlookers. An event without `sceneParties` reads exactly as before.
 */
export function scenePeople(e: { witnessSet: readonly EntityId[]; sceneParties?: readonly EntityId[] }): readonly EntityId[] {
  return e.sceneParties ?? e.witnessSet;
}
export function sceneOnlookers(e: { witnessSet: readonly EntityId[]; sceneParties?: readonly EntityId[]; houseLife?: { seenBy?: readonly EntityId[] } }): readonly EntityId[] {
  const seen = e.houseLife?.seenBy ?? [];
  if (!e.sceneParties) return seen;
  const parties = new Set(e.sceneParties);
  return [...seen, ...e.witnessSet.filter((id) => !parties.has(id) && !seen.includes(id))];
}
