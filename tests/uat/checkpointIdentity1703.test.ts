import { describe, it, expect, afterAll } from "vitest";
import { Orchestrator, type Fault } from "../../src/composition/orchestrator";
import { playedGame } from "../support/playedGame";
import { playMixGame } from "../support/houseMixDriver";
import { referenceCheckpoint } from "../support/checkpointReference";

/**
 * ORW-1703: the cheaper integrity checkpoint gives the SAME verdict as the pre-ORW-1703 one (tests/support/checkpointReference.ts, verbatim) on every checkpoint of whole played seasons:
 * every player-turn commit and every off-screen tick, on the fast (trusted-prefix) and the full path, early and late. Same fault kinds, same details, in the same order; the first
 * difference is named. Two seasons played to the crown through the person's levers, and two chat-paced house-mix seasons (the commit path with its turn-driven ticks). Heavy lane
 * (`npm run test:heavy:checkpoint-identity`). The planted violations are in tests/unit/checkpointEquivalence1703.test.ts. Roles only.
 */
const shape = (fs: Fault[]) => JSON.stringify(fs.map((f) => ({ kind: f.kind, detail: f.detail })));
const seen = { checks: 0, fast: 0, full: 0, faults: 0 };
const diffs: string[] = [];
const real = Orchestrator.prototype.checkpoint;
Orchestrator.prototype.checkpoint = function (this: Orchestrator, ...args: Parameters<Orchestrator["checkpoint"]>) {
  const got = real.apply(this, args);
  const want = referenceCheckpoint(...args);
  seen.checks++;
  if (args[4]?.trustEventPrefix === true) seen.fast++; else seen.full++;
  if (got.length) seen.faults++;
  if (shape(got) !== shape(want) && diffs.length < 5) diffs.push(`check ${seen.checks} (${args[3]}, trust=${args[4]?.trustEventPrefix === true}, ${args[1].events.length} events): real ${shape(got)} vs reference ${shape(want)}`);
  return got;
};
afterAll(() => { Orchestrator.prototype.checkpoint = real; });

describe("ORW-1703: the cheaper checkpoint agrees with the old one on every checkpoint of played seasons", () => {
  for (const seed of [3, 8]) {
    it(`a season played to the crown (seed ${seed})`, () => {
      const before = seen.checks;
      const g = playedGame({ seed, user: `ckpt-id-${seed}` });
      g.playToCrown();
      expect(diffs).toEqual([]);
      expect(seen.checks - before, "the season ran the checkpoint on every commit").toBeGreaterThan(1000);
    }, 900_000);
  }
  for (const seed of [2, 11]) {
    it(`a chat-paced house-mix season to week 6 (seed ${seed})`, async () => {
      const before = seen.checks;
      await playMixGame(seed, 2500, { advanceEvery: 6, stopAtWeek: 6, user: `ckpt-mix-${seed}` });
      expect(diffs).toEqual([]);
      expect(seen.checks - before).toBeGreaterThan(500);
    }, 900_000);
  }
  it("both paths were exercised", () => {
    console.log(`ORW-1703 checkpoint identity: ${seen.checks} checkpoints (${seen.fast} fast, ${seen.full} full), ${seen.faults} with a fault, ${diffs.length} differences`);
    expect(seen.fast).toBeGreaterThan(1000);
    expect(seen.full).toBeGreaterThan(30);
  });
});
