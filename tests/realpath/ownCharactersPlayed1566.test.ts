import { describe, it, expect } from "vitest";
import { playSeason } from "../support/whatFired/player";

/**
 * ORW-1566: ORW-751 (the game-state view lists the player's own characters, name and season number only, once a season has ended) reached by PLAYING a season to its crown with the
 * scripted talking player of the nightly report (no model, seeded) through the player channel; nothing is written to the live state. Roles only.
 */
describe("ORW-751 REAL PATH: the player's own characters after a played season", () => {
  it("absent mid-season; after the crown the view lists this season's character by name and season number, and nothing else of theirs", async () => {
    let during: unknown = "unread", after: any, playerName = "";
    const r = await playSeason({
      user: "orw1566-own", seed: 1, maxMessages: 1500,
      watch: async ({ call, msg }) => { if (msg === 60) during = (await call("getGameState", {})).ownCharacters; return false; },
      after: async ({ sess, call }) => { after = await call("getGameState", {}); playerName = sess.house.player.name; },
    });
    expect(r.stopped, "the season was played to its crown").toBe("finished");
    expect(during, "a season in play carries no list").toBeUndefined();
    expect(after.ownCharacters).toEqual([{ season: 1, name: playerName }]);
    expect(JSON.stringify(after.ownCharacters)).not.toMatch(/backstory|archetype|fields/);
  }, 600_000);
});
