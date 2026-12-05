/**
 * ORW-1261 (TC-0.2): ADR 0023 principle 5 replaces the 11-28 ruling below ("never moved away mid-talk"): a houseguest the player is talking to can be pulled away, always with a visible exit and a reason the player sees. That agrees with P4c (sleepConstants: houseguests can interrupt mid-conversation). Until the pull-away is built (TC-2.6) this tether still holds the engine's own movement.
 * ORW-1159 (Ryne 2026-11-28: "Valerie asked a question, and within the next message she walked out to a different room and wasn't there to hear the answer"): a houseguest who is IN a conversation with the player is
 * tethered to the player's room, so the engine's own movement (the presence tick, wander, intent, routines) never takes them out of it mid-talk. Pure: marks, expiry, and the one decision; the adapter owns the marks.
 * A tether always expires by itself, in player replies and in game hours, so nobody is stuck in a room.
 */
export const CONVERSATION_TETHER = {
  /** A mark stands for this many player replies after the one it was made in (the last three replies), then the talk has lulled. ORW-1164: 3, from 2. Measured on 120 seeded talks (clock off): with no tether 41.7% walk out while the player keeps talking to them; any tether of 1+ takes that to 0%. When the player turns to someone else for 2 replies and comes back, a 2-reply tether lets 9.2% walk out (11.7% after 3), a 3-reply tether 0% (3.3% after 3). The cost of the third reply is 0.5 replies of staying put after a talk really ends (mean replies until they leave: 6.6 -> 7.1). */
  replies: 3,
  /** ... and never longer than this many in-game hours (a clock-less game counts replies only). */
  maxHours: 3,
} as const;

export interface TetherMark {
  /** The player-message counter the mark was made on. */
  turn: number;
  /** The absolute in-game hour it was made at, when the clock runs. */
  hour?: number;
}

/** Is the mark still holding? Bounded by replies and (when the clock runs) by game hours. */
export function tetherHolds(mark: TetherMark | undefined, turnNow: number, hourNow: number | undefined): boolean {
  if (!mark) return false;
  if (turnNow - mark.turn > CONVERSATION_TETHER.replies) return false;
  if (mark.hour !== undefined && hourNow !== undefined && hourNow - mark.hour > CONVERSATION_TETHER.maxHours) return false;
  return true;
}
