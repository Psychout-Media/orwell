import { describe, it, expect } from "vitest";
import { PLAYER } from "../../src/domain/ids";
import { firstStop, wfScan, type Stop } from "./playedSeason";

/**
 * ORW-1634 (0139, ORWELL_BOOTH_RECEIPTS), in a PLAYED season. The scripted player makes deals as they talk; once they hold two open final-two deals with two different houseguests, the
 * Diary Room screening room (`playerReceipts`, the player channel) cites the divergent commitment. Nothing is written by hand. With the switch off (`ORWELL_BOOTH_RECEIPTS=0`) the read is empty. Roles only.
 */
type Deal = { kind: string; status: string; parties: string[] };
const openFinalTwoPartners = (s: Stop): Set<string> => new Set((s.sess.deals.forParty(PLAYER) as Deal[]).filter((d) => d.kind === "final-two" && d.status === "open").flatMap((d) => d.parties.filter((p) => p !== PLAYER)));
describe("the screening room cites what the player's own record contradicts (played)", () => {
  it("two open final-two deals with two houseguests surface as a divergent commitment", async () => {
    const at = await firstStop((s) => openFinalTwoPartners(s).size >= 2, wfScan(2, "the player holds open final-two deals with two different houseguests"), { maxMessages: 300 });
    const r = (await at.call("playerReceipts", {})) as Array<{ kind: string }>;
    expect(r.map((x) => x.kind), "the divergent commitment is cited").toContain("divergent-commitment");
    expect(JSON.stringify(r)).not.toMatch(/npc:\d/);
  }, 300_000);
});
