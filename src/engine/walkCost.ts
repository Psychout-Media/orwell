import { roomsBetween, type Room } from "../domain/house";
import { WALK_MINUTES_PER_ROOM } from "./sleepConstants";

/** ORW-1280: the game minutes a walk takes: `WALK_MINUTES_PER_ROOM` for every room entered on the shortest way (the destination included). The same for the player and for a houseguest. Pure, no rng. */
export function walkMinutes(from: Room, to: Room): number {
  return from === to ? 0 : (roomsBetween(from, to).length + 1) * WALK_MINUTES_PER_ROOM;
}
