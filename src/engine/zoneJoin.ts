/**
 * ORW-1357: the player's own zone follows the player. PURE decision (no rng, no clock, no room change): given who
 * stands in which zone of the player's room, who the player addressed and who they last talked with, answer which
 * zone moves and how. The adapter applies the answer to the persisted seats; nothing here reads or writes state.
 *
 * Rule 1 (named targets): a lone, free target comes to the player's zone; a target standing in a group makes the player
 * join that zone; an asleep target, or any target while the player is in a locked private talk with someone else, moves
 * nothing and says why. Rule 2 (no target): with someone already in the player's zone nothing moves; else the player
 * goes to the zone of their last conversation partners if they are still in the room, else the fullest zone.
 */
export interface ZoneOccupant { readonly id: string; readonly zone: string; readonly asleep?: boolean }
export interface ZoneJoinInput {
  readonly playerZone: string;
  /** Everyone else in the player's room (houseguests only). */
  readonly occupants: readonly ZoneOccupant[];
  readonly targetIds?: readonly string[];
  /** The player's last conversation partners, most recent scene first; only those still in the room matter. */
  readonly lastPartners?: readonly string[];
  /** The houseguest the player is in a locked private talk with (null when none). */
  readonly privateWith?: string | null;
  /** The room's zones in canonical order (tie-break for "fullest"). */
  readonly zones: readonly string[];
}
export interface ZoneJoinDecision {
  readonly moved: "player" | "houseguest" | "none";
  readonly zone: string;
  /** Houseguests who share the player's zone AFTER the decision. */
  readonly with: string[];
  readonly refused?: "asleep" | "private-talk";
  /** Seats to write (id -> zone); empty when nothing moves. The player is the key `playerId`. */
  readonly seats: ReadonlyArray<{ readonly id: string; readonly zone: string }>;
}

export function decideZoneJoin(input: ZoneJoinInput, playerId: string): ZoneJoinDecision {
  const { occupants, playerZone } = input;
  const withNow = (zone: string, moved: ReadonlySet<string> = new Set()): string[] =>
    occupants.filter((o) => (moved.has(o.id) ? true : o.zone === zone)).map((o) => o.id);
  const none = (refused?: "asleep" | "private-talk"): ZoneJoinDecision => ({ moved: "none", zone: playerZone, with: withNow(playerZone), ...(refused ? { refused } : {}), seats: [] });
  const byId = new Map(occupants.map((o) => [o.id, o] as const));
  const targets = [...new Set(input.targetIds ?? [])].map((id) => byId.get(id)).filter((o): o is ZoneOccupant => !!o);

  if (targets.length > 0) {
    const away = targets.filter((t) => t.zone !== playerZone);
    if (away.length === 0) return none(); // everyone named is already with the player
    if (input.privateWith && away.some((t) => t.id !== input.privateWith)) return none("private-talk");
    const awake = away.filter((t) => !t.asleep);
    if (awake.length === 0) return none("asleep");
    // Walk the named people in order; the first one away decides the move. A lone, free target comes over; a target in a group: the player joins it.
    const first = awake[0]!;
    const groupSize = occupants.filter((o) => o.zone === first.zone).length;
    if (groupSize <= 1) {
      // Everyone named and away who is alone (or not in a group) comes to the player.
      const comers = awake.filter((t) => occupants.filter((o) => o.zone === t.zone).length <= 1);
      const set = new Set(comers.map((c) => c.id));
      return { moved: "houseguest", zone: playerZone, with: withNow(playerZone, set), seats: comers.map((c) => ({ id: c.id, zone: playerZone })) };
    }
    return { moved: "player", zone: first.zone, with: withNow(first.zone), seats: [{ id: playerId, zone: first.zone }] };
  }

  if (occupants.some((o) => o.zone === playerZone)) return none(); // someone is already with the player
  if (occupants.length === 0) return none();
  const partners = (input.lastPartners ?? []).map((id) => byId.get(id)).filter((o): o is ZoneOccupant => !!o);
  let dest: string | undefined = partners[0]?.zone;
  if (dest === undefined) {
    const counts = new Map<string, number>();
    for (const o of occupants) counts.set(o.zone, (counts.get(o.zone) ?? 0) + 1);
    let best = -1;
    for (const z of input.zones) { const c = counts.get(z) ?? 0; if (c > best) { best = c; dest = z; } }
  }
  if (dest === undefined || dest === playerZone) return none();
  return { moved: "player", zone: dest, with: withNow(dest), seats: [{ id: playerId, zone: dest }] };
}
