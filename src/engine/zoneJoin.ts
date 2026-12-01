/**
 * ORW-1357 (determination, version 2): the player's own zone follows what the player DID, inside their room. PURE decision (no rng, no clock, no room change): given what the player did
 * (`approach`, `callOver`, `addressed`) and who stands in which zone, answer which zone moves. The adapter applies the answer to the persisted seats. The first rule that applies decides;
 * the player is never moved away from an awake houseguest in their own zone except by rule A.
 *  A. The player says they go over to X (same room): the player moves to X's zone; refused (nothing moves) if X is asleep or in a locked private talk.
 *  B. The player addresses X at the start of the message or calls X over by a closed first-person form (the address is evaluated first) (X awake, another zone, not locked): with an awake houseguest already with the player, X comes; with nobody with the player and X in a
 *     group, the player joins X's zone; both alone: X comes. With several named, the first decides.
 *  C. A name merely mentioned moves nobody (the caller passes none of the three).
 *  D. Nothing addressed and no awake houseguest in the player's zone: the player joins the zone of their last conversation partners (awake, in the room), else the fullest zone of awake houseguests.
 */
export interface ZoneOccupant { readonly id: string; readonly zone: string; readonly asleep?: boolean }
export interface ZoneJoinInput {
  readonly playerZone: string;
  /** Everyone else in the player's room (houseguests only). */
  readonly occupants: readonly ZoneOccupant[];
  /** What the player did: the houseguest they say they walk over to. */
  readonly approach?: string;
  /** The houseguests the player calls over, in the order they were named. */
  readonly callOver?: readonly string[];
  /** The houseguest the message is addressed to (the name at its very start). */
  readonly addressed?: string;
  /** The player's last conversation partners, most recent scene first. */
  readonly lastPartners?: readonly string[];
  /** The houseguest the player is in a locked private talk with (null when none). */
  readonly privateWith?: string | null;
  /** The room's zones in canonical order (tie-break for "fullest"). */
  readonly zones: readonly string[];
}
export type ZoneJoinRefusal = "asleep" | "private-talk";
export interface ZoneJoinDecision {
  readonly moved: "player" | "houseguest" | "none";
  readonly zone: string;
  /** Houseguests who share the player's zone AFTER the decision. */
  readonly with: string[];
  readonly refused?: ZoneJoinRefusal;
  /** The houseguest the move (or refusal) is about: who came, whose group the player joined, who is asleep or in a private talk. */
  readonly who?: string;
  /** For a move of the player: toward a group, toward one person, or by rule D (the player said nothing about walking: they drift to where the others are). */
  readonly how?: "group" | "one" | "drift";
  /** Seats to write (id -> zone); empty when nothing moves. */
  readonly seats: ReadonlyArray<{ readonly id: string; readonly zone: string }>;
}

export function decideZoneJoin(input: ZoneJoinInput, playerId: string): ZoneJoinDecision {
  const { occupants, playerZone } = input;
  const byId = new Map(occupants.map((o) => [o.id, o] as const));
  const awakeWith = occupants.filter((o) => o.zone === playerZone && !o.asleep);
  const withAt = (zone: string, comer?: string): string[] => occupants.filter((o) => o.zone === zone || o.id === comer).map((o) => o.id);
  const none = (refused?: ZoneJoinRefusal, who?: string): ZoneJoinDecision => ({ moved: "none", zone: playerZone, with: withAt(playerZone), ...(refused ? { refused } : {}), ...(who ? { who } : {}), seats: [] });
  const playerGoes = (x: ZoneOccupant): ZoneJoinDecision => ({ moved: "player", zone: x.zone, with: withAt(x.zone), who: x.id, how: occupants.filter((o) => o.zone === x.zone).length >= 2 ? "group" : "one", seats: [{ id: playerId, zone: x.zone }] });
  const comes = (x: ZoneOccupant): ZoneJoinDecision => ({ moved: "houseguest", zone: playerZone, with: withAt(playerZone, x.id), who: x.id, seats: [{ id: x.id, zone: playerZone }] });
  const locked = (id: string): boolean => !!input.privateWith && id !== input.privateWith;

  // A. the player goes over.
  if (input.approach !== undefined) {
    const x = byId.get(input.approach);
    if (!x || x.zone === playerZone) return none();
    if (x.asleep) return none("asleep", x.id);
    if (locked(x.id)) return none("private-talk", x.id);
    return playerGoes(x);
  }

  // B. the player calls X over or addresses X: the first named decides.
  // The address is evaluated first; a call-over form applies only to its own object. The first one who is away from the player's zone decides.
  const named = [...new Set([...(input.addressed !== undefined ? [input.addressed] : []), ...(input.callOver ?? [])])].map((id) => byId.get(id)).filter((o): o is ZoneOccupant => !!o && o.zone !== playerZone);
  if (named.length > 0) {
    const x = named[0]!;
    if (x.asleep) return none("asleep", x.id);
    if (locked(x.id)) return none("private-talk", x.id);
    if (awakeWith.length > 0) return comes(x);
    const others = occupants.filter((o) => o.zone === x.zone && o.id !== x.id && !o.asleep).length;
    return others > 0 ? playerGoes(x) : comes(x);
  }

  // D. nobody addressed: with an awake houseguest at the player's end nothing moves.
  if (awakeWith.length > 0) return none();
  const awakeAll = occupants.filter((o) => !o.asleep);
  if (awakeAll.length === 0) return none();
  const partner = (input.lastPartners ?? []).map((id) => byId.get(id)).find((o): o is ZoneOccupant => !!o && !o.asleep);
  let dest: string | undefined = partner?.zone;
  if (dest === undefined) {
    const counts = new Map<string, number>();
    for (const o of awakeAll) counts.set(o.zone, (counts.get(o.zone) ?? 0) + 1);
    let best = -1;
    for (const z of input.zones) { const c = counts.get(z) ?? 0; if (c > best) { best = c; dest = z; } }
  }
  if (dest === undefined || dest === playerZone) return none();
  const who = partner?.id ?? awakeAll.find((o) => o.zone === dest)?.id;
  return { moved: "player", zone: dest, with: withAt(dest), ...(who ? { who } : {}), how: "drift", seats: [{ id: playerId, zone: dest }] };
}

/**
 * Rule A, the forms the shared person-intent parser does not read ("I go sit with X", "join X", "sit with X"): rewritten to "go to X" for the zone join ONLY, clause by clause, so the shared parser (and with it every
 * played season) is untouched. A clause that is a question stays as it is (the parser rejects it).
 */
export function zoneApproachText(text: string): string {
  return text.replace(/[^.!?;\n]+[.!?;\n]*/g, (c) => {
    if (/\?\s*$/.test(c.trim())) return c;
    const t = c.trim().replace(/[.!]+$/, "");
    const m = /^(?:i\s+)?(?:(?:go|head|walk)\s+(?:over\s+)?(?:and\s+)?)?(?:sit|stand|hang out|chat|talk)(?:\s+down)?\s+(?:with|next to|by|beside)\s+(.+)$/i.exec(t)
      ?? /^(?:i\s+)?join\s+(.+)$/i.exec(t);
    return m ? `go to ${m[1]}. ` : c;
  });
}
