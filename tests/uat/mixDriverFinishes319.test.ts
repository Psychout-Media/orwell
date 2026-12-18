import { describe, it, expect } from "vitest";
import { playMixGame } from "../support/houseMixDriver";

/**
 * ORW-319: the mix driver answered a pending kind it did not know with `vote: options[0]`, which the engine refuses for secret-veto and finale-answer; the refusal was swallowed and the season sat at that decision for good (seeds 5, 9 and 15), quietly
 * truncating every measurement that rides this driver. A season played through it must now reach the finale and be crowned, so a stall fails loudly.
 */
describe.concurrent("the house-mix driver plays a season to its crowning", () => {
  for (const seed of [5, 9, 15]) {
    it(`seed ${seed} is crowned`, async () => {
      const g = await playMixGame(seed, 6000, { advanceEvery: 4, stopWhenFinished: true });
      expect(g.finished, `seed ${seed} never reached a crowned winner in 6000 messages (a stall)`).toBe(true);
    }, 600_000);
  }
});
