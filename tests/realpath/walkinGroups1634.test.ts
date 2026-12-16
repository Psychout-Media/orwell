import { describe, it, expect } from "vitest";
import { playedGame } from "../support/playedGame";
import { firstSeedWhereSync, NotReached } from "../support/firstSeedWhere";

/**
 * ORW-1634: WALKIN_GROUPS (ORW-473 amendment, 0192) reached through play. A season is played through the player's levers, but the player lingers into the night (their own messages, no
 * turnIn) the way a person who stays up does. The precondition is the house's own doing: a late-night talk among THREE or more houseguests (a night-owl group) is on the record in a room,
 * hidden from the player. The player then walks to that room through the session's own `movePlayer` (the call behind the `moveTo` tool) and the game says they walked in on the whole group (`walkedIn`, three or more people). Nothing is
 * set by hand; the switch stays at its default (on). Run with ORWELL_WALKIN_GROUPS=0 only a pair can be walked in on, so the group is not caught and this test fails. Roles only.
 */
type Walked = { room: string; with: Array<{ id: string }>; reactions: unknown[] };
type Ev = { id: string; hidden: boolean; witnessSet: string[]; houseLife?: { nightOwl?: boolean; place?: string } };

function reach(seed: number, sandbox: string): { walked: Walked | undefined; people: number } {
  const g = playedGame({ seed, user: sandbox });
  const tried = new Set<string>();
  let nm = 0, lingered = 0;
  for (let i = 0; i < 400 && !(g.s.snapshot() as unknown as { live: { finished?: boolean } }).live.finished; i++) {
    const tod = g.s.gameStatus().timeOfDay;
    const open = !g.s.getGameState().pending && !(g.s.snapshot() as unknown as { live: { ceremony?: unknown } }).live.ceremony;
    if ((tod === "evening" || tod === "night" || tod === "late-night") && open && lingered < 300) { g.s.noteMessage({ messageId: `late-${nm++}` }); lingered++; } else g.turn();
    for (const e of g.sb.engine.events.queryAll() as unknown as Ev[]) {
      const hl = e.houseLife;
      if (!hl?.nightOwl || !e.hidden || !hl.place || tried.has(e.id)) continue;
      const people = new Set(e.witnessSet.filter((x) => x !== "player")).size;
      if (people < 3) continue;
      // every one of them still there and awake (the engine's own reads), or the group cannot be caught
      const sess = g.s as unknown as { presence: Map<string, string>; awakeNow(): Set<string> | null };
      const awake = sess.awakeNow();
      if (!e.witnessSet.filter((x) => x !== "player").every((x) => sess.presence.get(x) === hl.place && (!awake || awake.has(x)))) continue;
      tried.add(e.id);
      g.s.movePlayer(hl.place); // the player's own `moveTo` (the same session call the tool makes)
      const walked = (g.s.getGameState() as unknown as { walkedIn?: Walked }).walkedIn;
      if (walked && walked.with.length >= 3) return { walked, people };
    }
  }
  throw new NotReached(`seed ${seed}: no night-owl group of three or more was walked in on`);
}

describe("walking in on a late-night group of three or more (played)", () => {
  it("the player who walks into the room finds the whole group, each with a reaction", () => {
    const at = firstSeedWhereSync((seed, sandbox) => reach(seed, sandbox), { from: 1, to: 60, hint: 17, wide: { maxSeasons: 20, reason: "a night-owl group of three awake houseguests all in one room is rare: most seasons have none" }, sandbox: (s) => `orw1634-walkin-${s}`, what: "a played night with a hidden night-owl group of three or more the player walks in on" });
    const { walked } = at.at;
    expect(walked!.with.length).toBeGreaterThanOrEqual(3);
    expect(walked!.reactions.length).toBe(walked!.with.length);
    // ORW-1670: the same season (same seed, same sandbox) with the switch off: the group is never walked in on, so the flag changes the outcome on a real-path season.
    process.env.ORWELL_WALKIN_GROUPS = "0"; // not as shipped: the flag-off arm proves the switch changes what a played season reaches (set before the season starts, unset after)
    try { expect(() => reach(at.seed, at.sandbox), "the switch off: no group of three or more is walked in on").toThrow(NotReached); }
    finally { delete process.env.ORWELL_WALKIN_GROUPS; }
  }, 900_000);
});
