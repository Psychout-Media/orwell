import { describe, it, expect } from "vitest";
import { firstStop, wfScan } from "./playedSeason";
import { PLAYER } from "../../src/domain/ids";

/**
 * ORW-1638 REAL PATH (ORW-685, ORWELL_COVER_SLIPS): the measuring player (the what-fired driver with `measureMore`) plays until a houseguest who told the player a lie is in the room,
 * and asks them "who told you that?" in the player's own words (resolvePlayerMove, the front end's seam). Sometimes the liar plays it off; here the season is played until a liar's
 * cover slipped. The slip is on record once, for a lie that houseguest told the player, and asking again about the same lie records nothing more. With the switch off the liar
 * always says they saw it themself, so no season ever gets here (the test fails). Nothing set by hand. Roles only.
 */
describe("a liar's cover slips when the player asks who told them (played)", () => {
  it("the slip is recorded once, for a lie told to the player", async () => {
    const slips = (s: any): string[] => (s.sess.live?.coverSlips ?? []) as string[];
    const at = await firstStop((s) => slips(s).length > 0, wfScan(10, "a liar's cover slips"), { maxMessages: 3000, survive: true, probeLevers: true, roams: true, measureMore: true });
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
