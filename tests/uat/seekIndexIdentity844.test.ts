import { describe, it, expect, afterEach } from "vitest";
import { playSeason } from "../support/whatFired/player";
import { setSeekOracle, setSeekStats, seekStats } from "../../src/engine/copresenceSpread";

/**
 * ORW-844: the seek index (`seekTargets` keeps a pair's candidate set until a version moves, and takes one motive per subject) must give the plain computation's answer to the bit. `seekTargets` is a pure
 * read (no rng, no writes), so a season is byte-identical with and without the index exactly when every call answers the same: SHADOW mode runs both on EVERY call of a full played season, through the real
 * player channel, and throws on the first difference. Five seeds, whole seasons (split across two heavy legs with SEEK_IDENTITY_SHARD=0|1 of 2). A separate short pair plays one seed twice, plain and indexed, and
 * compares the whole event list and the live state. Roles only.
 */
const SEEDS = [1, 4, 8, 11, 2];
const shard = process.env.SEEK_IDENTITY_SHARD === undefined ? null : Number(process.env.SEEK_IDENTITY_SHARD);
const mine = SEEDS.filter((_, i) => shard === null || i % 2 === shard);

afterEach(() => { setSeekOracle(null); setSeekStats(false); });

describe("the seek index answers exactly as the plain computation on every call of a played season (ORW-844)", () => {
  for (const seed of mine) {
    it(`seed ${seed}: shadow mode over the whole season`, async () => {
      setSeekStats(true);
      setSeekOracle("shadow"); // throws inside a call on the first difference, failing the season with the holder and both answers
      const rec = await playSeason({ seed, user: `wf-${seed}` });
      expect(rec.stopped, "the season was played to its end").not.toBe("diverged");
      expect(seekStats.calls, "seeking ran through the season (the check is not vacuous)").toBeGreaterThan(500);
      expect(seekStats.candidates, "and found facts to tell").toBeGreaterThan(0);
    }, 3_000_000);
  }

  it("one season played with the plain path and with the index has the same events and the same live state", async () => {
    const play = async (mode: "old" | null): Promise<{ events: string; live: string }> => {
      setSeekOracle(mode);
      let events = "", live = "";
      await playSeason({ seed: 3, user: "wf-3-identity", maxMessages: 500, watch: async ({ sess, engine, msg }) => {
        if (msg === 499) { events = JSON.stringify(engine.events.queryAll()); live = JSON.stringify(sess.live); return true; }
        return false;
      } });
      return { events, live };
    };
    const plain = await play("old"), indexed = await play(null);
    expect(plain.events.length, "something was played").toBeGreaterThan(1000);
    expect(indexed.events === plain.events, "the event lists are identical").toBe(true);
    expect(indexed.live === plain.live, "the live state is identical").toBe(true);
  }, 1_500_000);
});
