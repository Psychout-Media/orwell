import { describe, it, expect } from "vitest";
import { firstStop, wfScan, type Stop } from "./playedSeason";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-1638 REAL PATH (ORW-685, ORWELL_COVER_SLIPS): in a played season, a houseguest who told the player a lie is in the room, and the player asks them "who told you that?" in
 * the player's own words (resolvePlayerMove, the front end's seam). Sometimes the liar plays it off; here the season goes on until a liar's cover slips. The slip is on record once,
 * for a lie that houseguest told the player, and asking again about the same lie records nothing more. With the switch off the liar always says they saw it themself, so no season
 * gets here (the test fails). Nothing set by hand. Roles only.
 *
 * Built the moment (README, ORW-1198): the ask is the player's move, so the test makes it itself every time a liar is in the room, in any week; only the lie is the houseguests'
 * (one to three a season), so the scan keeps no hint and CI indexes the seed. The same moment with a planted lie, every time, is the unit test tests/unit/orw685.test.ts.
 */
const askedIn = new WeakMap<object, Set<string>>(); // per played season
const askLiars = async (s: Stop): Promise<boolean> => {
  const asked = askedIn.get(s.sess) ?? askedIn.set(s.sess, new Set<string>()).get(s.sess)!;
  const live = s.sess.live, me = s.sess.presence?.get(PLAYER);
  for (const c of (live?.claims?.items ?? []) as Array<{ id: string; speaker: string; listener: string; intent?: string; isTrue?: boolean }>) {
    if (c.listener !== PLAYER || c.intent !== "mislead" || c.isTrue !== false || asked.has(c.id) || me === undefined || s.sess.presence.get(c.speaker) !== me) continue;
    asked.add(c.id);
    const name = (s.sess.house.npcs as Array<{ id: string; name: string }>).find((n) => n.id === c.speaker)?.name;
    if (!name) continue;
    await s.call("resolvePlayerMove", { text: `${name}, who told you that?` });
    if (((live.coverSlips ?? []) as string[]).length > 0) return true;
  }
  return false;
};

describe("a liar's cover slips when the player asks who told them (played)", () => {
  it("the slip is recorded once, for a lie told to the player", async () => {
    const slips = (s: any): string[] => (s.sess.live?.coverSlips ?? []) as string[];
    const at = await firstStop(askLiars, wfScan([], "a liar's cover slips"), { maxMessages: 1500, survive: true, probeLevers: true, roams: true, measureMore: true });
    const id = slips(at)[0]!;
    const claim = (at.sess.live.claims.items as any[]).find((c) => c.id === id);
    expect(claim, "the slipped cover belongs to a recorded claim").toBeDefined();
    expect(claim).toMatchObject({ listener: PLAYER, intent: "mislead", isTrue: false });
    expect(claim.speaker).not.toBe(PLAYER);
    const name = (at.sess.house.npcs as Array<{ id: string; name: string }>).find((n) => n.id === claim.speaker)!.name;
    const room = at.sess.presence.get(claim.speaker);
    if (room && room !== at.sess.presence.get(PLAYER)) await at.call("moveTo", { room });
    const before = slips(at).length;
    await at.call("resolvePlayerMove", { text: `${name}, who told you that?` });
    expect(slips(at).filter((x) => x === id), "a repeat question about the same lie records nothing more").toHaveLength(1);
    expect(slips(at).length).toBeGreaterThanOrEqual(before);
  }, 1_800_000);
});
