import { describe, it, expect } from "vitest";
import { playSeason } from "../support/whatFired/player";
import { playerOutReason } from "../../src/engine/inHouse";

/**
 * ORW-1120 REAL PATH: a season played by the scripted talking player who is evicted (seed 5, survive off; nothing set by hand). While the player is in the house,
 * houseguests do want to approach them; once the player is out (the spectator's watch) and after the crown, socialInitiatives returns no one. Roles only.
 */
describe("nobody wants to approach a player who has left the house (played)", () => {
  it("approaches while in the house; none while out, none after the crown", async () => {
    let inHouse = 0, outReads = 0, outApproaches = 0, afterCrown = -1;
    const rec = await playSeason({ seed: 5, user: "wf-1120", maxMessages: 2500,
      watch: ({ sess }) => {
        const s = sess as any;
        const n = (s.socialInitiatives() as unknown[]).length;
        if (s.live && (playerOutReason(s.live) !== undefined || s.live.finished)) { outReads++; outApproaches += n; } else inHouse += n;
        return false;
      },
      after: ({ sess }) => { afterCrown = ((sess as any).socialInitiatives() as unknown[]).length; } });
    expect(outReads, "the player was out of the house for part of the season").toBeGreaterThan(0);
    expect(inHouse, "positive control: houseguests approached the player while they were in the house").toBeGreaterThan(0);
    expect(outApproaches, "no approach while the player is out").toBe(0);
    if (rec.finished) expect(afterCrown, "no approach after the crown").toBe(0);
  }, 1_200_000);
});
