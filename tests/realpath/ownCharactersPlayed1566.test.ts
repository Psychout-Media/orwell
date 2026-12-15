import { describe, it, expect } from "vitest";
import { playSeason } from "../support/whatFired/player";
import { firstSeedWhere, NotReached } from "../support/firstSeedWhere";

/**
 * ORW-1566: ORW-751 (the game-state view lists the player's own characters, name and season number only, once a season has ended) reached by PLAYING a season to its crown with the
 * scripted talking player of the nightly report (no model, seeded) through the player channel; nothing is written to the live state. Roles only.
 *
 * ORW-1645: the crown is the season's own, so the seeds are scanned with no hint; a season that does not reach it inside the message cap is skipped.
 */
describe("ORW-751 REAL PATH: the player's own characters after a played season", () => {
  it("absent mid-season; after the crown the view lists this season's character by name and season number, and nothing else of theirs", async () => {
    const { at } = await firstSeedWhere(async (seed, sandbox) => {
      let during: unknown = "unread", after: any, playerName = "";
      const r = await playSeason({
        user: sandbox, seed, maxMessages: 1500,
        watch: async ({ call, msg }) => { if (msg === 60) during = (await call("getGameState", {})).ownCharacters; return false; },
        after: async ({ sess, call }) => { after = await call("getGameState", {}); playerName = sess.house.player.name; },
      });
      if (r.stopped !== "finished") throw new NotReached(`seed ${seed}: the season was not played to its crown (${r.stopped} after ${r.messages} messages)`);
      return { during, after, playerName };
    }, { from: 1, to: 12, sandbox: (s) => `orw1566-own-${s}`, what: "a season played to its crown" });
    expect(at.during, "a season in play carries no list").toBeUndefined();
    expect(at.after.ownCharacters).toEqual([{ season: 1, name: at.playerName }]);
    expect(JSON.stringify(at.after.ownCharacters)).not.toMatch(/backstory|archetype|fields/);
  }, 1_800_000);
});
