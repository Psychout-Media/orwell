import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { firstStop, wfScan, type Stop } from "./playedSeason";

/**
 * ORW-1634 (0197 / ORW-631, ORWELL_CATCH_MISDIRECTION), in a PLAYED season. The scripted player plays on, and every other message also asks where one houseguest is (`whereabouts`
 * search, the player's own lever, rotating through the house). A houseguest in view answers with a lead; the player later sees that person in another room, and the next `whereabouts`
 * read carries `leadsFoundWrong`: what the player observed, with nothing about whether it was stale or meant. Nothing is hand-set. With the switch off
 * (`ORWELL_CATCH_MISDIRECTION=0`) no lead is recorded and the read never carries the entry. Roles only.
 */
const asked = async (s: Stop): Promise<boolean> => {
  if (s.msg > 20 && s.msg % 2 === 0) {
    const living = (s.sess.livingIds() as string[]).filter((id) => id !== PLAYER);
    await s.call("whereabouts", { search: true, lookingFor: s.sess.nameOf(living[(s.msg / 2) % living.length]) });
  }
  const w = await s.call("whereabouts", {});
  return Array.isArray(w?.leadsFoundWrong) && w.leadsFoundWrong.length > 0;
};
describe("a lead the player caught out is handed to the narrator (played)", () => {
  it("a houseguest's told room that did not hold up comes back as a lead found wrong, with no hint of intent", async () => {
    const at = await firstStop(asked, wfScan(1, "a lead a houseguest gave the player that the player has since seen not hold up"), { maxMessages: 220 });
    const w = await at.call("whereabouts", {});
    const found = w.leadsFoundWrong[0];
    expect(found.toldBy.id).not.toBe(PLAYER);
    expect(found.about.id).not.toBe(PLAYER);
    expect(found.fact).toContain("did not hold up");
    expect(JSON.stringify(w)).not.toMatch(/misled|truthRoom|mislead|\blied\b|false lead/i);
    expect(at.sess.live.toldLeads.some((l: { status?: string }) => l.status === "wrong")).toBe(true);
  }, 600_000);
});
